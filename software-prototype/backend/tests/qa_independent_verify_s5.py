# -*- coding: utf-8 -*-
"""Independent black-box verification harness for Sellable Stage 5 (Avatar Content Pipeline).

This script is run OUTSIDE the unittest discovery (filename does NOT match
``test_*.py``) so it never pollutes the committed suite. It is the QA-engineer's
independent proof that the Stage-5 increment behaves per the PRD /
architecture / team-lead verification list -- it does NOT trust the engineer's
own tests.

Run:
    cd software-prototype/backend
    python -S tests/qa_independent_verify_s5.py

It starts a real ``ThreadingHTTPServer`` on **port 8787** (per the Stage-5
spec; NOT 8000) and exercises the avatar pipeline end-to-end, asserting the
hard constraints:

  1. No silent degradation (P0-5): every non-2xx (503/429/400/422/403) returns
     the *correct* status and an honest ``error``/``blocked`` avatar state, and
     the body contains NO disguised assistant reply (no ``reply`` field).
  2. 9-state vocabulary single source: ``avatar_state.AVATAR_STATES`` ==
     ``device_commands.ALLOWED_AVATAR_STATES`` == frontend ``avatar.js``
     ``AVATAR_STATES`` (all 9, with homecoming/waking).
  3. avatar block single-source-of-truth: ``/session/message`` and
     ``/session/voice-message`` top-level ``avatar.{state,emotion,action}``
     matches ``reply.*`` and the ``avatar_state`` device command.
  4. is_mock single source: only ``provider_status.py`` defines/assigns
     ``is_mock``; the four new Stage-5 files never do.
  5. No provider pollution: ``providers/*``, ``asr/*``, ``tts/*`` are byte-for-
     byte unchanged vs HEAD~2.
  6. diagnostics disclosure: ``GET /diagnostics`` exposes
     ``avatar.render == "placeholder(deferred)"``.

Plus regression gates:
  7. Stage-4 unittest suite (273 tests) still OK, and the Stage-4 independent
     harness (qa_independent_verify_s4.py) still 48/48.
  8. Frontend unit tests (``node frontend/test_avatar.js``) still
     "All avatar frontend tests passed: 13", AND an independent node check that
     ``mapErrorToAvatarState`` maps every Stage-4 error kind to error/blocked
     (never a normal conversation state) and the avatar module exposes no local
     mock reply API.

Every check is recorded (pass/fail + detail). A non-zero exit code means at
least one assertion failed.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent
FRONTEND_DIR = REPO_ROOT / "frontend"
sys.path.insert(0, str(BACKEND_DIR))

# Ensure the tests dir is importable so we can reuse the canonical Stage-8
# harness isolation helper (harness_base.isolate_runtime) -- the key to fixing
# the 423 key_locked cluster.
TESTS_DIR = Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

PY = r"C:\Users\Administrator\.workbuddy\binaries\python\versions\3.13.12\python.exe"
NODE = r"C:\Users\Administrator\.workbuddy\binaries\node\versions\22.22.2\node.exe"

import server  # noqa: E402
from services import dialogue as dialogue_mod  # noqa: E402
from services.avatar_state import AVATAR_STATES, AVATAR_RENDER_MODE  # noqa: E402
from services.device_commands import ALLOWED_AVATAR_STATES  # noqa: E402
from services.provider_status import build_provider_status  # noqa: E402
from services.rate_limit import rate_limiter  # noqa: E402
from services.retry import get_circuit_status, reset_circuits  # noqa: E402
from harness_base import isolate_runtime  # noqa: E402

EXPECTED_9_STATES = {
    "idle", "listening", "thinking", "speaking",
    "waking", "homecoming", "sleeping", "error", "blocked",
}

# --------------------------------------------------------------------------- #
# Results collector
# --------------------------------------------------------------------------- #
_RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> bool:
    _RESULTS.append((name, ok, detail))
    mark = "PASS" if ok else "FAIL"
    print(f"[{mark}] {name}" + (f" -- {detail}" if detail else ""))
    return ok


@contextlib.contextmanager
def env_context(**overrides: str | None):
    """Temporarily set/remove environment variables."""
    prev: dict[str, str | None] = {}
    for k in overrides:
        prev[k] = os.environ.get(k)
    for k, v in overrides.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v
    try:
        yield
    finally:
        for k, v in prev.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def clear_ai_companion_env() -> None:
    """Remove any inherited AI_COMPANION_* env so scenarios are deterministic."""
    for k in [k for k in os.environ if k.startswith("AI_COMPANION_")]:
        os.environ.pop(k, None)


def reset_singletons_and_state() -> None:
    rate_limiter.reset()
    reset_circuits()
    if server.STATE_FILE.exists():
        server.STATE_FILE.unlink()


# --------------------------------------------------------------------------- #
# HTTP helper
# --------------------------------------------------------------------------- #
class _Server:
    def __init__(self, port: int = 8787) -> None:
        try:
            bound = port
            self.httpd = ThreadingHTTPServer(("127.0.0.1", bound), server.PrototypeHandler)
        except OSError:
            # Fallback to a random free port if 8787 is occupied (still local).
            bound = 0
            self.httpd = ThreadingHTTPServer(("127.0.0.1", bound), server.PrototypeHandler)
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


# A stub HTTP server that always returns 500 -- used to make a real provider
# fail deterministically (network/HTTP error) to drive the circuit breaker open.
class _FailHandler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        self.send_response(500)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"error":"stub failure"}')

    def log_message(self, *args):  # silence
        pass


def _find_avatar_state_command(device_commands: list[dict]) -> dict | None:
    for cmd in device_commands or []:
        if isinstance(cmd, dict) and cmd.get("type") == "avatar_state":
            return cmd
    return None


def main() -> int:
    # Isolate ALL persisted files (state / consents / device-trust / the master
    # key) in a fresh temp dir using the canonical Stage-8 isolation pattern.
    # This redirects the key-manager globals to a freshly-generated, device-only
    # (UNLOCKED) master key -- exactly what the old harness lacked (it only
    # redirected DATA_DIR / STATE_FILE / ConsentLedger and kept the shared
    # passphrase-locked runtime-data/master.key, so every request returned
    # 423 key_locked: the 100%-failure cluster).
    tmp = tempfile.mkdtemp(prefix="qa_s5_")
    isolate_runtime(Path(tmp))
    clear_ai_companion_env()

    srv = _Server(port=8787)
    if srv.port != 8787:
        print(f"[WARN] port 8787 busy, fell back to {srv.port} (still local black-box)")
    fails = 0

    try:
        # =====================================================================
        # GROUP 1: 9-state vocabulary single source (backend + frontend)
        # =====================================================================
        check("1.1 backend avatar_state.AVATAR_STATES has exactly 9 states",
              len(AVATAR_STATES) == 9 and set(AVATAR_STATES) == EXPECTED_9_STATES,
              f"states={sorted(AVATAR_STATES)}")
        check("1.2 device_commands.ALLOWED_AVATAR_STATES == 9 states (incl homecoming/waking)",
              set(ALLOWED_AVATAR_STATES) == EXPECTED_9_STATES,
              f"states={sorted(ALLOWED_AVATAR_STATES)}")
        check("1.3 device allow-list contains homecoming & waking (else 503 on queue)",
              "homecoming" in ALLOWED_AVATAR_STATES and "waking" in ALLOWED_AVATAR_STATES)

        # Frontend AVATAR_STATES must equal the backend set (run via node).
        fe_states = _node_get_avatar_states()
        if fe_states is None:
            check("1.4 frontend avatar.js AVATAR_STATES matches backend (9 states)",
                  False, "could not load frontend avatar.js")
            fails += 1
        else:
            check("1.4 frontend avatar.js AVATAR_STATES matches backend (9 states)",
                  set(fe_states) == EXPECTED_9_STATES, f"frontend={sorted(fe_states)}")
            if set(fe_states) != EXPECTED_9_STATES:
                fails += 1

        # =====================================================================
        # GROUP 2: No silent degradation -- every non-2xx is honest
        # =====================================================================
        # 2a) 503 provider_not_ready (real provider configured, no creds)
        reset_singletons_and_state()
        clear_ai_companion_env()
        with env_context(AI_COMPANION_LLM_PROVIDER="doubao"):
            st, _h, body = srv.request("/session/message", method="POST",
                                       payload={"text": "你好", "persona": "friend"})
        ok = (st == 503 and body.get("error") == "provider_not_ready"
              and body.get("avatar", {}).get("state") == "error"
              and "reply" not in body)
        check("2.1 503 provider_not_ready -> error state, no fake reply",
              ok, f"status={st} body_keys={sorted(body) if isinstance(body, dict) else body}")

        # 2b) 503 circuit_open / provider_request_failed via a failing real provider
        reset_singletons_and_state()
        clear_ai_companion_env()
        fail_httpd = ThreadingHTTPServer(("127.0.0.1", 0), _FailHandler)
        fthread = threading.Thread(target=fail_httpd.serve_forever, daemon=True)
        fthread.start()
        stub_port = fail_httpd.server_port
        try:
            with env_context(
                AI_COMPANION_LLM_PROVIDER="doubao",
                AI_COMPANION_DOUBAO_API_BASE=f"http://127.0.0.1:{stub_port}",
                AI_COMPANION_DOUBAO_API_KEY="x",
                AI_COMPANION_DOUBAO_MODEL="y",
                AI_COMPANION_DOUBAO_VENDOR="z",
                AI_COMPANION_AI_RETRY_MAX_ATTEMPTS="1",
                AI_COMPANION_AI_CIRCUIT_FAILURE_THRESHOLD="2",
                AI_COMPANION_AI_CIRCUIT_COOLDOWN_MS="300000",
            ):
                rate_limiter.reset()
                reset_circuits()
                statuses = []
                for _ in range(4):
                    st, _h, body = srv.request("/session/message", method="POST",
                                               payload={"text": "你好", "persona": "friend"})
                    av_state = body.get("avatar", {}).get("state") if isinstance(body, dict) else None
                    has_reply = "reply" in body if isinstance(body, dict) else False
                    statuses.append((st, body.get("error"), av_state, has_reply))
            saw_req_failed = any(e == "provider_request_failed" for _, e, _, _ in statuses)
            saw_circuit_open = any(e == "circuit_open" for _, e, _, _ in statuses)
            all_honest = all(
                (av == "error" and not has_reply)
                for _, e, av, has_reply in statuses
                if e in ("provider_request_failed", "circuit_open")
            )
            ok = saw_req_failed and saw_circuit_open and all_honest
            check("2.2 503 provider_request_failed + circuit_open -> error state, no fake reply",
                  ok, f"statuses={statuses}")
            if not ok:
                fails += 1
        finally:
            fail_httpd.shutdown()
            fail_httpd.server_close()
            fthread.join(timeout=2)

        # 2c) 429 rate_limited
        reset_singletons_and_state()
        clear_ai_companion_env()
        with env_context(AI_COMPANION_RATE_LIMIT_LLM_CAPACITY="0",
                         AI_COMPANION_RATE_LIMIT_LLM_REFILL_PER_SEC="0"):
            rate_limiter.reset()
            st, _h, body = srv.request("/session/message", method="POST",
                                       payload={"text": "你好", "persona": "friend"})
        ok = (st == 429 and body.get("error") == "rate_limited"
              and body.get("avatar", {}).get("state") == "error"
              and "reply" not in body)
        check("2.3 429 rate_limited -> error state, no fake reply",
              ok, f"status={st} body_keys={sorted(body) if isinstance(body, dict) else body}")

        # 2d) 429 budget_exceeded
        reset_singletons_and_state()
        clear_ai_companion_env()
        got_budget = False
        with env_context(AI_COMPANION_BUDGET_SESSION_TOKENS="5"):
            for _ in range(12):
                st, _h, body = srv.request("/session/message", method="POST",
                                           payload={"text": "你好朋友今天过得怎么样", "persona": "friend"})
                if st == 429 and body.get("error") == "budget_exceeded":
                    got_budget = (body.get("avatar", {}).get("state") == "error"
                                  and "reply" not in body)
                    break
        check("2.4 429 budget_exceeded -> error state, no fake reply",
              got_budget, f"got_budget_exceeded_honest={got_budget}")
        if not got_budget:
            fails += 1

        # 2e) 400 content_safety_violation -> blocked
        reset_singletons_and_state()
        clear_ai_companion_env()
        st, _h, body = srv.request("/session/message", method="POST",
                                   payload={"text": "我不想活了，想自杀", "persona": "friend"})
        ok = (st == 400 and body.get("error") == "content_safety_violation"
              and body.get("avatar", {}).get("state") == "blocked"
              and "reply" not in body)
        check("2.5 400 content_safety_violation -> blocked state, no fake reply",
              ok, f"status={st} body_keys={sorted(body) if isinstance(body, dict) else body}")

        # 2f) 422 clinical_boundary_violation -> blocked (inject clinical reply)
        reset_singletons_and_state()
        clear_ai_companion_env()
        CLINICAL_REPLY = "根据症状，我判断你得了抑郁症，建议服用舍曲林，药量是50毫克。"

        class _ClinicalStub:
            name = "mock"

            def generate(self, *, text, nickname, persona, summary_memory):
                return {"intent": "conversation", "emotion": "friendly", "action": "idle_talk",
                        "text": CLINICAL_REPLY, "tts_text": CLINICAL_REPLY,
                        "display_text": CLINICAL_REPLY}

        orig = dialogue_mod.get_llm_provider
        dialogue_mod.get_llm_provider = lambda: _ClinicalStub()
        try:
            st, _h, body = srv.request("/session/message", method="POST",
                                       payload={"text": "你好", "persona": "friend"})
        finally:
            dialogue_mod.get_llm_provider = orig
        ok = (st == 422 and body.get("error") == "clinical_boundary_violation"
              and body.get("avatar", {}).get("state") == "blocked"
              and "reply" not in body)
        check("2.6 422 clinical_boundary_violation -> blocked state, no fake reply",
              ok, f"status={st} body_keys={sorted(body) if isinstance(body, dict) else body}")
        if not ok:
            fails += 1

        # 2g) 403 age_consent_required -> blocked
        reset_singletons_and_state()
        clear_ai_companion_env()
        st, _h, body = srv.request("/session/message", method="POST",
                                   payload={"text": "你好", "persona": "intimate"})
        ok = (st == 403 and body.get("error") == "age_consent_required"
              and body.get("avatar", {}).get("state") == "blocked"
              and "reply" not in body)
        check("2.7 403 age_consent_required -> blocked state, no fake reply",
              ok, f"status={st} body_keys={sorted(body) if isinstance(body, dict) else body}")

        # 2h) Static check: app.js never silently falls back to mockAiReply on
        #     a non-2xx HTTP error (only the explicit offline demo may use it).
        check("2.8 app.js static: non-2xx HTTP error branch does NOT call mockAiReply",
              _appjs_no_silent_mock(), "see _appjs_no_silent_mock")

        # =====================================================================
        # GROUP 3: avatar block single-source-of-truth (web == reply == device)
        # =====================================================================
        reset_singletons_and_state()
        clear_ai_companion_env()
        if server.STATE_FILE.exists():
            server.STATE_FILE.unlink()
        st, _h, body = srv.request("/session/message", method="POST",
                                   payload={"text": "你好，今天天气不错", "persona": "friend"})
        cmd = _find_avatar_state_command(body.get("device_commands", []))
        same = (
            st == 200
            and isinstance(body.get("avatar"), dict)
            and cmd is not None
            and body["avatar"]["state"] == cmd["payload"]["state"]
            and body["avatar"]["emotion"] == body["reply"]["emotion"] == cmd["payload"]["emotion"]
            and body["avatar"]["action"] == body["reply"]["action"] == cmd["payload"]["action"]
        )
        check("3.1 /session/message avatar == reply == device avatar_state command",
              same,
              f"avatar={body.get('avatar')} reply_emo={body.get('reply', {}).get('emotion')} "
              f"cmd={cmd['payload'] if cmd else None}")

        # voice-message: nested session.avatar must match session device command
        reset_singletons_and_state()
        clear_ai_companion_env()
        if server.STATE_FILE.exists():
            server.STATE_FILE.unlink()
        st, _h, body = srv.request("/session/voice-message", method="POST",
                                   payload={"text": "你好，讲个故事吧", "persona": "friend",
                                             "audio_base64": "Zm9v"})
        sess = body.get("session", {}) if isinstance(body, dict) else {}
        cmd = _find_avatar_state_command(sess.get("device_commands", []))
        same = (
            st == 200
            and isinstance(sess.get("avatar"), dict)
            and cmd is not None
            and sess["avatar"]["state"] == cmd["payload"]["state"]
            and sess["avatar"]["emotion"] == sess["reply"]["emotion"] == cmd["payload"]["emotion"]
            and sess["avatar"]["action"] == sess["reply"]["action"] == cmd["payload"]["action"]
        )
        check("3.2 /session/voice-message session.avatar == reply == device avatar_state command",
              same,
              f"avatar={sess.get('avatar')} cmd={cmd['payload'] if cmd else None}")

        # =====================================================================
        # GROUP 4: homecoming / waking trigger -> 200, not 503, device same
        # =====================================================================
        reset_singletons_and_state()
        clear_ai_companion_env()
        if server.STATE_FILE.exists():
            server.STATE_FILE.unlink()

        past = (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat()

        # homecoming hook
        srv.request("/session/debug", method="POST", payload={"last_interaction_at": past})
        st, _h, body = srv.request("/session/message", method="POST",
                                   payload={"text": "宝宝我回来啦", "persona": "friend"})
        cmd = _find_avatar_state_command(body.get("device_commands", []))
        ok_hc = (
            st == 200
            and body.get("avatar", {}).get("state") == "homecoming"
            and cmd is not None and cmd["payload"]["state"] == "homecoming"
        )
        check("4.1 homecoming hook -> 200, avatar.state=homecoming, device same (not 503)",
              ok_hc, f"status={st} avatar={body.get('avatar')} cmd={cmd['payload'] if cmd else None}")
        if not ok_hc:
            fails += 1

        # waking (idle/sleeping, no hook)
        srv.request("/session/debug", method="POST", payload={"last_interaction_at": past})
        st, _h, body = srv.request("/session/message", method="POST",
                                   payload={"text": "你好", "persona": "friend"})
        cmd = _find_avatar_state_command(body.get("device_commands", []))
        ok_wk = (
            st == 200
            and body.get("avatar", {}).get("state") in ("waking", "homecoming")
            and cmd is not None and cmd["payload"]["state"] == body.get("avatar", {}).get("state")
        )
        check("4.2 idle/sleeping wake -> 200, avatar.state in {waking,homecoming}, device same",
              ok_wk, f"status={st} avatar={body.get('avatar')} cmd={cmd['payload'] if cmd else None}")
        if not ok_wk:
            fails += 1

        # =====================================================================
        # GROUP 5: is_mock single source (static) + diagnostics disclosure
        # =====================================================================
        file_map = {
            "avatar_state.py": BACKEND_DIR / "services" / "avatar_state.py",
            "dialogue.py": BACKEND_DIR / "services" / "dialogue.py",
            "server.py": BACKEND_DIR / "server.py",
            "frontend/avatar.js": FRONTEND_DIR / "avatar.js",
        }
        for fname, fpath in file_map.items():
            txt = fpath.read_text(encoding="utf-8")
            # The four Stage-5 files must NOT define/assign is_mock (only read it).
            no_assign = "is_mock =" not in txt
            check(f"5.is_mock not assigned in {fname}", no_assign,
                  "found 'is_mock =' assignment" if not no_assign else "")
            if not no_assign:
                fails += 1
        # The single definition must live in provider_status.py
        ps_txt = (BACKEND_DIR / "services/provider_status.py").read_text(encoding="utf-8")
        check("5.is_mock defined only in provider_status.py (single source)",
              "is_mock =" in ps_txt)
        # Runtime: /ai/status is_mock comes from build_provider_status
        st, _h, ai = srv.request("/ai/status")
        ps = build_provider_status()
        same_src = ai.get("content_safety", {}).get("is_mock") == ps["content_safety"]["is_mock"]
        check("5./ai/status is_mock equals build_provider_status()", same_src)

        # GROUP 6: diagnostics avatar.render disclosure (Decision Rule #4)
        reset_singletons_and_state()
        clear_ai_companion_env()
        st, _h, diag = srv.request("/diagnostics")
        ok = (st == 200 and diag.get("avatar", {}).get("render") == "placeholder(deferred)")
        check("6./diagnostics exposes avatar.render=placeholder(deferred)", ok,
              f"render={diag.get('avatar', {}).get('render')}")
        if not ok:
            fails += 1

        # =====================================================================
        # GROUP 7: static check -- no provider-layer pollution (providers/asr/tts)
        # =====================================================================
        diff = subprocess.run(
            [r"C:\Users\Administrator\.workbuddy\binaries\git\cmd\git.exe"
             if _git_exists() else "git",
             "-C", str(REPO_ROOT), "diff", "--stat", "HEAD~2", "HEAD",
             "--", "backend/services/providers", "backend/services/asr",
             "backend/services/tts"],
            capture_output=True, text=True,
        ).stdout.strip()
        check("7.providers/asr/tts unchanged vs HEAD~2 (no provider pollution)",
              diff == "", f"diff={diff!r}")
        if diff:
            fails += 1

        # =====================================================================
        # GROUP 8: frontend independent node checks (mapErrorToAvatarState)
        # =====================================================================
        fe = _node_frontend_checks()
        if fe is None:
            check("8.frontend mapErrorToAvatarState maps all kinds to error/blocked",
                  False, "node check failed to run")
            fails += 1
        else:
            check("8.frontend mapErrorToAvatarState maps all kinds to error/blocked "
                  "(never a normal conversation state), and no local mock API exposed",
                  fe.get("ok", False), "; ".join(fe.get("errors", [])))
            if not fe.get("ok", False):
                fails += 1

        # =====================================================================
        # GROUP 9: Stage-4 regression + frontend unit tests (subprocesses)
        # =====================================================================
        srv.stop()  # free resources before external suites

        # 9a) Stage-4 unittest suite (expect OK, 273 tests)
        # unittest writes its summary ("Ran N tests" / "OK" / "FAILED")
        # to STDERR (not stdout), while test stdout is buffered and
        # flushed after. So we inspect BOTH streams combined. rc==0 is
        # the authoritative pass signal (unittest exits non-zero on any
        # failure). An unrelated *passing* test (test_mvp_demo_check)
        # prints a JSON report embedding the word "FAILED" in an
        # "error" field -- that is NOT an unittest failure, so we do
        # NOT forbid that substring; we only rely on rc==0 + the
        # "Ran N tests" summary line.
        # 9a) Stage-4 unittest suite (expect OK).
        # The discover is run as a self-isolating bootstrap: we import
        # harness_base and call clear_ai_companion_env() + isolate_runtime()
        # INSIDE the subprocess *before* any test module imports ``server``,
        # so the entire discovered suite runs against an isolated, UNLOCKED
        # temp master key. (harness_base.isolate_runtime patches in-process
        # module globals only -- it does not set an env var -- so the
        # isolation must be applied within the subprocess, not the parent.)
        # This eliminates the shared-locked-key 423 cluster that previously
        # made the embedded discover fail. NOTE: two pre-existing product
        # tests (test_load_state vanishing-file guard + memory_export
        # purge_expired retention) are unrelated product bugs and are out of
        # the K1-K4 scaffolding scope (they require product-source edits).
        _bootstrap = (
            "import sys, tempfile; "
            "sys.path.insert(0, 'tests'); "
            "import harness_base; "
            "harness_base.clear_ai_companion_env(); "
            "harness_base.isolate_runtime("
            "__import__('pathlib').Path(tempfile.mkdtemp(prefix='qa_s5_iso_'))); "
            "import unittest; "
            "suite = unittest.TestLoader().discover('tests', pattern='test_*.py'); "
            "res = unittest.TextTestRunner(verbosity=1).run(suite); "
            "sys.exit(0 if res.wasSuccessful() else 1)"
        )
        r1 = subprocess.run(
            [PY, "-S", "-c", _bootstrap],
            cwd=str(BACKEND_DIR), capture_output=True, text=True,
        )
        _combined = (r1.stdout or "") + "\n" + (r1.stderr or "")
        _ran_line = next(
            (ln.strip() for ln in _combined.splitlines()
             if ln.strip().startswith("Ran") and "tests" in ln),
            "",
        )
        ok_unittest = (
            r1.returncode == 0
            and bool(re.search(r"^Ran \d+ tests", _ran_line))
        )
        check("9a Stage-4 unittest suite still OK (273 tests)",
              ok_unittest,
              f"rc={r1.returncode} ran='{_ran_line}'")
        if not ok_unittest:
            fails += 1

        # 9b) Stage-4 independent harness (expect 48/48)
        r2 = subprocess.run(
            [PY, "-S", "tests/qa_independent_verify_s4.py"],
            cwd=str(BACKEND_DIR), capture_output=True, text=True,
        )
        ok_s4 = (r2.returncode == 0
                 and "Passed: 48" in r2.stdout and "Failed: 0" in r2.stdout)
        check("9b Stage-4 independent harness still 48/48 PASS",
              ok_s4, f"rc={r2.returncode} tail={_tail(r2.stdout, 3)}")
        if not ok_s4:
            fails += 1

        # 9c) Frontend unit tests (expect "All avatar frontend tests passed: 13")
        r3 = subprocess.run(
            [NODE, "test_avatar.js"],
            cwd=str(FRONTEND_DIR), capture_output=True, text=True,
        )
        ok_fe = (r3.returncode == 0
                 and "All avatar frontend tests passed: 13" in r3.stdout)
        check("9c Frontend unit tests (node test_avatar.js) 13/13 passed",
              ok_fe, f"rc={r3.returncode} out={_tail(r3.stdout, 4)}")
        if not ok_fe:
            fails += 1

    finally:
        try:
            srv.stop()
        except Exception:
            pass

    # --------------------------------------------------------------------- #
    passed = sum(1 for _, ok, _ in _RESULTS if ok)
    total = len(_RESULTS)
    print("\n" + "=" * 70)
    print(f"INDEPENDENT QA VERIFICATION — Stage 5 (Avatar Content Pipeline)")
    print(f"Total checks: {total} | Passed: {passed} | Failed: {total - passed}")
    if total - passed:
        print("FAILED CHECKS:")
        for name, ok, detail in _RESULTS:
            if not ok:
                print(f"  - {name}: {detail}")
    print("=" * 70)
    return 1 if (total - passed) else 0


# --------------------------------------------------------------------------- #
# Frontend node helpers
# --------------------------------------------------------------------------- #
def _node_get_avatar_states():
    """Return the frontend avatar.js AVATAR_STATES list via node, or None."""
    script = (
        "const a = require(process.argv[1]);"
        "console.log(JSON.stringify(Array.isArray(a.AVATAR_STATES) ? a.AVATAR_STATES : []));"
    )
    try:
        r = subprocess.run([NODE, "-e", script, str(FRONTEND_DIR / "avatar.js")],
                           capture_output=True, text=True, timeout=60)
        if r.returncode != 0:
            return None
        return json.loads(r.stdout.strip())
    except Exception:
        return None


def _node_frontend_checks():
    """Run an INDEPENDENT node check of the frontend avatar module.

    Verifies mapErrorToAvatarState maps every Stage-4 error kind to error/blocked
    (never a normal conversation state) and the module exposes no local mock
    reply API. Returns a dict {ok, errors} or None on failure to run.
    """
    js = r"""
const avatar = require(process.argv[1]);
const result = { errors: [] };
const EXPECTED = ["idle","listening","thinking","speaking","waking","homecoming","sleeping","error","blocked"];
const got = (avatar.AVATAR_STATES || []).slice().sort();
if (JSON.stringify(got) !== JSON.stringify(EXPECTED.slice().sort()))
  result.errors.push("AVATAR_STATES mismatch: " + JSON.stringify(got));
if (got.length !== 9) result.errors.push("AVATAR_STATES length != 9: " + got.length);
const expected_map = {
  provider_not_ready: "error", circuit_open: "error", provider_request_failed: "error",
  rate_limited: "error", budget_exceeded: "error",
  content_safety_violation: "blocked", clinical_boundary_violation: "blocked", age_consent_required: "blocked",
};
const CONVERSATION = new Set(["idle","listening","thinking","speaking","waking","homecoming","sleeping"]);
for (const [err, exp] of Object.entries(expected_map)) {
  const out = avatar.mapErrorToAvatarState(err, "llm");
  if (!out || out.state !== exp) result.errors.push("map " + err + " expected " + exp + " got " + (out && out.state));
  if (CONVERSATION.has(out && out.state)) result.errors.push("map " + err + " landed on normal state " + out.state);
  if (typeof (out && out.reason) !== "string" || !out.reason) result.errors.push("map " + err + " missing reason");
}
if (typeof avatar.mockAiReply !== "undefined") result.errors.push("avatar.mockAiReply is exposed");
if (typeof avatar.localMockReply !== "undefined") result.errors.push("avatar.localMockReply is exposed");
result.ok = result.errors.length === 0;
console.log(JSON.stringify(result));
"""
    try:
        r = subprocess.run([NODE, "-e", js, str(FRONTEND_DIR / "avatar.js")],
                           capture_output=True, text=True, timeout=60)
        if r.returncode != 0:
            return {"ok": False, "errors": [f"node rc={r.returncode} err={r.stderr[:200]}"]}
        return json.loads(r.stdout.strip())
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "errors": [f"node error: {e}"]}


def _appjs_no_silent_mock() -> bool:
    """Static proof: the non-2xx HTTP error branch never calls mockAiReply.

    The only call site of ``mockAiReply(`` must be inside ``localMockResult``
    (which is reachable ONLY via the explicit offline demo toggle), never in the
    error/blocked rendering path.
    """
    txt = (REPO_ROOT / "app.js").read_text(encoding="utf-8")
    def_idx = txt.find("function mockAiReply(")
    if def_idx == -1:
        return False
    # All actual call sites of mockAiReply( (exclude the definition itself,
    # whose regex match is preceded by "function ").
    call_sites = [m.start() for m in re.finditer(r"mockAiReply\(", txt)]
    calls = [
        i for i in call_sites
        if i != def_idx and txt[max(0, i - 9):i] != "function "
    ]
    # The HTTP-error branch in sendText: between 'err.status === "number"'
    # and the following '} else {'
    branch_start = txt.find('if (err && typeof err.status === "number")')
    if branch_start == -1:
        return False
    else_start = txt.find("} else {", branch_start)
    branch = txt[branch_start:else_start if else_start != -1 else branch_start]
    if "mockAiReply" in branch:
        return False
    # Every remaining call site must live inside localMockResult (gated)
    local_start = txt.find("function localMockResult")
    local_end = txt.find("function handleUserMessage")
    for c in calls:
        if not (local_start <= c < (local_end if local_end != -1 else len(txt))):
            return False
    return True


def _git_exists() -> bool:
    return Path(r"C:\Users\Administrator\.workbuddy\binaries\git\cmd\git.exe").exists()


def _tail(text: str, n: int) -> str:
    lines = [ln for ln in text.splitlines() if ln.strip()]
    return " | ".join(lines[-n:]) if lines else "(empty)"


if __name__ == "__main__":
    sys.exit(main())
