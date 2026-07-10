# -*- coding: utf-8 -*-
"""Tests for the mock hardware command runner."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path


BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from tools.mock_device_runner import run_once  # noqa: E402


class FakeDeviceClient:
    def __init__(self, commands: list[dict[str, object]]) -> None:
        self.commands = commands
        self.requested_limit: int | None = None
        self.requested_device_id: str | None = None
        self.events: list[dict[str, str]] = []
        self.ack_requests: list[dict[str, object]] = []

    def get_pending(self, *, device_id: str, limit: int) -> dict[str, object]:
        self.requested_limit = limit
        self.requested_device_id = device_id
        return {
            "schema_version": "device.commands.pending.v1",
            "device_id": device_id,
            "items": self.commands[:limit],
        }

    def post_event(self, *, event_type: str, detail: str) -> dict[str, object]:
        self.events.append({"type": event_type, "detail": detail})
        return {"item": self.events[-1]}

    def ack_commands(self, *, command_ids: list[str], device_id: str) -> dict[str, object]:
        request = {"command_ids": command_ids, "device_id": device_id}
        self.ack_requests.append(request)
        return {"schema_version": "device.commands.ack.v1", "acked": command_ids}


class MockDeviceRunnerTests(unittest.TestCase):
    def test_run_once_executes_supported_commands_and_acks_them(self) -> None:
        client = FakeDeviceClient(
            [
                {
                    "command_id": "msg-1-cmd-1",
                    "type": "avatar_state",
                    "payload": {"state": "speaking", "emotion": "happy", "action": "wave"},
                },
                {
                    "command_id": "msg-1-cmd-2",
                    "type": "audio_tts",
                    "payload": {"text": "hello", "duration_ms": 1200},
                },
            ]
        )

        result = run_once(client, device_id="prototype-device", limit=10)

        self.assertEqual(10, client.requested_limit)
        self.assertEqual("prototype-device", client.requested_device_id)
        self.assertEqual(2, result["polled"])
        self.assertEqual(2, result["executed"])
        self.assertEqual(0, result["failed"])
        self.assertEqual(["msg-1-cmd-1", "msg-1-cmd-2"], result["acked_command_ids"])
        self.assertEqual(
            [{"command_ids": ["msg-1-cmd-1", "msg-1-cmd-2"], "device_id": "prototype-device"}],
            client.ack_requests,
        )
        self.assertEqual(["mock_device.command_executed", "mock_device.command_executed"], [event["type"] for event in client.events])
        self.assertIn("avatar_state", client.events[0]["detail"])
        self.assertIn("audio_tts", client.events[1]["detail"])

    def test_run_once_reports_unsupported_command_without_ack(self) -> None:
        client = FakeDeviceClient(
            [
                {
                    "command_id": "msg-2-cmd-1",
                    "type": "unsupported",
                    "payload": {},
                }
            ]
        )

        result = run_once(client, device_id="prototype-device", limit=20)

        self.assertEqual(1, result["polled"])
        self.assertEqual(0, result["executed"])
        self.assertEqual(1, result["failed"])
        self.assertEqual([], result["acked_command_ids"])
        self.assertEqual([], client.ack_requests)
        self.assertEqual("mock_device.command_failed", client.events[0]["type"])
        self.assertIn("unsupported", client.events[0]["detail"])

    def test_run_once_does_not_ack_when_no_commands_exist(self) -> None:
        client = FakeDeviceClient([])

        result = run_once(client, device_id="prototype-device", limit=20)

        self.assertEqual(0, result["polled"])
        self.assertEqual(0, result["executed"])
        self.assertEqual(0, result["failed"])
        self.assertEqual([], result["acked_command_ids"])
        self.assertEqual([], client.ack_requests)
        self.assertEqual([], client.events)


if __name__ == "__main__":
    unittest.main()
