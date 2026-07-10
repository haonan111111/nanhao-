# -*- coding: utf-8 -*-
"""API tests for AI provider readiness and no silent fallback."""

from __future__ import annotations

import json
import os
import sys
import threading
import unittest
from contextlib import contextmanager
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen


BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from server import PrototypeHandler, STATE_FILE  # noqa: E402


PROVIDER_ENV_KEYS = [
    "AI_COMPANION_LLM_PROVIDER",
    "AI_COMPANION_DOUBAO_API_BASE",
    "AI_COMPANION_DOUBAO_API_KEY",
    "AI_COMPANION_DOUBAO_MODEL",
    "AI_COMPANION_ASR_PROVIDER",
    "AI_COMPANION_TTS_PROVIDER",
]


@contextmanager
def patched_env(values: dict[str, str]):
    old_values = {key: os.environ.get(key) for key in PROVIDER_ENV_KEYS}
    try:
        for key in PROVIDER_ENV_KEYS:
            os.environ.pop(key, None)
        os.environ.update(values)
        yield
    finally:
        for key, value in old_values.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


class ProviderStatusApiTests(unittest.TestCase):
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
            try:
                return exc.code, json.loads(raw)
            except json.JSONDecodeError:
                return exc.code, {"error": raw}

    def test_mock_providers_are_ready_but_cannot_claim_real_ai(self) -> None:
        with patched_env({}):
            status, data = self.request_json("/providers/status")

        self.assertEqual(200, status)
        self.assertEqual("providers.status.v1", data["schema_version"])
        self.assertFalse(data["can_claim_real_ai"])
        self.assertTrue(data["mock_disclosure_required"])
        self.assertEqual("ready", data["providers"]["llm"]["status"])
        self.assertTrue(data["providers"]["llm"]["is_mock"])
        self.assertEqual([], data["providers"]["llm"]["missing_config"])

    def test_doubao_missing_config_is_not_ready_and_does_not_expose_secrets(self) -> None:
        with patched_env(
            {
                "AI_COMPANION_LLM_PROVIDER": "doubao",
                "AI_COMPANION_DOUBAO_API_KEY": "secret-value",
            }
        ):
            status, data = self.request_json("/providers/status")

        self.assertEqual(200, status)
        llm = data["providers"]["llm"]
        self.assertEqual("doubao", llm["selected"])
        self.assertEqual("not_ready", llm["status"])
        self.assertFalse(llm["is_mock"])
        self.assertFalse(llm["can_claim_real_ai"])
        self.assertEqual(
            ["AI_COMPANION_DOUBAO_API_BASE", "AI_COMPANION_DOUBAO_MODEL"],
            llm["missing_config"],
        )
        self.assertNotIn("secret-value", json.dumps(data, ensure_ascii=False))

    def test_doubao_complete_config_is_ready_without_returning_secret_values(self) -> None:
        with patched_env(
            {
                "AI_COMPANION_LLM_PROVIDER": "doubao",
                "AI_COMPANION_DOUBAO_API_BASE": "https://example.invalid/v1",
                "AI_COMPANION_DOUBAO_API_KEY": "secret-value",
                "AI_COMPANION_DOUBAO_MODEL": "doubao-test-model",
            }
        ):
            status, data = self.request_json("/providers/status")

        self.assertEqual(200, status)
        llm = data["providers"]["llm"]
        self.assertEqual("ready", llm["status"])
        self.assertTrue(llm["can_claim_real_ai"])
        self.assertEqual([], llm["missing_config"])
        self.assertNotIn("secret-value", json.dumps(data, ensure_ascii=False))

    def test_real_provider_missing_config_does_not_fallback_to_mock_session_success(self) -> None:
        with patched_env({"AI_COMPANION_LLM_PROVIDER": "doubao"}):
            status, data = self.request_json(
                "/session/message",
                method="POST",
                payload={"text": "hello", "persona": "friend"},
            )

        self.assertEqual(503, status)
        self.assertEqual("provider_not_ready", data["error"])
        self.assertEqual("doubao", data["provider"])
        self.assertIn("AI_COMPANION_DOUBAO_API_BASE", data["missing_config"])
        self.assertNotEqual("mock", data.get("debug", {}).get("source"))


if __name__ == "__main__":
    unittest.main()
