# -*- coding: utf-8 -*-
"""API tests for backend diagnostics."""

from __future__ import annotations

import json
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

from server import PrototypeHandler, STATE_FILE, load_state  # noqa: E402
from services.device_pairing import DeviceTrustLedger  # noqa: E402


class VanishingStateFile:
    def exists(self) -> bool:
        return True

    def read_text(self, *, encoding: str) -> str:
        raise FileNotFoundError("state file disappeared during read")


class DiagnosticsApiTests(unittest.TestCase):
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
        DeviceTrustLedger.clear_default()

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
            return exc.code, json.loads(exc.read().decode("utf-8"))

    def _pair(self, device_id: str) -> None:
        status, data = self.request_json(
            "/device/pair",
            method="POST",
            payload={"device_id": device_id},
        )
        self.assertEqual(200, status)
        token = data["pairing_token"]
        status, data = self.request_json(
            "/device/pair/confirm",
            method="POST",
            payload={"device_id": device_id, "token": token},
        )
        self.assertEqual(200, status)

    def test_diagnostics_reports_providers_counts_and_endpoints(self) -> None:
        # Device commands now require a paired device (403 gate).
        self._pair("prototype-device")
        command_status, _ = self.request_json(
            "/device/commands",
            method="POST",
            payload={
                "type": "avatar_state",
                "payload": {"state": "speaking", "emotion": "friendly", "action": "idle_talk"},
            },
        )
        event_status, _ = self.request_json(
            "/device/events",
            method="POST",
            payload={"type": "device.connected", "detail": "ready"},
        )
        # A loop.state_changed event derives a curated device-communication
        # event (transport_downgrade) so /diagnostics can disclose the latest.
        loop_status, _ = self.request_json(
            "/device/events",
            method="POST",
            payload={
                "type": "loop.state_changed",
                "device_id": "prototype-device",
                "detail": json.dumps({"state": "RECONNECTING", "detail": "link lost"}),
            },
        )
        self.assertEqual(200, command_status)
        self.assertEqual(200, event_status)
        self.assertEqual(200, loop_status)

        status, data = self.request_json("/diagnostics")

        self.assertEqual(200, status)
        self.assertEqual("diagnostics.v1", data["schema_version"])
        self.assertEqual("software-prototype", data["service"])
        self.assertTrue(str(data["server_version"]).startswith("CompanionPrototype/"))
        self.assertGreaterEqual(data["uptime_seconds"], 0)

        self.assertEqual({"asr": "mock", "llm": "mock", "tts": "mock"}, data["providers"])
        self.assertEqual(1, data["counts"]["pending_device_commands"])
        self.assertEqual(1, data["counts"]["device_events"])
        self.assertFalse(data["state"]["full_history_enabled"])
        self.assertIn("/session/voice-message", data["endpoints"])
        self.assertIn("/device/commands/pending", data["endpoints"])
        self.assertIn("/device/commands/nack", data["endpoints"])
        self.assertIn("/device/pair", data["endpoints"])
        self.assertIn("/device/firmware/status", data["endpoints"])
        self.assertIn("/diagnostics", data["endpoints"])

        # Stage 4: /diagnostics exposes an ai_service block without breaking the
        # existing gate/provider structure.
        self.assertIn("ai_service", data)
        ai = data["ai_service"]
        self.assertIn("content_safety", ai)
        self.assertTrue(ai["content_safety"]["is_mock"])
        self.assertEqual("planned_mock", ai["content_safety"]["status"])
        self.assertEqual("token_bucket", ai["rate_limit"]["algorithm"])
        self.assertIn("llm_remaining", ai["rate_limit"])
        self.assertEqual("closed", ai["circuit_breaker"]["llm"])
        self.assertIn("session_tokens", ai["budget"])
        self.assertIn("daily_tokens", ai["budget"])
        self.assertIn("request_count", ai["metrics"])
        for counter in ("rate_limited", "budget_exceeded", "circuit_open", "content_safety", "total"):
            self.assertIn(counter, ai["event_counts"])

    def test_load_state_handles_file_removed_between_exists_and_read(self) -> None:
        with patch("server.STATE_FILE", VanishingStateFile()):
            state = load_state()

        self.assertIn("summaryMemory", state)
        self.assertIn("deviceCommands", state)


if __name__ == "__main__":
    unittest.main()
