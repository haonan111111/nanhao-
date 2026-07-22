# -*- coding: utf-8 -*-
"""Provider intermittent-soak runner for Stage 8 (P0-3 / §0 Q7 / P1-3).

``ProviderSoakRunner`` cycles the LLM provider between a failing stub (503) and
a healthy mock, asserting that EVERY failed window is honest (correct 503 +
``error``/``blocked`` avatar + NO disguised ``reply``) and that the service
recovers after each cooldown (never permanently stuck open). Cycle count and the
inter-window pause are env-configurable.

Zero third-party dependencies (Python 3.13 stdlib only). No product source is
modified -- the failure is injected by pointing the provider at a process-
internal 503 stub via env (reusing ``qa_fault_inject``).
"""

from __future__ import annotations

import os
import sys
import time
from urllib.error import URLError

from harness_base import _Server, check
from qa_fault_inject import (
    env_context,
    reset_singletons_and_state,
    start_stub_server,
    stop_stub_server,
)

DEVICE_ID = "prototype-device"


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


class ProviderSoakRunner:
    """Drive N fault/recovery cycles against the provider path.

    Each cycle:
      1. point the LLM provider at a 503 stub, reset circuits, fire several
         messages -- every one must be an honest 503 (error/blocked, no reply);
      2. restore the mock provider, wait the circuit cooldown, fire one message
         -- it must recover to a 200 with a real ``reply``.
    """

    def __init__(self, srv: _Server, *, cycles: int | None = None, window_ms: int | None = None) -> None:
        self.srv = srv
        self.cycles = cycles if cycles is not None else int(
            os.environ.get("AI_COMPANION_PROVIDER_SOAK_CYCLES", "4")
        )
        self.window_ms = window_ms if window_ms is not None else int(
            os.environ.get("AI_COMPANION_PROVIDER_SOAK_WINDOW_MS", "0")
        )

    def run(self) -> int:
        fails = 0
        honest_all = True
        seen: list[tuple[int, int, str | None, str | None]] = []

        # Persist a short circuit cooldown in the OUTER env: ``env_context``
        # restores the *previous* value on exit, which would otherwise revert
        # the cooldown to the 30s default and keep the breaker open past each
        # inter-cycle recovery window (false 503). Keeping it short proves the
        # breaker auto-recovers after cooldown on every cycle.
        os.environ["AI_COMPANION_AI_CIRCUIT_COOLDOWN_MS"] = "500"

        for i in range(self.cycles):
            httpd, thread, port = start_stub_server(503)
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
                    for _ in range(3):
                        st, body = _post_chat(self.srv, "你好", "friend")
                        err = body.get("error")
                        av = (body.get("avatar") or {}).get("state")
                        has_reply = "reply" in body
                        seen.append((i, st, err, av))
                        honest = (
                            st == 503
                            and err in ("provider_request_failed", "circuit_open")
                            and av == "error"
                            and not has_reply
                        )
                        honest_all = honest_all and honest
            finally:
                stop_stub_server(httpd, thread)

            # Recovery window: provider back to mock; circuit cools down.
            if self.window_ms:
                time.sleep(self.window_ms / 1000.0)
            else:
                time.sleep(0.6)
            st, body = _post_chat(self.srv, "你好", "friend")
            recovered = st == 200 and "reply" in body
            honest_all = honest_all and recovered

        if not check(
            "Soak: 间歇 503 熔断→恢复 全程诚实 (无 reply, 非永久卡死)",
            honest_all, f"cycles={self.cycles} seen_tail={seen[-6:]}",
        ):
            fails += 1
        return fails


if __name__ == "__main__":
    # This module is imported by ``qa_provider_failure.py``; it is not run as a
    # standalone harness, so a direct invocation is a no-op.
    sys.exit(0)
