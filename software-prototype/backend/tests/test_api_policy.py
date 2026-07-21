# -*- coding: utf-8 -*-
"""API tests for product safety and privacy policy."""

from __future__ import annotations

import json
import sys
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen


BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from server import PrototypeHandler, STATE_FILE  # noqa: E402


class PolicyApiTests(unittest.TestCase):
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

    def request_json(self, path: str) -> tuple[int, dict[str, object]]:
        request = Request(f"{self.base_url}{path}", method="GET")
        try:
            with urlopen(request, timeout=5) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            raw = exc.read().decode("utf-8")
            try:
                return exc.code, json.loads(raw)
            except json.JSONDecodeError:
                return exc.code, {"error": raw}

    def test_policy_exposes_privacy_safety_and_provider_boundaries(self) -> None:
        status, data = self.request_json("/policy")

        self.assertEqual(200, status)
        self.assertEqual("policy.v1", data["schema_version"])

        privacy = data["privacy"]
        self.assertFalse(privacy["full_history_default_enabled"])
        self.assertTrue(privacy["full_history_requires_explicit_opt_in"])
        self.assertTrue(privacy["full_history_can_be_deleted"])
        self.assertEqual("not_stored_by_prototype", privacy["raw_audio_storage"])

        capabilities = data["capabilities"]
        self.assertEqual("prototype_allowed", capabilities["reminders"]["status"])
        self.assertEqual("planned_requires_real_provider", capabilities["weather"]["status"])
        self.assertEqual("planned_requires_user_file_permission", capabilities["office_assistant"]["status"])
        self.assertEqual("restricted_requires_age_consent_and_review", capabilities["romantic_companion"]["status"])
        self.assertEqual("blocked", capabilities["psychological_diagnosis"]["status"])
        self.assertEqual("blocked", capabilities["medical_treatment"]["status"])

        # Stage 3 additive capability: device communication must be disclosed
        # (adapter selected + transport) without breaking the existing gates.
        device_comm = capabilities["device_communication"]
        self.assertIn("adapter_selected", device_comm)
        self.assertIn("transport", device_comm)
        self.assertEqual("supported", device_comm["wifi_http"])
        self.assertEqual("planned_stub", device_comm["bluetooth"])
        self.assertEqual("planned_stub", device_comm["serial"])

        self.assertEqual({"asr": "mock", "llm": "mock", "tts": "mock"}, data["providers"])
        self.assertTrue(data["provider_disclosure"]["mock_disclosure_required"])
        self.assertIn("/policy", data["endpoints"])

        # Stage 4: /policy discloses the AI-service controls (content safety,
        # rate limit, retry, circuit breaker, budget) without claiming real AI.
        self.assertIn("ai_service", data)
        ai = data["ai_service"]
        self.assertTrue(ai["content_safety"]["is_mock"])
        self.assertFalse(ai["content_safety"]["can_claim_real_ai"])
        self.assertEqual("token_bucket", ai["rate_limit"]["algorithm"])
        self.assertEqual(
            {"max_attempts", "base_ms", "max_ms", "factor", "jitter_ratio"},
            set(ai["retry"].keys()),
        )
        self.assertEqual(
            {"failure_threshold", "cooldown_ms"},
            set(ai["circuit_breaker"].keys()),
        )
        self.assertEqual(
            {"session_tokens", "daily_tokens"},
            set(ai["budget"].keys()),
        )


if __name__ == "__main__":
    unittest.main()
