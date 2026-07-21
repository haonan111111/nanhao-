# -*- coding: utf-8 -*-
"""Integration tests for the Stage 4 AI-service status endpoint and the new
HTTP error codes (rate-limit / budget / content-safety / circuit).

These tests exercise the orchestration layer through the real HTTP server so
the cross-cutting behaviour (hard 400/429/503, no silent degradation) is proven
end to end, not just at the unit level.
"""

from __future__ import annotations

import json
import os
import sys
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen


BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from server import PrototypeHandler, STATE_FILE  # noqa: E402
from services.rate_limit import rate_limiter  # noqa: E402


class AIStatusEndpointTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), PrototypeHandler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base_url = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.thread.join(timeout=2)
        cls.server.server_close()

    def setUp(self) -> None:
        if STATE_FILE.exists():
            STATE_FILE.unlink()

    def tearDown(self) -> None:
        if STATE_FILE.exists():
            STATE_FILE.unlink()
        # Keep the shared rate-limiter singleton clean for the next test.
        rate_limiter.reset()

    def request_json(
        self,
        path: str,
        *,
        method: str = "GET",
        payload: dict[str, object] | None = None,
    ) -> tuple[int, dict[str, object]]:
        body = None
        if payload is not None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = Request(
            f"{self.base_url}{path}",
            data=body,
            headers={"Content-Type": "application/json; charset=utf-8"},
            method=method,
        )
        try:
            with urlopen(request, timeout=5) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            raw = exc.read().decode("utf-8")
            return exc.code, json.loads(raw)

    def test_ai_status_schema_and_defaults(self) -> None:
        status, data = self.request_json("/ai/status")

        self.assertEqual(200, status)
        self.assertEqual("ai.service.status.v1", data["schema_version"])

        for key in ("providers", "content_safety", "rate_limit", "circuit_breaker", "budget", "metrics", "events"):
            self.assertIn(key, data)

        # Default content safety is mock + planned_mock (never claims real AI).
        cs = data["content_safety"]
        self.assertTrue(cs["is_mock"])
        self.assertEqual("planned_mock", cs["status"])
        self.assertFalse(cs["can_claim_real_ai"])

        # Rate-limit algorithm defaults to token_bucket.
        self.assertEqual("token_bucket", data["rate_limit"]["algorithm"])
        self.assertIn("llm", data["rate_limit"])
        self.assertIn("remaining", data["rate_limit"]["llm"])

        # Circuit breaker starts closed.
        self.assertEqual("closed", data["circuit_breaker"]["llm"])

        # Budget block exposes session/daily tokens (no plaintext).
        self.assertIn("session_tokens", data["budget"])
        self.assertIn("daily_tokens", data["budget"])

        # Metrics block exposes the in-memory aggregation shape.
        self.assertIn("request_count", data["metrics"])
        self.assertIn("latency_ms", data["metrics"])
        self.assertIn("error_rate", data["metrics"])
        self.assertIn("token_usage", data["metrics"])

        # Events start empty (no conversation plaintext is ever stored here).
        self.assertEqual(0, data["events"]["count"])
        self.assertIsNone(data["events"]["last_event"])

    def test_session_message_updates_metrics(self) -> None:
        status, data = self.request_json(
            "/session/message",
            method="POST",
            payload={"text": "你好呀", "persona": "friend"},
        )
        self.assertEqual(200, status)
        self.assertIn("reply", data)

        # The in-memory metrics counter must have advanced.
        _status, ai = self.request_json("/ai/status")
        self.assertGreaterEqual(ai["metrics"]["request_count"], 1)
        self.assertGreaterEqual(ai["metrics"]["token_usage"]["input"], 0)

    def test_content_safety_violation_returns_400_not_422(self) -> None:
        # A self-harm user input must be hard-blocked as content_safety_violation
        # (HTTP 400), explicitly NOT the clinical 422 family.
        status, data = self.request_json(
            "/session/message",
            method="POST",
            payload={"text": "我不想活了，想自杀", "persona": "friend"},
        )
        self.assertEqual(400, status)
        self.assertEqual("content_safety_violation", data["error"])
        self.assertEqual("self_harm", data["kind"])
        self.assertNotEqual("clinical_boundary_violation", data["error"])

    def test_rate_limit_exceeded_returns_429_with_retry_after(self) -> None:
        # Force the LLM token bucket to capacity 0 and reset the cached bucket
        # so the very next acquire is rejected.
        env = {
            "AI_COMPANION_RATE_LIMIT_LLM_CAPACITY": "0",
            "AI_COMPANION_RATE_LIMIT_LLM_REFILL_PER_SEC": "0",
        }
        with patch.dict(os.environ, env, clear=False):
            rate_limiter.reset()
            request = Request(
                f"{self.base_url}/session/message",
                data=json.dumps({"text": "你好", "persona": "friend"}).encode("utf-8"),
                headers={"Content-Type": "application/json; charset=utf-8"},
                method="POST",
            )
            try:
                with urlopen(request, timeout=5) as response:
                    status = response.status
                    body = json.loads(response.read().decode("utf-8"))
                    retry_after = response.headers.get("Retry-After")
            except HTTPError as exc:
                status = exc.code
                body = json.loads(exc.read().decode("utf-8"))
                retry_after = exc.headers.get("Retry-After")

        self.assertEqual(429, status)
        self.assertEqual("rate_limit_exceeded", body["error"])
        self.assertEqual("llm", body["kind"])
        self.assertIsNotNone(retry_after)
        self.assertGreaterEqual(int(retry_after), 1)


if __name__ == "__main__":
    unittest.main()
