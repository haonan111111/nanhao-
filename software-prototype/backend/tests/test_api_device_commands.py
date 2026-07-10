# -*- coding: utf-8 -*-
"""API tests for device command polling and acknowledgement."""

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

from server import PrototypeHandler  # noqa: E402


class DeviceCommandApiTests(unittest.TestCase):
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

    def setUp(self) -> None:
        self.request_json("/device/commands", method="DELETE")

    def tearDown(self) -> None:
        self.request_json("/device/commands", method="DELETE")

    def test_voice_message_queues_pending_commands_with_unique_ids(self) -> None:
        status, data = self.request_json(
            "/session/voice-message",
            method="POST",
            payload={
                "text": "hello device",
                "language": "en-US",
                "audio_format": "mock",
                "nickname": "tester",
                "persona": "friend",
                "fullMemory": False,
            },
        )
        self.assertEqual(200, status)

        status, pending = self.request_json("/device/commands/pending")
        self.assertEqual(200, status)
        self.assertEqual("device.commands.pending.v1", pending["schema_version"])
        items = pending["items"]
        self.assertGreaterEqual(len(items), 2)

        command_ids = [item["command_id"] for item in items]
        self.assertEqual(len(command_ids), len(set(command_ids)))
        self.assertTrue(all(str(command_id).startswith(data["session"]["request_id"]) for command_id in command_ids))

    def test_ack_removes_only_selected_pending_command(self) -> None:
        first_status, first = self.request_json(
            "/device/commands",
            method="POST",
            payload={
                "type": "avatar_state",
                "payload": {"state": "speaking", "emotion": "friendly", "action": "idle_talk"},
            },
        )
        second_status, second = self.request_json(
            "/device/commands",
            method="POST",
            payload={
                "type": "audio_tts",
                "payload": {
                    "text": "hello",
                    "voice": "default",
                    "mode": "mock",
                    "provider": "mock_tts",
                    "duration_ms": 1200,
                },
            },
        )
        self.assertEqual(200, first_status)
        self.assertEqual(200, second_status)

        first_id = first["item"]["command_id"]
        second_id = second["item"]["command_id"]
        status, acked = self.request_json(
            "/device/commands/ack",
            method="POST",
            payload={"command_ids": [first_id], "device_id": "prototype-device"},
        )
        self.assertEqual(200, status)
        self.assertEqual("device.commands.ack.v1", acked["schema_version"])
        self.assertEqual([first_id], [item["command_id"] for item in acked["acked"]])

        status, pending = self.request_json("/device/commands/pending")
        self.assertEqual(200, status)
        remaining_ids = [item["command_id"] for item in pending["items"]]
        self.assertNotIn(first_id, remaining_ids)
        self.assertIn(second_id, remaining_ids)

    def test_ack_requires_command_ids(self) -> None:
        status, data = self.request_json("/device/commands/ack", method="POST", payload={})

        self.assertEqual(400, status)
        self.assertEqual("command_ids is required", data["error"])

    def test_manual_command_rejects_unsupported_type(self) -> None:
        status, data = self.request_json(
            "/device/commands",
            method="POST",
            payload={"type": "shell_exec", "payload": {"command": "format disk"}},
        )

        self.assertEqual(400, status)
        self.assertEqual("device_command_invalid", data["error"])
        self.assertIn("unsupported command type", data["message"])

    def test_manual_avatar_state_requires_safe_payload_schema(self) -> None:
        status, data = self.request_json(
            "/device/commands",
            method="POST",
            payload={"type": "avatar_state", "payload": {"state": "speaking"}},
        )

        self.assertEqual(400, status)
        self.assertEqual("device_command_invalid", data["error"])
        self.assertIn("missing required payload fields", data["message"])
        self.assertIn("emotion", data["message"])
        self.assertIn("action", data["message"])

    def test_manual_audio_tts_rejects_oversized_text(self) -> None:
        status, data = self.request_json(
            "/device/commands",
            method="POST",
            payload={
                "type": "audio_tts",
                "payload": {
                    "text": "x" * 501,
                    "voice": "default",
                    "mode": "mock",
                    "provider": "mock_tts",
                },
            },
        )

        self.assertEqual(400, status)
        self.assertEqual("device_command_invalid", data["error"])
        self.assertIn("text exceeds 500 characters", data["message"])

    def test_session_generated_commands_match_device_command_allowlist(self) -> None:
        status, data = self.request_json(
            "/session/voice-message",
            method="POST",
            payload={
                "text": "hello device",
                "language": "en-US",
                "audio_format": "mock",
                "nickname": "tester",
                "persona": "friend",
                "fullMemory": False,
            },
        )

        self.assertEqual(200, status)
        commands = data["session"]["device_commands"]
        self.assertEqual(["avatar_state", "audio_tts"], [command["type"] for command in commands])
        avatar_payload = commands[0]["payload"]
        audio_payload = commands[1]["payload"]
        self.assertEqual({"state", "emotion", "action"}, set(avatar_payload))
        self.assertIn("text", audio_payload)
        self.assertLessEqual(len(audio_payload["text"]), 500)

    def test_device_capabilities_event_registers_supported_commands(self) -> None:
        status, data = self.request_json(
            "/device/events",
            method="POST",
            payload={
                "type": "device.capabilities",
                "device_id": "limited-device",
                "capabilities": ["avatar_state"],
                "detail": "limited hologram sample",
            },
        )

        self.assertEqual(200, status)
        self.assertEqual("limited-device", data["device_capabilities"]["device_id"])
        self.assertEqual(["avatar_state"], data["device_capabilities"]["capabilities"])

    def test_device_capabilities_event_rejects_unknown_command_types(self) -> None:
        status, data = self.request_json(
            "/device/events",
            method="POST",
            payload={
                "type": "device.capabilities",
                "device_id": "unsafe-device",
                "capabilities": ["avatar_state", "shell_exec"],
            },
        )

        self.assertEqual(400, status)
        self.assertEqual("device_capabilities_invalid", data["error"])
        self.assertIn("unsupported capabilities", data["message"])
        self.assertIn("shell_exec", data["message"])

    def test_session_only_queues_commands_supported_by_registered_device(self) -> None:
        status, _ = self.request_json(
            "/device/events",
            method="POST",
            payload={
                "type": "device.capabilities",
                "device_id": "avatar-only-device",
                "capabilities": ["avatar_state"],
            },
        )
        self.assertEqual(200, status)

        status, data = self.request_json(
            "/session/voice-message",
            method="POST",
            payload={
                "text": "hello device",
                "language": "en-US",
                "audio_format": "mock",
                "nickname": "tester",
                "persona": "friend",
                "fullMemory": False,
                "device": {"id": "avatar-only-device"},
            },
        )

        self.assertEqual(200, status)
        session = data["session"]
        self.assertEqual(["avatar_state"], [command["type"] for command in session["device_commands"]])
        self.assertEqual("avatar-only-device", session["device"]["id"])
        self.assertEqual(["avatar_state"], session["device"]["capabilities"])
        self.assertEqual(["audio_tts"], [item["type"] for item in session["skipped_device_commands"]])
        self.assertEqual("unsupported_by_device", session["skipped_device_commands"][0]["reason"])

        status, pending = self.request_json("/device/commands/pending?device_id=avatar-only-device")
        self.assertEqual(200, status)
        self.assertEqual(["avatar_state"], [command["type"] for command in pending["items"]])
        self.assertTrue(all(command["device_id"] == "avatar-only-device" for command in pending["items"]))


if __name__ == "__main__":
    unittest.main()
