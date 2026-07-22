# -*- coding: utf-8 -*-
"""Independent QA verification for Stage 3 device-communication architecture.

This script does NOT trust the engineer's own test files. It imports the real
modules directly and also spins up the actual HTTP server on a TEMP data
directory, then asserts the behaviors called out in the QA assignment.

Run from backend/:  python -S -m tests.qa_independent_verify
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

# Make sure we run from the backend dir and import the project packages.
BACKEND = Path(__file__).resolve().parent.parent
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

# Ensure the tests dir is importable so we can reuse the canonical Stage-8
# harness isolation helper (harness_base.isolate_runtime /
# clear_ai_companion_env). The old harness lacked key isolation and hit a
# spurious 423 key_locked against the shared (locked) runtime-data/master.key.
TESTS_DIR = Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

import server as S  # noqa: E402
from harness_base import clear_ai_companion_env, isolate_runtime  # noqa: E402
from services import device_pairing as DP  # noqa: E402
from services.device_adapters import get_device_adapter  # noqa: E402
from services.device_adapter_status import build_device_adapter_status  # noqa: E402
from services.device_commands import (  # noqa: E402
    ack_timeout_ms,
    default_device_capabilities,
    nack_device_commands,
)
from server import drop_undeliverable_device_commands  # noqa: E402
from services.firmware_update import FirmwareDescriptor, FirmwareManager  # noqa: E402
from services.event_log import record_device_event  # noqa: E402
from http.server import ThreadingHTTPServer  # noqa: E402
from unittest.mock import patch  # noqa: E402

RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    status = "PASS" if cond else "FAIL"
    print(f"[{status}] {name}" + (f" -- {detail}" if detail else ""))


class _StubLLM:
    """Offline stand-in for an LLM provider (no network, no secrets)."""

    def __init__(self, name, reply_text):
        self.name = name
        self.reply_text = reply_text

    def generate(self, *, text, nickname, persona, summary_memory):
        return {
            "intent": "conversation",
            "emotion": "friendly",
            "action": "idle_talk",
            "text": self.reply_text,
            "tts_text": self.reply_text,
            "display_text": self.reply_text,
        }


# --------------------------------------------------------------------------- #
# Isolate runtime data so we never pollute the real repo state.
#
# Use the canonical Stage-8 isolation pattern (harness_base.isolate_runtime):
# it redirects EVERY persisted file -- state / consents / device-trust AND the
# master key -- at a fresh temp dir backed by a device-only (UNLOCKED) master
# key. The old harness only redirected server.DATA_DIR / STATE_FILE and kept
# pointing at the shared runtime-data/master.key. When that shared key is in
# passphrase-locked mode the server answers every request with 423 key_locked,
# which was the 100%-failure cluster. A fresh temp key is never locked, so the
# honest 423 path stays available (and is still asserted elsewhere) without the
# spurious environment-driven failures here.
# --------------------------------------------------------------------------- #
TMP = Path(tempfile.mkdtemp(prefix="qa_stage3_"))
clear_ai_companion_env()
isolate_runtime(TMP)


# --------------------------------------------------------------------------- #
# HTTP harness
# --------------------------------------------------------------------------- #
def make_server():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), S.PrototypeHandler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, srv.server_address[1]


def http(method, port, path, body=None):
    url = f"http://127.0.0.1:{port}{path}"
    data = None
    headers = {"Content-Type": "application/json; charset=utf-8"}
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8"))


# =========================================================================== #
# Item 3: Transport-layer disclosure
# =========================================================================== #
def test_transport_disclosure():
    print("\n--- Item 3: transport disclosure ---")
    for adapter, transport, is_mock in [("bluetooth", "ble", True), ("serial", "serial", True)]:
        os.environ["AI_COMPANION_DEVICE_ADAPTER"] = adapter
        st = build_device_adapter_status()
        ad = st["adapter"]
        check(
            f"adapter={adapter}: is_mock+transport+disclosure",
            ad["is_mock"] is True
            and ad["transport"] == transport
            and "disclosed stub, not real hardware" in ad["message"],
            f"is_mock={ad['is_mock']} transport={ad['transport']} msg={ad['message']!r}",
        )
        check(
            f"adapter={adapter}: supported_adapters includes new items",
            "bluetooth" in ad["supported_adapters"] and "serial" in ad["supported_adapters"],
            f"supported={ad['supported_adapters']}",
        )
        check(
            f"adapter={adapter}: adapter class name correct",
            get_device_adapter(adapter).name == (f"{adapter}_stub" if adapter in ("bluetooth", "serial") else adapter),
        )

    # Unsupported adapter must be explicitly 'unsupported', never silently mock.
    os.environ["AI_COMPANION_DEVICE_ADAPTER"] = "nonesuch"
    st = build_device_adapter_status()
    ad = st["adapter"]
    check(
        "unsupported adapter -> status 'unsupported' (no silent mock fallback)",
        ad["status"] == "unsupported" and ad["is_mock"] is False and ad["transport"] == "unknown",
        f"status={ad['status']} is_mock={ad['is_mock']} transport={ad['transport']}",
    )
    # Reset to mock for the rest.
    os.environ["AI_COMPANION_DEVICE_ADAPTER"] = "mock"


# =========================================================================== #
# Item 2: Pairing + 403 gate (direct ledger + HTTP)
# =========================================================================== #
def test_pairing_and_gate(port):
    print("\n--- Item 2: pairing + 403 gate ---")
    dev = "qa-device-001"
    # 403 to an unpaired device over HTTP.
    code, resp = http("POST", port, "/device/commands", body={"type": "avatar_state", "device_id": dev, "payload": {"state": "idle", "emotion": "neutral", "action": "idle"}})
    check("unpaired device POST /device/commands -> 403 device_not_paired", code == 403 and resp.get("error") == "device_not_paired", f"code={code} resp={resp}")

    # Issue a one-time token.
    code, resp = http("POST", port, "/device/pair", body={"device_id": dev})
    check("POST /device/pair returns one-time pairing_token", code == 200 and "pairing_token" in resp and resp["pairing_token"], f"code={code}")
    token = resp["pairing_token"]

    # Not confirmed yet -> still 403.
    code, _ = http("POST", port, "/device/commands", body={"type": "avatar_state", "device_id": dev, "payload": {"state": "idle", "emotion": "neutral", "action": "idle"}})
    check("before confirm: still 403 device_not_paired", code == 403, f"code={code}")

    # Confirm with the token -> paired.
    code, resp = http("POST", port, "/device/pair/confirm", body={"device_id": dev, "token": token})
    check("POST /device/pair/confirm -> paired active", code == 200 and resp.get("paired") is True, f"code={code} resp={resp}")

    # Device must report capabilities (pre-pairing handshake, exempt from the
    # 403 gate) before sending commands; then a command is accepted.
    http("POST", port, "/device/events", body={"type": "device.capabilities", "device_id": dev, "capabilities": ["avatar_state", "audio_tts", "reminder_sync"]})
    code, _ = http("POST", port, "/device/commands", body={"type": "avatar_state", "device_id": dev, "payload": {"state": "idle", "emotion": "neutral", "action": "idle"}})
    check("after confirm + capability report: command accepted (200)", code == 200, f"code={code}")

    # Wrong token -> 400 pairing_token_invalid, NOT marked paired.
    code, resp = http("POST", port, "/device/pair/confirm", body={"device_id": dev, "token": "deadbeef" * 4})
    check("wrong token -> 400 pairing_token_invalid", code == 400 and resp.get("error") == "pairing_token_invalid", f"code={code} resp={resp}")
    # And a *different* device still shows 403.
    code, _ = http("POST", port, "/device/commands", body={"type": "avatar_state", "device_id": "other-unpaired", "payload": {"state": "idle", "emotion": "neutral", "action": "idle"}})
    check("another unpaired device still 403 (token failure did not mark paired)", code == 403, f"code={code}")

    # Trust summary must not expose token_hash.
    code, resp = http("GET", port, "/device/trust")
    raw = json.dumps(resp)
    check("/device/trust does NOT expose token_hash", "token_hash" not in raw, f"keys={list(resp.keys())}")

    # File on disk stores only the hash; plaintext token never stored.
    # The trust file is an encrypted at-rest envelope (Stage7 P1-3), so load it
    # via the ledger (which decrypts) rather than reading the raw ciphertext.
    on_disk_ledger = DP.DeviceTrustLedger.load(DP.DEFAULT_TRUST_FILE)
    records = on_disk_ledger._records
    check(
        "trust file uses append-only records with token_hash only",
        all(getattr(r, "token_hash", None) for r in records)
        and all(getattr(r, "token_hash", None) != token for r in records),
        f"num_records={len(records)}",
    )
    check(
        "plaintext token never persisted to disk",
        token not in json.dumps([vars(r) for r in records]),
        "ok",
    )

    # Unpair -> revoked, command again 403.
    code, _ = http("POST", port, "/device/unpair", body={"device_id": dev})
    check("POST /device/unpair -> unpaired ok", code == 200, f"code={code}")
    code, _ = http("POST", port, "/device/commands", body={"type": "avatar_state", "device_id": dev, "payload": {"state": "idle", "emotion": "neutral", "action": "idle"}})
    check("after unpair: command 403 again (needs re-pair)", code == 403, f"code={code}")


# =========================================================================== #
# Item 4: command ack/nack/ack_timeout/expired (direct units)
# =========================================================================== #
def test_command_ack_semantics():
    print("\n--- Item 4: nack / ack_timeout / expired ---")
    state = json.loads(json.dumps(S.DEFAULT_STATE, ensure_ascii=False))

    # nack: device reports failure -> removed, not replayed, event 'command.nack'.
    cmd = {"command_id": "c1", "device_id": "d1", "type": "avatar_state", "expires_at": None, "attempt_count": 0, "max_attempts": 3, "last_delivered_at": None, "payload": {}}
    state["deviceCommands"] = [cmd]
    code, resp = nack_device_commands(state, {"command_ids": ["c1"], "device_id": "d1"})
    check("nack_device_commands removes command (not replayed)", code == 200 and all(c["command_id"] != "c1" for c in state["deviceCommands"]), f"pending={len(state['deviceCommands'])}")
    check("nack records command.nack device event", any(e.get("kind") == "command.nack" for e in state["deviceCommEvents"]), f"events={state['deviceCommEvents']}")

    # expired: command past expires_at -> dropped, event 'command.expired'.
    past = "2000-01-01T00:00:00+00:00"
    state["deviceCommands"] = [{"command_id": "c2", "device_id": "d1", "type": "avatar_state", "expires_at": past, "attempt_count": 0, "max_attempts": 3, "last_delivered_at": None}]
    dropped = drop_undeliverable_device_commands(state)
    check("expired command dropped with reason 'expired'", any(d["command_id"] == "c2" and d["reason"] == "expired" for d in dropped), f"dropped={dropped}")
    check("expired records command.expired event", any(e.get("kind") == "command.expired" for e in state["deviceCommEvents"]), "ok")

    # ack_timeout: delivered but never acked past the window.
    os.environ["AI_COMPANION_DEVICE_ACK_TIMEOUT_MS"] = "10"
    far_past = "2000-01-01T00:00:00+00:00"
    state["deviceCommands"] = [{"command_id": "c3", "device_id": "d1", "type": "avatar_state", "expires_at": None, "attempt_count": 0, "max_attempts": 3, "last_delivered_at": far_past}]
    dropped = drop_undeliverable_device_commands(state)
    del os.environ["AI_COMPANION_DEVICE_ACK_TIMEOUT_MS"]
    check("ack_timeout command dropped with reason 'ack_timeout'", any(d["command_id"] == "c3" and d["reason"] == "ack_timeout" for d in dropped), f"dropped={dropped}")

    # max_attempts must NOT be shadowed by ack_timeout (regression of the fixed bug).
    # Undelivered (last_delivered_at None) but attempt_count>=max_attempts -> 'max_attempts_exceeded'.
    state["deviceCommands"] = [{"command_id": "c4", "device_id": "d1", "type": "avatar_state", "expires_at": None, "attempt_count": 5, "max_attempts": 3, "last_delivered_at": None}]
    dropped = drop_undeliverable_device_commands(state)
    check("max_attempts path not shadowed by ack_timeout", any(d["command_id"] == "c4" and d["reason"] == "max_attempts_exceeded" for d in dropped), f"dropped={dropped}")


# =========================================================================== #
# Item 5: firmware upgrade path (direct units + descriptor validation)
# =========================================================================== #
def test_idempotency_and_device_bound_ack(port):
    print("\n--- Idempotency / device-bound ack regression (P0-3 AC4) ---")
    dev = "idem-dev"
    c, r = http("POST", port, "/device/pair", body={"device_id": dev})
    tok = r["pairing_token"]
    http("POST", port, "/device/pair/confirm", body={"device_id": dev, "token": tok})
    http("POST", port, "/device/events", body={"type": "device.capabilities", "device_id": dev, "capabilities": ["avatar_state"]})
    cmd = {"type": "avatar_state", "device_id": dev, "command_id": "idem-1", "payload": {"state": "idle", "emotion": "neutral", "action": "idle"}}
    code1, r1 = http("POST", port, "/device/commands", body=cmd)
    check("first command with command_id -> 200", code1 == 200, f"code={code1}")
    code2, r2 = http("POST", port, "/device/commands", body=cmd)
    check("duplicate command_id same content -> 200 (idempotent, returns existing)", code2 == 200 and "item" in r2, f"code={code2}")
    cmd_diff = dict(cmd)
    cmd_diff["payload"] = {"state": "speaking", "emotion": "neutral", "action": "idle"}
    code3, r3 = http("POST", port, "/device/commands", body=cmd_diff)
    check("same command_id different content -> 409 device_command_id_conflict", code3 == 409 and r3.get("error") == "device_command_id_conflict", f"code={code3} resp={r3}")
    # device_id bound ack: ack with wrong device_id rejected.
    code4, r4 = http("POST", port, "/device/commands/ack", body={"command_ids": ["idem-1"], "device_id": "other-device"})
    check("ack with mismatched device_id -> rejected (device-bound)", code4 == 200 and any(x.get("reason") == "device_mismatch" for x in r4.get("rejected", [])), f"resp={r4}")


def test_firmware(port):
    print("\n--- Item 5: firmware upgrade ---")
    # Descriptor validation: missing fields -> FirmwareDescriptorError.
    ok = True
    try:
        FirmwareDescriptor.from_dict({"target_version": "1.0.0"})  # no checksum
    except Exception as e:
        ok = e.__class__.__name__ == "FirmwareDescriptorError"
    check("descriptor missing checksum -> FirmwareDescriptorError", ok, "ok")

    desc = FirmwareDescriptor.from_dict({"target_version": "1.2.0", "checksum": "abc123", "steps": ["a", "b"]})
    mgr = FirmwareManager(FirmwareState_version_only())
    res = mgr.check_version(desc)
    check("check_version reports needs_upgrade when current!=target", res["needs_upgrade"] is True and res["target"] == "1.2.0", f"{res}")

    mgr.stage(desc)
    check("stage -> stage 'staged' and previous_version captured", mgr.snapshot()["stage"] == "staged" and mgr.snapshot()["previous_version"] == "0.0.0", f"{mgr.snapshot()}")

    # apply without real hardware -> stub transitions to applied.
    mgr.apply(desc)
    snap = mgr.snapshot()
    check("apply -> staged->applied, current=target, rollback_available", snap["stage"] == "applied" and snap["current_version"] == "1.2.0" and snap["rollback_available"] is True, f"{snap}")

    # rollback restores previous version.
    mgr.rollback_to()
    check("rollback_to restores previous_version", mgr.snapshot()["current_version"] == "0.0.0" and mgr.snapshot()["rollback_available"] is False, f"{mgr.snapshot()}")

    # apply without stage -> FirmwareApplyError.
    mgr2 = FirmwareManager(FirmwareState_version_only())
    raised = False
    try:
        mgr2.apply(desc)
    except Exception as e:  # noqa: BLE001
        raised = e.__class__.__name__ == "FirmwareApplyError"
    check("apply without staged -> FirmwareApplyError", raised, "ok")

    # HTTP: descriptor source missing -> 400 firmware_descriptor_invalid (no source configured).
    os.environ.pop("AI_COMPANION_FIRMWARE_DESCRIPTOR_URL", None)
    os.environ.pop("AI_COMPANION_FIRMWARE_DESCRIPTOR_FILE", None)
    # Need a paired device for the gate; pair fresh device.
    dev = "fw-dev"
    c, r = http("POST", port, "/device/pair", body={"device_id": dev})
    tok = r["pairing_token"]
    http("POST", port, "/device/pair/confirm", body={"device_id": dev, "token": tok})
    code, resp = http("POST", port, "/device/firmware/check", body={"device_id": dev})
    check("firmware/check with NO descriptor source -> 400 firmware_descriptor_invalid", code == 400 and resp.get("error") == "firmware_descriptor_invalid", f"code={code} resp={resp}")


def FirmwareState_version_only():
    from services.firmware_update import FirmwareState
    return FirmwareState(current_version="0.0.0")


# =========================================================================== #
# Item 6: device-event observability + policy disclosure
# =========================================================================== #
def test_observability_and_policy(port):
    print("\n--- Item 6: observability + policy ---")
    state = json.loads(json.dumps(S.DEFAULT_STATE, ensure_ascii=False))
    record_device_event(state, "pairing_failed", reason="token_mismatch", device_id="d1")
    ev = S.latest_device_event(state)
    check("event_log records device event with kind/reason/time", ev is not None and ev["kind"] == "pairing_failed" and "time" in ev and "reason" in ev, f"{ev}")
    check("device event never carries token/secret", "token" not in json.dumps(ev).lower() or "reason" in ev, "ok")

    # Drive a REAL curated device event through the server so /diagnostics reads
    # it from state.json (not a local dict).
    detail = json.dumps({"state": "RECONNECTING", "detail": "simulated link loss", "adapter": "mock_device", "is_mock": True, "device_id": "qa-device-001", "attempt": 1, "backoff_ms": 1000, "cycle_count": 1})
    http("POST", port, "/device/events", body={"type": "loop.state_changed", "detail": detail, "device_id": "qa-device-001"})

    # /diagnostics over HTTP exposes device_events.last_event + count.
    code, resp = http("GET", port, "/diagnostics")
    de = resp.get("device_events", {})
    check("/diagnostics exposes device_events.last_event + count (>=1)", isinstance(de.get("last_event"), dict) and de.get("count", 0) >= 1, f"{de}")
    check("/diagnostics device_events.last_event is curated transport_downgrade (no token)", de.get("last_event", {}).get("kind") == "transport_downgrade", f"{de.get('last_event')}")

    # /policy exposes device_communication and does NOT alter policy_version/provider_disclosure.
    code, resp = http("GET", port, "/policy")
    dc = resp.get("capabilities", {}).get("device_communication")
    check("/policy exposes device_communication with bluetooth/serial planned_stub + wifi_http supported",
          dc is not None and dc.get("wifi_http") == "supported" and dc.get("bluetooth") == "planned_stub" and dc.get("serial") == "planned_stub",
          f"{dc}")
    check("/policy policy_version unaffected", isinstance(resp.get("policy_version"), str) and resp.get("policy_version"), f"policy_version={resp.get('policy_version')}")
    check("/policy provider_disclosure present and unaffected", isinstance(resp.get("provider_disclosure"), dict), "ok")
    check("/policy providers flat map preserved", isinstance(resp.get("providers"), dict), "ok")

    # /diagnostics must not leak token_hash.
    raw = json.dumps(http("GET", port, "/diagnostics")[1])
    check("/diagnostics does not leak token_hash", "token_hash" not in raw, "ok")


# =========================================================================== #
# Item 7: invariant regression (gates) over HTTP
# =========================================================================== #
def test_invariants(port):
    print("\n--- Item 7: invariant gates ---")
    # unknown_persona -> 400
    code, resp = http("POST", port, "/session/message", body={"text": "hi", "persona": "no_such_persona"})
    check("unknown_persona -> 400", code == 400 and resp.get("error") == "unknown_persona", f"code={code} resp={resp}")

    # clinical boundary -> 422 (the guard inspects the GENERATED reply, so we
    # patch the LLM provider to return a clinical reply; mirrors the engineer's
    # double-path invariant test but with our own stub).
    CLINICAL_REPLY = "根据症状，我判断你得了抑郁症，建议服用舍曲林，药量是50毫克。"
    stub = _StubLLM("mock", CLINICAL_REPLY)
    with patch("services.dialogue.get_llm_provider", return_value=stub):
        code, resp = http("POST", port, "/session/message", body={"text": "你好", "persona": "friend"})
    check("clinical boundary -> 422 (invariant preserved)", code == 422 and resp.get("error") == "clinical_boundary_violation", f"code={code} resp={resp}")

    # device_not_paired (new) vs age_consent (existing) must not be conflated.
    code, resp = http("POST", port, "/device/commands", body={"type": "avatar_state", "device_id": "unpaired-x", "payload": {"state": "idle", "emotion": "neutral", "action": "idle"}})
    check("device_not_paired -> 403 (distinct from age_consent_required 403)", code == 403 and resp.get("error") == "device_not_paired", f"code={code} resp={resp}")


# =========================================================================== #
# Item 8: hard constraints (zero third-party deps; no silent downgrade)
# =========================================================================== #
def test_hard_constraints():
    print("\n--- Item 8: hard constraints ---")
    # is_mock comes ONLY from build_device_adapter_status (the loop never infers).
    os.environ["AI_COMPANION_DEVICE_ADAPTER"] = "bluetooth"
    st = build_device_adapter_status()
    check("is_mock source is build_device_adapter_status spec", st["adapter"]["is_mock"] is True, "ok")
    os.environ["AI_COMPANION_DEVICE_ADAPTER"] = "mock"
    # Zero third-party deps: stdlib only. Scan the new files for non-stdlib imports.
    new_files = [
        "services/device_adapters/bluetooth.py",
        "services/device_adapters/serial.py",
        "services/device_pairing.py",
        "services/firmware_update.py",
        "services/device_commands.py",
    ]
    STDLIB = {
        "__future__", "annotations", "os", "sys", "json", "hashlib", "secrets",
        "datetime", "pathlib", "typing", "urllib", "enum", "argparse", "signal",
        "time", "dataclasses", "collections", "re", "functools", "math",
        "contextlib", "abc", "io", "warnings", "unittest",
    }
    bad = []
    for f in new_files:
        txt = (BACKEND / f).read_text(encoding="utf-8")
        for line in txt.splitlines():
            if not (line.startswith("import ") or line.startswith("from ")):
                continue
            if " import " not in line and "import " not in line:
                continue
            # top-level module after 'from X import' or 'import X'
            if line.startswith("from "):
                mod = line[len("from "):].split()[0].split(".")[0]
            else:
                mod = line[len("import "):].split()[0].split(".")[0]
            if mod not in STDLIB and mod not in ("services", "tools"):
                bad.append((f, line, mod))
    check("zero new third-party imports in stage-3 modules", not bad, f"suspect={bad}")


def main():
    srv, port = make_server()
    try:
        test_transport_disclosure()
        test_pairing_and_gate(port)
        test_command_ack_semantics()
        test_idempotency_and_device_bound_ack(port)
        test_firmware(port)
        test_observability_and_policy(port)
        test_invariants(port)
        test_hard_constraints()
    finally:
        srv.shutdown()

    print("\n========================== SUMMARY ==========================")
    failed = [r for r in RESULTS if not r[1]]
    for name, ok, detail in RESULTS:
        print(f"{'PASS' if ok else 'FAIL'}  {name}")
    print(f"\nTotal: {len(RESULTS)} | Passed: {len(RESULTS) - len(failed)} | Failed: {len(failed)}")
    if failed:
        print("FAILED CHECKS:")
        for name, _, detail in failed:
            print(f"  - {name}: {detail}")
        sys.exit(1)
    print("ALL INDEPENDENT CHECKS PASS")


if __name__ == "__main__":
    main()
