# -*- coding: utf-8 -*-
"""Independent black-box verification harness for Sellable Stage 6 (UX & App Control).

This script is run OUTSIDE the unittest discovery (filename does NOT match
``test_*.py``) so it never pollutes the committed suite. It is the QA-engineer's
independent proof that the Stage-6 increment behaves per the PRD / architecture /
team-lead verification list -- it does NOT trust the engineer's own tests.

Run:
    cd software-prototype/backend
    python -S tests/qa_independent_verify_s6.py

It starts a real ``ThreadingHTTPServer`` on **port 8787** (falls back to a random
free port if 8787 is occupied) and exercises the Stage-6 UX control closure
end-to-end with ``urllib`` + a controlled environment, UTF-8 JSON, avoiding the
terminal GBK encoding pitfall. All persisted files (state / consents / device
trust) are redirected to an isolated temp dir so ``runtime-data`` is never touched.

Verified paths (decision points from the team-lead verification list):

  G1 First-run wizard gate (POST /consents + GET /consents)
  G2 Memory toggle (POST /memory/full-history + GET)
  G3 Delete (decision #1): summary+full history cleared; consent ledger AND
     device pairing records preserved (append-only, never physically deleted)
  G4 Export (GET /memory/export, default + anonymize)
  G5 Honest disclosure (GET /ai/status, GET /providers/status, GET /diagnostics)
  G6 Device honest pairing (GET /device/adapter/status -- mock runner, no fake "connected")
  G7 No silent degradation (invalid scope -> honest 400, server stays alive)

Every check is recorded (pass/fail + detail). A non-zero exit code means at
least one assertion failed.
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
from datetime import datetime, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent
sys_path_prepended = False
if str(BACKEND_DIR) not in __import__("sys").path:
    __import__("sys").path.insert(0, str(BACKEND_DIR))

import sys  # noqa: E402

sys.path.insert(0, str(BACKEND_DIR))

import server  # noqa: E402
from services.policy_version import PolicyVersion  # noqa: E402
from services import consent_ledger as consent_ledger_mod  # noqa: E402
from services import device_pairing as device_pairing_mod  # noqa: E402
from services.consent_ledger import ConsentLedger  # noqa: E402
from services.device_pairing import DeviceTrustLedger  # noqa: E402

# Substrings that would constitute a *fake* "connected real device" disclosure.
# Per decision #4 the mock runner must NEVER claim a real hardware connection.
FORBIDDEN_DEVICE_TEXT = [
    "已连接真实设备",
    "已连接设备",
    "connected real device",
    "connected real hardware",
]

# --------------------------------------------------------------------------- #
# Results collector
# --------------------------------------------------------------------------- #
_RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> bool:
    _RESULTS.append((name, ok, detail))
    mark = "PASS" if ok else "FAIL"
    print(f"[{mark}] {name}" + (f" -- {detail}" if detail else ""))
    return ok


# --------------------------------------------------------------------------- #
# Environment isolation
# --------------------------------------------------------------------------- #
def clear_ai_companion_env() -> None:
    """Remove any inherited AI_COMPANION_* env so scenarios are deterministic."""
    for k in [k for k in os.environ if k.startswith("AI_COMPANION_")]:
        os.environ.pop(k, None)


def reset_s6() -> None:
    """Reset every persisted file the Stage-6 paths touch (isolated temp dir)."""
    for f in (
        server.STATE_FILE,
        consent_ledger_mod.DEFAULT_CONSENTS_FILE,
        device_pairing_mod.DEFAULT_TRUST_FILE,
    ):
        if f.exists():
            f.unlink()


def seed_conversation_memory(srv, summary_items, full_items) -> None:
    """Pre-load conversation memory through the product's own persistence layer.

    This is legitimate harness setup (we use ``server.save_state`` -- the real
    storage function, not a back-door). The DELETE / GET endpoints are then
    exercised as genuine HTTP calls.
    """
    state = json.loads(json.dumps(server.DEFAULT_STATE, ensure_ascii=False))
    state["summaryMemory"] = list(summary_items)
    state["fullHistory"] = list(full_items)
    state["fullHistoryEnabled"] = bool(full_items)
    server.save_state(state)


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# --------------------------------------------------------------------------- #
# HTTP helper
# --------------------------------------------------------------------------- #
class _Server:
    def __init__(self, port: int = 8787) -> None:
        try:
            self.httpd = ThreadingHTTPServer(("127.0.0.1", port), server.PrototypeHandler)
            bound = port
        except OSError:
            # Fall back to a random free port if 8787 is occupied (still local).
            self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.PrototypeHandler)
            bound = 0
        self.port = self.httpd.server_port
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.port}"

    def stop(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)

    def request(self, path: str, method: str = "GET", payload: dict | None = None):
        body = None
        if payload is not None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = Request(
            f"{self.base}{path}",
            data=body,
            headers={"Content-Type": "application/json; charset=utf-8"},
            method=method,
        )
        try:
            with urlopen(req, timeout=15) as resp:
                return resp.status, dict(resp.headers), json.loads(resp.read().decode("utf-8"))
        except HTTPError as e:
            raw = e.read().decode("utf-8", errors="replace")
            try:
                data = json.loads(raw)
            except json.JSONDecodeError:
                data = {"error": raw}
            return e.code, dict(e.headers), data


# --------------------------------------------------------------------------- #
# Recursive honesty helpers
# --------------------------------------------------------------------------- #
def _deep_has_true_flag(obj, key: str) -> bool:
    """Return True if any ``{key: True}`` exists anywhere in the structure."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == key and v is True:
                return True
            if isinstance(v, (dict, list)):
                if _deep_has_true_flag(v, key):
                    return True
    elif isinstance(obj, list):
        for item in obj:
            if _deep_has_true_flag(item, key):
                return True
    return False


def _has_forbidden_text(text: str) -> bool:
    low = text.lower()
    return any(f.lower() in low for f in FORBIDDEN_DEVICE_TEXT)


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #
def main() -> int:
    # Isolate all persisted files in a temp dir so we never touch runtime-data.
    tmp = tempfile.mkdtemp(prefix="qa_s6_")
    server.DATA_DIR = Path(tmp)
    server.STATE_FILE = Path(tmp) / "state.json"
    # Redirect the consent ledger + device trust ledger to the isolated temp
    # dir. IMPORTANT: get_default() resolves DEFAULT_CONSENTS_FILE /
    # DEFAULT_TRUST_FILE against the *module* globals (method free-variables are
    # looked up in the defining module's namespace, NOT the class body), so we
    # must patch the module-level constants -- patching only the class attribute
    # would be silently ignored and the harness would pollute runtime-data.
    consent_ledger_mod.DEFAULT_CONSENTS_FILE = Path(tmp) / "consents.json"
    device_pairing_mod.DEFAULT_TRUST_FILE = Path(tmp) / "device_trust.json"
    # Keep the class attributes in sync too (harmless; covers any direct reads).
    ConsentLedger.DEFAULT_CONSENTS_FILE = consent_ledger_mod.DEFAULT_CONSENTS_FILE
    DeviceTrustLedger.DEFAULT_TRUST_FILE = device_pairing_mod.DEFAULT_TRUST_FILE

    # Deterministic, mock-everything environment (no inherited secrets / config).
    clear_ai_companion_env()
    os.environ["AI_COMPANION_DEVICE_ADAPTER"] = "mock"

    srv = _Server(port=8787)
    if srv.port != 8787:
        print(f"[WARN] port 8787 busy, fell back to {srv.port} (still local black-box)")

    # The exact policy version the product reports (and the frontend sends to
    # POST /consents). NOTE: the PRD prose says "v1.0.0" but the single source
    # of truth PolicyVersion.current() is "1.0.0"; the frontend reads this from
    # GET /policy and forwards it, so the gate must be tested with this value.
    _st, _h, policy = srv.request("/policy")
    current_version = str(policy.get("policy_version") or PolicyVersion.current())

    fails = 0
    try:
        # =====================================================================
        # G1 — First-run wizard gate (POST /consents + GET /consents)
        # =====================================================================
        reset_s6()
        _st, _h, consents0 = srv.request("/consents")
        active0 = (
            consents0.get("scopes", {})
            .get("policy_agreement", {})
            .get("active", False)
        )
        if not check("1.1 初始 GET /consents 无 active policy_agreement (门禁拦截)",
                     active0 is False, f"active={active0}"):
            fails += 1
        if not check("1.2 初始账本 record_count == 0",
                     consents0.get("record_count") == 0, f"record_count={consents0.get('record_count')}"):
            fails += 1

        # Grant at the CURRENT policy version (matches the real frontend flow).
        _st, _h, grant_body = srv.request(
            "/consents", method="POST",
            payload={"scopes": ["policy_agreement", "adult_opt_in"],
                     "policy_version": current_version},
        )
        if not check("1.3 POST /consents 授权返回 200",
                     _st == 200, f"status={_st}"):
            fails += 1
        _st, _h, consents1 = srv.request("/consents")
        pa = consents1.get("scopes", {}).get("policy_agreement", {})
        ao = consents1.get("scopes", {}).get("adult_opt_in", {})
        if not check("1.4 授权后 policy_agreement.active == True",
                     pa.get("active") is True, f"active={pa.get('active')}"):
            fails += 1
        if not check("1.5 授权后 adult_opt_in.active == True",
                     ao.get("active") is True, f"active={ao.get('active')}"):
            fails += 1
        if not check("1.6 账本 append-only: record_count == 2 (不归零/不减少)",
                     consents1.get("record_count") == 2, f"record_count={consents1.get('record_count')}"):
            fails += 1

        # A non-current policy version must NOT satisfy the gate (forces re-consent).
        _st, _h, _ = srv.request(
            "/consents", method="POST",
            payload={"scopes": ["policy_agreement"], "policy_version": "v9.9.9-future"},
        )
        _st, _h, consents2 = srv.request("/consents")
        if not check("1.7 非当前版本授权不激活门禁 (active=False, 强制重授权)",
                     consents2.get("scopes", {}).get("policy_agreement", {}).get("active") is False,
                     f"active={consents2.get('scopes', {}).get('policy_agreement', {}).get('active')}"):
            fails += 1
        if not check("1.8 账本持续 append-only (record_count 不减少)",
                     consents2.get("record_count") == 3, f"record_count={consents2.get('record_count')}"):
            fails += 1

        # =====================================================================
        # G2 — Memory toggle (POST /memory/full-history + GET)
        # =====================================================================
        reset_s6()
        _st, _h, m0 = srv.request("/memory/full-history")
        if not check("2.1 GET /memory/full-history 默认 enabled=False",
                     m0.get("enabled") is False, f"enabled={m0.get('enabled')}"):
            fails += 1
        _st, _h, m1 = srv.request("/memory/full-history", method="POST",
                                  payload={"enabled": True})
        if not check("2.2 POST enabled=True -> 200 且回显 True",
                     _st == 200 and m1.get("enabled") is True, f"status={_st} enabled={m1.get('enabled')}"):
            fails += 1
        _st, _h, m2 = srv.request("/memory/full-history")
        if not check("2.3 再次 GET 回显 enabled=True",
                     m2.get("enabled") is True, f"enabled={m2.get('enabled')}"):
            fails += 1
        _st, _h, m3 = srv.request("/memory/full-history", method="POST",
                                  payload={"enabled": False})
        _st, _h, m4 = srv.request("/memory/full-history")
        if not check("2.4 切回 enabled=False 回显正确",
                     m4.get("enabled") is False, f"enabled={m4.get('enabled')}"):
            fails += 1

        # =====================================================================
        # G3 — Delete (decision #1): clear conversation memory; preserve ledger
        #      AND device pairing records (append-only, never physically deleted)
        # =====================================================================
        reset_s6()
        # Give the consent ledger a record > 0 so "not physically deleted" is meaningful.
        srv.request(
            "/consents", method="POST",
            payload={"scopes": ["policy_agreement", "adult_opt_in"],
                     "policy_version": current_version},
        )
        # Pair a real device (pair + confirm) so pairing-record preservation is meaningful.
        _st, _h, pair = srv.request("/device/pair", method="POST",
                                   payload={"device_id": "qa-device"})
        token = pair.get("pairing_token")
        _st, _h, conf = srv.request(
            "/device/pair/confirm", method="POST",
            payload={"device_id": "qa-device", "token": token},
        )
        if not check("3.1 设备配对成功 (paired=True)",
                     conf.get("paired") is True, f"confirm={conf}"):
            fails += 1
        _st, _h, trust0 = srv.request("/device/trust")
        trust_count0 = trust0.get("record_count")
        paired0 = [d for d in trust0.get("paired_devices", [])
                   if d.get("device_id") == "qa-device"]
        if not check("3.2 配对记录存在 (paired_devices 含 qa-device)",
                     len(paired0) == 1, f"paired={trust0.get('paired_devices')}"):
            fails += 1

        # Pre-load conversation memory via the product's own storage layer.
        seed_conversation_memory(
            srv,
            ["summary line one", "summary line two", "summary line three"],
            [{"user": "hello there", "ai": "hi back", "time": _utcnow_iso()}],
        )
        _st, _h, sm = srv.request("/memory/summary")
        _st, _h, fh = srv.request("/memory/full-history")
        if not check("3.3 预置 summaryMemory 非空",
                     len(sm.get("items", [])) == 3, f"items={len(sm.get('items', []))}"):
            fails += 1
        if not check("3.4 预置 fullHistory 非空",
                     len(fh.get("items", [])) == 1, f"items={len(fh.get('items', []))}"):
            fails += 1

        # Ledger count BEFORE delete.
        _st, _h, cons_before = srv.request("/consents")
        ledger_before = cons_before.get("record_count")

        # The delete (decision #1).
        _st, _h, del_body = srv.request("/memory/full-history", method="DELETE")
        if not check("3.5 DELETE -> 200 且 summary_cleared=True 且 items=[]",
                     _st == 200 and del_body.get("summary_cleared") is True
                     and del_body.get("items") == [],
                     f"status={_st} body={del_body}"):
            fails += 1
        _st, _h, fh2 = srv.request("/memory/full-history")
        _st, _h, sm2 = srv.request("/memory/summary")
        if not check("3.6 删除后 fullHistory 为空",
                     fh2.get("items") == [], f"items={fh2.get('items')}"):
            fails += 1
        if not check("3.7 删除后 summaryMemory 为空",
                     sm2.get("items") == [], f"items={sm2.get('items')}"):
            fails += 1
        _st, _h, cons_after = srv.request("/consents")
        if not check("3.8 同意账本不被物理删除 (record_count 不变)",
                     cons_after.get("record_count") == ledger_before,
                     f"before={ledger_before} after={cons_after.get('record_count')}"):
            fails += 1
        _st, _h, trust1 = srv.request("/device/trust")
        paired1 = [d for d in trust1.get("paired_devices", [])
                   if d.get("device_id") == "qa-device"]
        if not check("3.9 配对记录保留 (record_count 不变且仍 paired)",
                     trust1.get("record_count") == trust_count0
                     and len(paired1) == 1,
                     f"trust_before={trust_count0} trust_after={trust1.get('record_count')} "
                     f"paired={trust1.get('paired_devices')}"):
            fails += 1

        # =====================================================================
        # G4 — Export (GET /memory/export, default + anonymize)
        # =====================================================================
        reset_s6()
        seed_conversation_memory(
            srv,
            ["user note alpha", "user note beta"],
            [{"user": "my secret line", "ai": "reply text", "time": _utcnow_iso()}],
        )
        _st, _h, exp = srv.request("/memory/export")
        if not check("4.1 GET /memory/export 结构合法 (memory.export.v1)",
                     exp.get("schema_version") == "memory.export.v1"
                     and "summaryMemory" in exp and "fullHistory" in exp,
                     f"schema={exp.get('schema_version')}"):
            fails += 1
        if not check("4.2 导出默认 anonymized=False",
                     exp.get("anonymized") is False, f"anonymized={exp.get('anonymized')}"):
            fails += 1
        if not check("4.3 导出含预置数据",
                     len(exp.get("summaryMemory", [])) == 2
                     and len(exp.get("fullHistory", [])) == 1,
                     f"summary={len(exp.get('summaryMemory', []))} full={len(exp.get('fullHistory', []))}"):
            fails += 1
        _st, _h, exp_anon = srv.request("/memory/export?anonymize=true")
        if not check("4.4 匿名化导出 anonymized=True",
                     exp_anon.get("anonymized") is True, f"anonymized={exp_anon.get('anonymized')}"):
            fails += 1
        fh_anon = exp_anon.get("fullHistory", [])
        user0 = fh_anon[0].get("user", "") if fh_anon else ""
        if not check("4.5 匿名化后 user 字段被稳定哈希替换 (anon:)",
                     isinstance(user0, str) and user0.startswith("anon:"),
                     f"user0={user0!r}"):
            fails += 1

        # =====================================================================
        # G5 — Honest disclosure (GET /ai/status, /providers/status, /diagnostics)
        # =====================================================================
        reset_s6()
        _st, _h, ai = srv.request("/ai/status")
        cs = ai.get("content_safety") if isinstance(ai.get("content_safety"), dict) else {}
        if not check("5.1 /ai/status content_safety.is_mock 存在且为 True (mock)",
                     cs.get("is_mock") is True, f"content_safety={cs}"):
            fails += 1
        if not check("5.2 /ai/status 全响应绝不出现 can_claim_real_ai=true",
                     not _deep_has_true_flag(ai, "can_claim_real_ai"),
                     "found can_claim_real_ai=true" if _deep_has_true_flag(ai, "can_claim_real_ai") else ""):
            fails += 1
        _st, _h, prov = srv.request("/providers/status")
        prov_ok = all(
            prov.get("providers", {}).get(k, {}).get("is_mock") is True
            for k in ("llm", "asr", "tts")
        )
        if not check("5.3 /providers/status 各 provider is_mock=True (mock 全开)",
                     prov_ok, f"providers={prov.get('providers')}"):
            fails += 1
        if not check("5.4 /providers/status can_claim_real_ai=False",
                     prov.get("can_claim_real_ai") is False,
                     f"can_claim_real_ai={prov.get('can_claim_real_ai')}"):
            fails += 1
        _st, _h, diag = srv.request("/diagnostics")
        if not check("5.5 /diagnostics 含 avatar.render 诚实披露",
                     isinstance(diag.get("avatar"), dict) and "render" in diag["avatar"],
                     f"avatar={diag.get('avatar')}"):
            fails += 1
        if not check("5.6 /diagnostics 全响应绝不出现 can_claim_real_ai=true",
                     not _deep_has_true_flag(diag, "can_claim_real_ai"),
                     "found can_claim_real_ai=true" if _deep_has_true_flag(diag, "can_claim_real_ai") else ""):
            fails += 1

        # =====================================================================
        # G6 — Device honest pairing (GET /device/adapter/status)
        # =====================================================================
        reset_s6()
        _st, _h, dev = srv.request("/device/adapter/status")
        adapter = dev.get("adapter", {})
        if not check("6.1 /device/adapter/status adapter.is_mock=True (mock runner)",
                     adapter.get("is_mock") is True, f"adapter={adapter}"):
            fails += 1
        if not check("6.2 adapter.selected==mock 且 transport==mock",
                     adapter.get("selected") == "mock" and adapter.get("transport") == "mock",
                     f"selected={adapter.get('selected')} transport={adapter.get('transport')}"):
            fails += 1
        raw_dev = json.dumps(dev, ensure_ascii=False)
        if not check("6.3 响应不含冒充真实设备文案 (已连接设备/connected real device)",
                     not _has_forbidden_text(raw_dev), f"raw={raw_dev[:160]}"):
            fails += 1

        # =====================================================================
        # G7 — No silent degradation (invalid scope -> honest 400, no crash)
        # =====================================================================
        reset_s6()
        _st, _h, bad = srv.request(
            "/consents", method="POST",
            payload={"scopes": ["not_a_real_scope"], "policy_version": current_version},
        )
        if not check("7.1 非法 scope -> 400 诚实错误 (不崩溃/不伪装)",
                     _st == 400 and isinstance(bad, dict) and "error" in bad,
                     f"status={_st} body={bad}"):
            fails += 1
        # Server must still be alive and honest afterwards.
        _st, _h, cons = srv.request("/consents")
        if not check("7.2 非法请求后服务仍可用 (无静默降级/崩溃)",
                     _st == 200 and isinstance(cons, dict) and "scopes" in cons,
                     f"status={_st}"):
            fails += 1

    finally:
        srv.stop()

    # --------------------------------------------------------------------- #
    passed = sum(1 for _, ok, _ in _RESULTS if ok)
    total = len(_RESULTS)
    print("\n" + "=" * 70)
    print("INDEPENDENT QA VERIFICATION — Stage 6 (UX & App Control)")
    print(f"Policy version used for gate: {current_version}")
    print(f"Total checks: {total} | Passed: {passed} | Failed: {total - passed}")
    if total - passed:
        print("FAILED CHECKS:")
        for name, ok, detail in _RESULTS:
            if not ok:
                print(f"  - {name}: {detail}")
    print("=" * 70)
    return 1 if (total - passed) else 0


if __name__ == "__main__":
    sys.exit(main())
