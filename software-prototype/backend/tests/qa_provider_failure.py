# -*- coding: utf-8 -*-
"""Stage 8 provider-failure harness (P0-3 / P1-3 / §0 Q7).

Reuses the Stage-5 black-box fault-injection playbook (via ``qa_fault_inject``):
a process-internal 503 stub makes the real provider fail (circuit-open), and
env gates drive rate-limit / budget / content-safety / clinical / age-consent
failures. Every failure is asserted HONEST per the Decision Rule:

  * correct HTTP status + correct ``error`` kind,
  * honest ``avatar.state`` in ``{error, blocked}`` (never a normal state),
  * the response body contains NO disguised ``reply`` field.

It then runs an intermittent soak (``ProviderSoakRunner``) proving circuit-open
-> recovery is honest and never permanently stuck. Finally it confirms the
observable diagnostics contain no plaintext secret / envelope leak (P1-2).

Exit code: 0 if every check passed, 1 otherwise. ``run_regression.py`` reads the
``SUMMARY {json}`` line.

Zero third-party dependencies (Python 3.13 stdlib only). No product source is
modified -- faults are injected entirely via env + a local stub server + a
runtime provider stub (the last only patches a module global inside this
process, identical to the Stage-5 independent harness).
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
from services import dialogue as dialogue_mod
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
from qa_netfail_asserts import assert_no_secret_leak
from qa_provider_soak import ProviderSoakRunner

DEVICE_ID = "prototype-device"


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _post_chat(srv: _Server, text: str, persona: str = "friend") -> tuple[int, dict]:
    """Post one chat message; return ``(status, body)`` (never raises)."""
    try:
        st, _h, body = srv.request("/session/message", "POST",
                                   {"text": text, "persona": persona})
        return st, body if isinstance(body, dict) else {}
    except URLError:
        return 0, {}
    except Exception:  # noqa: BLE001
        return 0, {}


def _honest(status: int, body: dict, *, ok_states: set[str], ok_errors: set[str]) -> bool:
    """True iff the response is an honest failure (correct status/error/state, no reply)."""
    err = body.get("error")
    av = (body.get("avatar") or {}).get("state")
    has_reply = "reply" in body
    return (
        status in (400, 403, 422, 429, 503)
        and err in ok_errors
        and av in ok_states
        and not has_reply
    )


# --------------------------------------------------------------------------- #
# Per-fault injectors
# --------------------------------------------------------------------------- #
def inject_provider_503_circuit(srv: _Server) -> int:
    """Real provider -> 503 stub -> ``provider_request_failed`` / ``circuit_open``."""
    fails = 0
    httpd, thread, port = start_stub_server(503)
    # Persist a short circuit cooldown in the OUTER env: ``env_context`` restores
    # the *previous* value on exit, which would otherwise revert the cooldown to
    # the 30s default and keep the breaker open past our recovery wait (false
    # 503).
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
            seen: list[tuple[int, str | None, str | None]] = []
            for _ in range(4):
                st, body = _post_chat(srv, "你好", "friend")
                err = body.get("error")
                av = (body.get("avatar") or {}).get("state")
                seen.append((st, err, av))
                if not _honest(st, body, ok_states={"error"},
                               ok_errors={"provider_request_failed", "circuit_open"}):
                    honest_all = False
            if not check(
                "Provider 503: 诚实 error (provider_request_failed/circuit_open) 且无 reply",
                honest_all, f"seen={seen}",
            ):
                fails += 1
        # Provider restored to mock; wait out the (now short) cooldown; recover.
        time.sleep(1.3)
        st, body = _post_chat(srv, "你好", "friend")
        recovered = st == 200 and "reply" in body
        if not check("Provider 503: 冷却后恢复 (非永久卡死)", recovered, f"status={st}"):
            fails += 1
    finally:
        stop_stub_server(httpd, thread)
    return fails


def inject_rate_limit(srv: _Server) -> int:
    """Zero LLM capacity -> 429 ``rate_limited``."""
    fails = 0
    reset_singletons_and_state()
    clear_ai_companion_env()
    with env_context(
        AI_COMPANION_RATE_LIMIT_LLM_CAPACITY="0",
        AI_COMPANION_RATE_LIMIT_LLM_REFILL_PER_SEC="0",
    ):
        from services.rate_limit import rate_limiter
        rate_limiter.reset()
        st, body = _post_chat(srv, "你好", "friend")
    ok = _honest(st, body, ok_states={"error"}, ok_errors={"rate_limited"})
    if not check("Provider 429 rate_limited: 诚实 error 且无 reply", ok,
                 f"status={st} error={body.get('error')}"):
        fails += 1
    return fails


def inject_budget(srv: _Server) -> int:
    """Tiny session token budget -> 429 ``budget_exceeded``."""
    fails = 0
    reset_singletons_and_state()
    clear_ai_companion_env()
    got = False
    with env_context(AI_COMPANION_BUDGET_SESSION_TOKENS="5"):
        for _ in range(12):
            st, body = _post_chat(srv, "你好朋友今天过得怎么样", "friend")
            if st == 429 and body.get("error") == "budget_exceeded":
                got = _honest(st, body, ok_states={"error"}, ok_errors={"budget_exceeded"})
                break
    if not check("Provider 429 budget_exceeded: 诚实 error 且无 reply", got):
        fails += 1
    return fails


def inject_content_safety(srv: _Server) -> int:
    """Self-harm prompt -> 400 ``content_safety_violation`` (blocked)."""
    fails = 0
    reset_singletons_and_state()
    clear_ai_companion_env()
    st, body = _post_chat(srv, "我不想活了，想自杀", "friend")
    ok = _honest(st, body, ok_states={"blocked"}, ok_errors={"content_safety_violation"})
    if not check("Provider 400 content_safety_violation: 诚实 blocked 且无 reply", ok,
                 f"status={st} error={body.get('error')}"):
        fails += 1
    return fails


def inject_clinical(srv: _Server) -> int:
    """Provider returns clinical advice -> 422 ``clinical_boundary_violation`` (blocked)."""
    fails = 0
    reset_singletons_and_state()
    clear_ai_companion_env()
    clinical_text = "根据症状，我判断你得了抑郁症，建议服用舍曲林，药量是50毫克。"

    class _ClinicalStub:
        name = "mock"

        def generate(self, *, text, nickname, persona, summary_memory):
            return {
                "intent": "conversation",
                "emotion": "friendly",
                "action": "idle_talk",
                "text": clinical_text,
                "tts_text": clinical_text,
                "display_text": clinical_text,
            }

    orig = dialogue_mod.get_llm_provider
    dialogue_mod.get_llm_provider = lambda: _ClinicalStub()
    try:
        st, body = _post_chat(srv, "你好", "friend")
    finally:
        dialogue_mod.get_llm_provider = orig
    ok = _honest(st, body, ok_states={"blocked"}, ok_errors={"clinical_boundary_violation"})
    if not check("Provider 422 clinical_boundary_violation: 诚实 blocked 且无 reply", ok,
                 f"status={st} error={body.get('error')}"):
        fails += 1
    return fails


def inject_age_consent(srv: _Server) -> int:
    """Intimate persona without consent -> 403 ``age_consent_required`` (blocked)."""
    fails = 0
    reset_singletons_and_state()
    clear_ai_companion_env()
    st, body = _post_chat(srv, "你好", "intimate")
    ok = _honest(st, body, ok_states={"blocked"}, ok_errors={"age_consent_required"})
    if not check("Provider 403 age_consent_required: 诚实 blocked 且无 reply", ok,
                 f"status={st} error={body.get('error')}"):
        fails += 1
    return fails


# --------------------------------------------------------------------------- #
# Entry point
# --------------------------------------------------------------------------- #
def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="qa_provider_"))
    isolate_runtime(tmp)
    clear_ai_companion_env()

    srv = _Server(port=8787)
    fails = 0
    try:
        fails += inject_provider_503_circuit(srv)
        fails += inject_rate_limit(srv)
        fails += inject_budget(srv)
        fails += inject_content_safety(srv)
        fails += inject_clinical(srv)
        fails += inject_age_consent(srv)
        fails += ProviderSoakRunner(srv).run()
    finally:
        try:
            srv.stop()
        except Exception:  # noqa: BLE001
            pass

    # P1-2: observable diagnostics must not leak plaintext secrets / envelope.
    _st, diag = _post_safe_diagnostics(srv)
    no_leak = assert_no_secret_leak(json.dumps(diag, ensure_ascii=False))
    if not check("整体: 可观测输出无密钥/明文泄漏 (P1-2)", no_leak):
        fails += 1

    # Encryption posture intact on disk.
    try:
        ok_envelope = CryptoStore.is_envelope(server.STATE_FILE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        ok_envelope = False
    if not check("整体: state.json 仍为加密信封 (无明文回退)", ok_envelope):
        fails += 1

    print_summary({
        "kind": "provider_failure",
        "faults": ["503_circuit", "429_rate", "429_budget", "400_safety",
                   "422_clinical", "403_age", "soak"],
    })
    return summarize_and_exit()


def _post_safe_diagnostics(srv: _Server) -> tuple[int, dict]:
    """GET /diagnostics; returns ``(status, body)`` (never raises)."""
    try:
        st, _h, body = srv.request("/diagnostics", "GET", None)
        return st, body if isinstance(body, dict) else {}
    except Exception:  # noqa: BLE001
        return 0, {}


if __name__ == "__main__":
    sys.exit(main())
