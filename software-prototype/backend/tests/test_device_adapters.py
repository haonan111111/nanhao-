# -*- coding: utf-8 -*-
"""Tests for the hardware adapter boundary."""

from __future__ import annotations

import os
import sys
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch


BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from services.device_adapters.factory import DeviceAdapterConfigError, get_device_adapter  # noqa: E402
from services.device_adapters.http import HttpDeviceAdapter  # noqa: E402
from services.device_adapters.mock import MockDeviceAdapter  # noqa: E402


class RecordingVendorHandler(BaseHTTPRequestHandler):
    responses: list[dict[str, object]] = [{"ok": True, "detail": "executed"}]
    requests: list[dict[str, object]] = []

    def log_message(self, format: str, *args: object) -> None:
        return

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0") or "0")
        raw = self.rfile.read(length)
        body = json.loads(raw.decode("utf-8")) if raw else {}
        self.__class__.requests.append(
            {
                "path": self.path,
                "headers": dict(self.headers),
                "body": body,
            }
        )
        response = self.__class__.responses.pop(0) if self.__class__.responses else {"ok": True}
        status = int(response.pop("status", 200))
        payload = json.dumps(response, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


class VendorServer:
    def __init__(self, responses: list[dict[str, object]]) -> None:
        RecordingVendorHandler.responses = [dict(response) for response in responses]
        RecordingVendorHandler.requests = []
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), RecordingVendorHandler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self) -> "VendorServer":
        self.thread.start()
        return self

    def __exit__(self, *_args: object) -> None:
        self.server.shutdown()
        self.thread.join(timeout=2)
        self.server.server_close()

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_port}"

    @property
    def requests(self) -> list[dict[str, object]]:
        return RecordingVendorHandler.requests


class DeviceAdapterTests(unittest.TestCase):
    def test_mock_adapter_reports_command_capabilities(self) -> None:
        adapter = MockDeviceAdapter()

        self.assertEqual("mock_device", adapter.name)
        self.assertEqual(["audio_tts", "avatar_state", "reminder_sync"], adapter.capabilities())

    def test_mock_adapter_executes_supported_command(self) -> None:
        adapter = MockDeviceAdapter()

        result = adapter.execute(
            {
                "command_id": "cmd-1",
                "type": "avatar_state",
                "payload": {"state": "speaking", "emotion": "happy", "action": "wave"},
            }
        )

        self.assertTrue(result.success)
        self.assertTrue(result.should_ack)
        self.assertEqual("cmd-1", result.command_id)
        self.assertEqual("mock_device.command_executed", result.event_type)
        self.assertIn("avatar_state", result.detail)

    def test_mock_adapter_does_not_ack_unsupported_command(self) -> None:
        adapter = MockDeviceAdapter()

        result = adapter.execute({"command_id": "cmd-2", "type": "unknown", "payload": {}})

        self.assertFalse(result.success)
        self.assertFalse(result.should_ack)
        self.assertEqual("cmd-2", result.command_id)
        self.assertEqual("mock_device.command_failed", result.event_type)
        self.assertIn("unsupported command type", result.detail)

    def test_factory_defaults_to_mock_adapter(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            adapter = get_device_adapter()

        self.assertIsInstance(adapter, MockDeviceAdapter)

    def test_factory_returns_http_adapter_when_configured(self) -> None:
        with VendorServer([{"ok": True}]) as server:
            with patch.dict(
                os.environ,
                {
                    "AI_COMPANION_DEVICE_ADAPTER": "http",
                    "AI_COMPANION_DEVICE_HTTP_BASE_URL": server.base_url,
                },
                clear=True,
            ):
                adapter = get_device_adapter()

        self.assertIsInstance(adapter, HttpDeviceAdapter)

    def test_factory_rejects_http_adapter_without_base_url(self) -> None:
        with patch.dict(os.environ, {"AI_COMPANION_DEVICE_ADAPTER": "http"}, clear=True):
            with self.assertRaises(DeviceAdapterConfigError) as error:
                get_device_adapter()

        self.assertIn("AI_COMPANION_DEVICE_HTTP_BASE_URL is required", str(error.exception))
        self.assertEqual(
            ["bluetooth", "http", "mock", "serial"],
            sorted(error.exception.supported_adapters),
        )

    def test_factory_rejects_unsupported_adapter_name(self) -> None:
        with patch.dict(os.environ, {"AI_COMPANION_DEVICE_ADAPTER": "lan"}, clear=True):
            with self.assertRaises(DeviceAdapterConfigError) as error:
                get_device_adapter()

        self.assertIn("unsupported device adapter: lan", str(error.exception))
        self.assertEqual(
            ["bluetooth", "http", "mock", "serial"],
            sorted(error.exception.supported_adapters),
        )

    def test_http_adapter_posts_command_and_acks_on_vendor_ok(self) -> None:
        with VendorServer([{"ok": True, "detail": "played"}]) as server:
            adapter = HttpDeviceAdapter(base_url=server.base_url, token="secret-token", timeout_seconds=2)
            result = adapter.execute(
                {
                    "command_id": "cmd-http-1",
                    "device_id": "prototype-device",
                    "type": "avatar_state",
                    "payload": {"state": "speaking", "emotion": "happy", "action": "wave"},
                }
            )

            self.assertTrue(result.success)
            self.assertTrue(result.should_ack)
            self.assertEqual("cmd-http-1", result.command_id)
            self.assertEqual("http_device.command_executed", result.event_type)
            self.assertEqual("played", result.detail)
            self.assertEqual("/commands/execute", server.requests[0]["path"])
            self.assertEqual("Bearer secret-token", server.requests[0]["headers"]["Authorization"])
            self.assertEqual("cmd-http-1", server.requests[0]["body"]["command_id"])
            self.assertEqual("avatar_state", server.requests[0]["body"]["type"])

    def test_http_adapter_does_not_ack_when_vendor_reports_failure(self) -> None:
        with VendorServer([{"ok": False, "detail": "device busy"}]) as server:
            adapter = HttpDeviceAdapter(base_url=server.base_url, timeout_seconds=2)
            result = adapter.execute(
                {
                    "command_id": "cmd-http-2",
                    "type": "audio_tts",
                    "payload": {"text": "hello"},
                }
            )

        self.assertFalse(result.success)
        self.assertFalse(result.should_ack)
        self.assertEqual("cmd-http-2", result.command_id)
        self.assertEqual("http_device.command_failed", result.event_type)
        self.assertIn("device busy", result.detail)

    def test_http_adapter_does_not_leak_token_on_transport_error(self) -> None:
        adapter = HttpDeviceAdapter(base_url="http://127.0.0.1:1", token="secret-token", timeout_seconds=1)

        result = adapter.execute({"command_id": "cmd-http-3", "type": "avatar_state", "payload": {}})

        self.assertFalse(result.success)
        self.assertFalse(result.should_ack)
        self.assertEqual("http_device.command_failed", result.event_type)
        self.assertNotIn("secret-token", result.detail)


if __name__ == "__main__":
    unittest.main()
