# -*- coding: utf-8 -*-
"""API tests for device adapter readiness status."""

from __future__ import annotations

import contextlib
import json
import os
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


DEVICE_ADAPTER_ENV_KEYS = {
    "AI_COMPANION_DEVICE_ADAPTER",
    "AI_COMPANION_DEVICE_HTTP_BASE_URL",
    "AI_COMPANION_DEVICE_HTTP_COMMAND_PATH",
    "AI_COMPANION_DEVICE_HTTP_TOKEN",
    "AI_COMPANION_DEVICE_HTTP_TIMEOUT",
}


@contextlib.contextmanager
def device_adapter_env(values: dict[str, str]):
    old_values = {key: os.environ.get(key) for key in DEVICE_ADAPTER_ENV_KEYS}
    try:
        for key in DEVICE_ADAPTER_ENV_KEYS:
            os.environ.pop(key, None)
        os.environ.update(values)
        yield
    finally:
        for key, old_value in old_values.items():
            if old_value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = old_value


class DeviceAdapterStatusApiTests(unittest.TestCase):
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
            return exc.code, json.loads(exc.read().decode("utf-8"))

    def test_device_adapter_status_reports_default_mock_ready(self) -> None:
        with device_adapter_env({}):
            status, data = self.request_json("/device/adapter/status")

        self.assertEqual(200, status)
        self.assertEqual("device_adapter.status.v1", data["schema_version"])
        self.assertEqual("mock", data["adapter"]["selected"])
        self.assertEqual("ready", data["adapter"]["status"])
        self.assertTrue(data["adapter"]["is_mock"])
        self.assertEqual([], data["adapter"]["missing_config"])
        self.assertFalse(data["blocking"])

    def test_device_adapter_status_reports_http_missing_config_without_secret_leak(self) -> None:
        with device_adapter_env(
            {
                "AI_COMPANION_DEVICE_ADAPTER": "http",
                "AI_COMPANION_DEVICE_HTTP_TOKEN": "secret-token",
            }
        ):
            status, data = self.request_json("/device/adapter/status")

        self.assertEqual(200, status)
        self.assertEqual("http", data["adapter"]["selected"])
        self.assertEqual("not_ready", data["adapter"]["status"])
        self.assertFalse(data["adapter"]["is_mock"])
        self.assertIn("AI_COMPANION_DEVICE_HTTP_BASE_URL", data["adapter"]["missing_config"])
        self.assertNotIn("secret-token", json.dumps(data, ensure_ascii=False))
        self.assertEqual("http", data["blocking"][0]["selected"])

    def test_device_adapter_status_reports_unsupported_adapter(self) -> None:
        with device_adapter_env({"AI_COMPANION_DEVICE_ADAPTER": "lan"}):
            status, data = self.request_json("/device/adapter/status")

        self.assertEqual(200, status)
        self.assertEqual("lan", data["adapter"]["selected"])
        self.assertEqual("unsupported", data["adapter"]["status"])
        self.assertIn("mock", data["adapter"]["supported_adapters"])
        self.assertIn("http", data["adapter"]["supported_adapters"])
        self.assertEqual(
            ["bluetooth", "http", "mock", "serial"],
            sorted(data["adapter"]["supported_adapters"]),
        )

    def test_diagnostics_includes_device_adapter_readiness(self) -> None:
        with device_adapter_env({}):
            status, data = self.request_json("/diagnostics")

        self.assertEqual(200, status)
        self.assertEqual("mock", data["device_adapter"])
        self.assertEqual("ready", data["device_adapter_readiness"]["status"])
        self.assertIn("/device/adapter/status", data["endpoints"])


if __name__ == "__main__":
    unittest.main()
