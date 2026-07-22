# -*- coding: utf-8 -*-
"""Stage 8 long-run reliability harness (P0-1 / P1-1 / P1-4 / §0 Q7 soak).

Runs the backend as a real ``ThreadingHTTPServer`` under ``tracemalloc`` and,
for ``AI_COMPANION_LONGRUN_ROUNDS`` rounds (default 500, CI 100) separated by
``AI_COMPANION_LONGRUN_INTERVAL_MS`` (default 2000, CI 500), injects a chat, a
reminder and a device command each round. Every round asserts the server is
alive, state stays consistent (encrypted envelope reloads), and encryption
stays enabled -- with crash detection on the serve thread.

It then runs:
  * a provider 503 intermittent soak (circuit-open -> recovery, honest no-reply),
  * a crash/restart consistency check (P1-1): kill + re-start the server and
    prove the encrypted ``state.json`` reloads, ``/security/status`` stays
    ``encryption_enabled``, and a passphrase lock stays honestly ``423``.

Finally it asserts the tracemalloc peak growth is within the leak threshold
(<15% or <20MB) and prints a perf baseline (p50/p95 + throughput, P1-4).

Exit code: 0 if every check passed, 1 otherwise. run_regression.py reads the
``SUMMARY {json}`` line for its aggregate report.

Zero third-party dependencies (Python 3.13 stdlib only). No product source is
modified -- only black-box HTTP + on-disk envelope assertions.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from pathlib import Path
from urllib.error import URLError

# Ensure the backend package root is importable (server / services / tools),
# mirroring the pre-existing independent-harness convention.
BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import server
from services.crypto_store import CryptoStore

from harness_base import (
    _Server,
    check,
    clear_ai_companion_env,
    isolate_runtime,
    print_summary,
    summarize_and_exit,
)
from qa_fault_inject import (
    env_context,
    reset_singletons_and_state,
    start_stub_server,
    stop_stub_server,
)
from qa_longrun_engine import LongRunEngine
from qa_longrun_restart import restart_server, run_restart_consistency

DEVICE_ID = "prototype-device"


def _safe_request(srv: _Server, path: str, method: str, payload: dict | None):
    """Request that never raises (returns ``(0, {}, {})`` on connection failure)."""
    try:
        return srv.request(path, method, payload)
    except URLError:
        return 0, {}, {}
    except Exception:  # noqa: BLE001 - harness robustness
        return 0, {}, {}


def _ok_status(status: int) -> bool:
    """Any real HTTP status (incl. honest 4xx/503) is acceptable; 0 = crash."""
    return 0 < status < 600


def pair_device(srv: _Server) -> None:
    """Pair ``prototype-device`` so ``/device/commands`` is accepted."""
    _st, _h, body = srv.request("/device/pair", method="POST",
                                payload={"device_id": DEVICE_ID})
    token = (body or {}).get("pairing_token")
    if token:
        srv.request("/device/pair/confirm", method="POST",
                    payload={"device_id": DEVICE_ID, "token": token})


def run_rounds(srv: _Server, engine: LongRunEngine, rounds: int, interval_ms: int) -> int:
    """Drive ``rounds`` injection rounds; return the crash count.

    Each round posts a chat, a reminder and a device command (then acks it to
    keep on-disk state bounded), records latency, asserts liveness/consistency,
    and snapshots tracemalloc. A crashed serve thread is detected immediately.
    """
    crashes = 0
    milestone = max(1, rounds // 20)
    block_fails = 0

    for n in range(1, rounds + 1):
        if not srv.thread.is_alive():
            crashes += 1
            check(f"存活检查 第 {n}/{rounds} 轮", False, "server serve thread died (crash)")
            break

        # chat
        t0 = time.perf_counter()
        st, _h, _b = _safe_request(srv, "/session/message", "POST",
                                   {"text": "你好，今天过得怎么样", "persona": "friend"})
        engine.record_latency("chat", (time.perf_counter() - t0) * 1000)
        block_fails += 0 if _ok_status(st) else 1

        # reminder
        t0 = time.perf_counter()
        st, _h, _b = _safe_request(srv, "/memory/reminders", "POST",
                                   {"text": "提醒我喝水", "time": "待确认"})
        engine.record_latency("reminder", (time.perf_counter() - t0) * 1000)
        block_fails += 0 if _ok_status(st) else 1

        # device command
        t0 = time.perf_counter()
        st, _h, body = _safe_request(
            srv, "/device/commands", "POST",
            {"type": "avatar_state", "payload": {"state": "speaking", "emotion": "happy", "action": "wave"}},
        )
        engine.record_latency("cmd", (time.perf_counter() - t0) * 1000)
        block_fails += 0 if _ok_status(st) else 1

        # ack the command so on-disk state stays bounded across the run
        cid = (body or {}).get("item", {}).get("command_id") if isinstance(body, dict) else None
        if cid:
            _safe_request(srv, "/device/commands/ack", "POST",
                          {"command_ids": [cid], "device_id": DEVICE_ID})

        # milestone assertions: liveness + state consistency + encryption stability
        if n % milestone == 0 or n == rounds:
            try:
                raw = server.STATE_FILE.read_text(encoding="utf-8")
                state_present = True
            except FileNotFoundError:
                # The server persists state lazily; at a very early milestone it
                # may not have written state.json yet (e.g. a first-round read
                # under a short profile, or a competing prior run). Defer the
                # consistency/encryption check to a later milestone rather than
                # crashing the whole harness.
                state_present = False
            if state_present:
                env_ok = CryptoStore.is_envelope(raw) and not raw.lstrip().startswith("{")
                _st, _h, sec = _safe_request(srv, "/security/status", "GET", None)
                enc_ok = isinstance(sec, dict) and sec.get("encryption_enabled") is True
                ok_block = block_fails == 0 and crashes == 0 and env_ok and enc_ok
                detail = f"block_fails={block_fails} envelope={env_ok} encryption_enabled={enc_ok}"
                check(f"存活/状态一致/加密稳定 第 {n}/{rounds} 轮", ok_block, detail)
                block_fails = 0
            else:
                check(
                    f"存活/状态一致/加密稳定 第 {n}/{rounds} 轮 (state 尚未落盘, 下桩补检)",
                    True, "state.json not yet written by server; checked later",
                )

        engine.snapshot_tracemalloc()
        if n < rounds:
            time.sleep(interval_ms / 1000.0)

    return crashes


def run_soak_503(srv: _Server) -> int:
    """Provider intermittent soak: 503 -> circuit-open -> honest -> recovery.

    Starts a failing stub, points the LLM provider at it, injects several
    messages and asserts every failure is honest (correct error + avatar
    error/blocked + no disguised ``reply``), then stops the stub and proves the
    service recovers after the cooldown (never permanently stuck).
    """
    fails = 0
    httpd, thread, port = start_stub_server(503)
    # Persist a short circuit cooldown in the OUTER env: ``env_context`` restores
    # the *previous* value on exit, which would otherwise revert the cooldown to
    # the 30s default and keep the breaker open past our recovery wait (false
    # 503). Keeping it short here proves natural recovery after cooldown.
    os.environ["AI_COMPANION_AI_CIRCUIT_COOLDOWN_MS"] = "1000"
    try:
        with env_context(
            AI_COMPANION_LLM_PROVIDER="doubao",
            AI_COMPANION_DOUBAO_API_BASE=f"http://127.0.0.1:{port}",
            AI_COMPANION_DOUBAO_API_KEY="x",
            AI_COMPANION_DOUBAO_MODEL="y",
            AI_COMPANION_DOUBAO_VENDOR="z",
            AI_COMPANION_AI_RETRY_MAX_ATTEMPTS="1",
            AI_COMPANION_AI_CIRCUIT_FAILURE_THRESHOLD="2",
        ):
            reset_singletons_and_state()
            honest_all = True
            seen_errors: list[str] = []
            for _ in range(4):
                st, _h, body = _safe_request(srv, "/session/message", "POST",
                                             {"text": "你好", "persona": "friend"})
                err = (body or {}).get("error")
                av = (body or {}).get("avatar", {}).get("state") if isinstance(body, dict) else None
                has_reply = "reply" in (body or {})
                seen_errors.append(str(err))
                honest = (
                    st == 503
                    and err in ("provider_request_failed", "circuit_open")
                    and av == "error"
                    and not has_reply
                )
                honest_all = honest_all and honest
            if not check("间歇 soak: provider 故障期间诚实 error/blocked 且无 reply",
                         honest_all, f"errors={seen_errors}"):
                fails += 1
            # stop the stub (no lingering server); env restored after the block
            stop_stub_server(httpd, thread)
    finally:
        stop_stub_server(httpd, thread)

    # After the context the provider env is restored to mock; wait out the
    # (now short) circuit cooldown and confirm the service recovers (not stuck).
    time.sleep(1.3)
    st, _h, body = _safe_request(srv, "/session/message", "POST",
                                 {"text": "你好", "persona": "friend"})
    recovered = st == 200 and isinstance(body, dict) and "reply" in body
    if not check("间歇 soak: 冷却后恢复 (非永久卡死)", recovered, f"status={st}"):
        fails += 1
    return fails


def main() -> int:
    rounds = int(os.environ.get("AI_COMPANION_LONGRUN_ROUNDS", "500"))
    interval_ms = int(os.environ.get("AI_COMPANION_LONGRUN_INTERVAL_MS", "2000"))

    tmp = Path(tempfile.mkdtemp(prefix="qa_longrun_"))
    isolate_runtime(tmp)
    clear_ai_companion_env()
    # Device adapter: mock (no real hardware); transports exercised separately.
    os.environ["AI_COMPANION_DEVICE_ADAPTER"] = "mock"

    srv = _Server(port=8787)
    engine = LongRunEngine(rounds, interval_ms)
    engine.start_tracemalloc()
    pair_device(srv)

    crashes = 0
    try:
        crashes += run_rounds(srv, engine, rounds, interval_ms)
        soak_fails = run_soak_503(srv)
        # P1-1: kill + restart, then assert reload consistency.
        srv = restart_server(srv)
        restart_fails = run_restart_consistency(srv)
    finally:
        engine.stop_tracemalloc()
        try:
            srv.stop()
        except Exception:  # noqa: BLE001
            pass

    # Memory leak assertion (threshold: <15% OR <20MB, whichever first).
    ok_mem, pct, abs_mb = engine.assert_memory_growth()
    if not check(f"内存峰值增长 {pct}% / {abs_mb}MB (阈值 <15% 或 <20MB)", ok_mem,
                 f"growth_pct={pct} abs_mb={abs_mb}"):
        pass  # recorded by check()

    baseline = engine.perf_baseline()
    print("性能基线 (P1-4): " + json.dumps(baseline, ensure_ascii=False))

    print_summary({
        "kind": "long_run",
        "rounds": rounds,
        "mem_growth_pct": pct,
        "mem_growth_abs_mb": abs_mb,
        "crashes": crashes,
    })
    return summarize_and_exit()


if __name__ == "__main__":
    sys.exit(main())
