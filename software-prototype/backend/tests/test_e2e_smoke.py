# -*- coding: utf-8 -*-
"""Tests for the end-to-end software loop smoke tool."""

from __future__ import annotations

import sys
import subprocess
import unittest
from pathlib import Path


BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from tools.e2e_smoke import SmokeCheckError, run_smoke  # noqa: E402
from services.device_adapters.base import DeviceExecutionResult  # noqa: E402


class SmokeAdapter:
    name = "smoke_adapter"

    def __init__(self) -> None:
        self.executed_command_ids: list[str] = []

    def capabilities(self) -> list[str]:
        return ["avatar_state", "audio_tts", "reminder_sync"]

    def execute(self, command: dict[str, object]) -> DeviceExecutionResult:
        command_id = str(command.get("command_id", "")).strip()
        self.executed_command_ids.append(command_id)
        return DeviceExecutionResult(
            command_id=command_id,
            success=True,
            should_ack=True,
            event_type="smoke_adapter.command_executed",
            detail=f"{command_id} executed",
        )


class FakeSmokeClient:
    def __init__(self, *, command_count: int = 2) -> None:
        self.commands = [
            {
                "command_id": f"msg-1-cmd-{index}",
                "type": "avatar_state" if index == 1 else "audio_tts",
                "payload": {"state": "speaking"} if index == 1 else {"text": "hello", "duration_ms": 1200},
            }
            for index in range(1, command_count + 1)
        ]
        self.events: list[dict[str, str]] = []
        self.deleted = False
        self.voice_payloads: list[dict[str, object]] = []
        self.ack_requests: list[dict[str, object]] = []
        self.pending_requests: list[dict[str, object]] = []

    def delete_commands(self) -> dict[str, object]:
        self.deleted = True
        self.commands = []
        return {"items": []}

    def post_voice_message(self, payload: dict[str, object]) -> dict[str, object]:
        self.voice_payloads.append(payload)
        self.commands = [
            {
                "command_id": "msg-voice-cmd-1",
                "type": "avatar_state",
                "payload": {"state": "speaking", "emotion": "friendly", "action": "idle_talk"},
            },
            {
                "command_id": "msg-voice-cmd-2",
                "type": "audio_tts",
                "payload": {"text": "hello", "duration_ms": 1200},
            },
        ]
        return {
            "schema_version": "session.voice_message.v1",
            "session": {
                "schema_version": "session.message.v1",
                "request_id": "msg-voice",
            },
        }

    def get_pending(self, *, device_id: str, limit: int) -> dict[str, object]:
        self.pending_requests.append({"device_id": device_id, "limit": limit})
        return {
            "schema_version": "device.commands.pending.v1",
            "device_id": device_id,
            "items": self.commands[:limit],
            "count": min(len(self.commands), limit),
            "total_pending": len(self.commands),
        }

    def post_event(self, *, event_type: str, detail: str) -> dict[str, object]:
        self.events.append({"type": event_type, "detail": detail})
        return {"item": self.events[-1]}

    def ack_commands(self, *, command_ids: list[str], device_id: str) -> dict[str, object]:
        self.ack_requests.append({"command_ids": command_ids, "device_id": device_id})
        command_id_set = set(command_ids)
        acked = [command for command in self.commands if command["command_id"] in command_id_set]
        self.commands = [command for command in self.commands if command["command_id"] not in command_id_set]
        return {"schema_version": "device.commands.ack.v1", "acked": acked}

    def get_events(self) -> dict[str, object]:
        return {"items": self.events}


class E2ESmokeTests(unittest.TestCase):
    def test_cli_help_works_when_script_is_executed_by_path(self) -> None:
        script = BACKEND_DIR / "tools" / "e2e_smoke.py"

        completed = subprocess.run(
            [sys.executable, str(script), "--help"],
            capture_output=True,
            encoding="utf-8",
            check=False,
        )

        self.assertEqual(0, completed.returncode)
        self.assertIn("Run the prototype end-to-end smoke check.", completed.stdout)

    def test_run_smoke_exercises_voice_to_device_ack_loop(self) -> None:
        client = FakeSmokeClient()
        adapter = SmokeAdapter()

        result = run_smoke(client, text="hello device", device_id="prototype-device", limit=20, adapter=adapter)

        self.assertTrue(client.deleted)
        self.assertEqual("hello device", client.voice_payloads[0]["text"])
        self.assertEqual("session.voice_message.v1", result["voice_schema"])
        self.assertEqual(2, result["pending_before"])
        self.assertEqual(["msg-voice-cmd-1", "msg-voice-cmd-2"], adapter.executed_command_ids)
        self.assertEqual("smoke_adapter", result["runner"]["adapter"])
        self.assertEqual(2, result["runner"]["executed"])
        self.assertEqual(0, result["runner"]["failed"])
        self.assertEqual(0, result["pending_after"])
        self.assertEqual(2, result["event_count"])
        self.assertEqual(
            [{"command_ids": ["msg-voice-cmd-1", "msg-voice-cmd-2"], "device_id": "prototype-device"}],
            client.ack_requests,
        )
        self.assertEqual(
            [
                {"device_id": "prototype-device", "limit": 20},
                {"device_id": "prototype-device", "limit": 20},
                {"device_id": "prototype-device", "limit": 20},
            ],
            client.pending_requests,
        )

    def test_run_smoke_fails_when_voice_message_does_not_queue_commands(self) -> None:
        class NoCommandClient(FakeSmokeClient):
            def post_voice_message(self, payload: dict[str, object]) -> dict[str, object]:
                self.voice_payloads.append(payload)
                self.commands = []
                return {"schema_version": "session.voice_message.v1", "session": {"request_id": "msg-empty"}}

        with self.assertRaises(SmokeCheckError) as error:
            run_smoke(NoCommandClient(), text="hello device", device_id="prototype-device", limit=20)

        self.assertIn("no pending device commands", str(error.exception))


if __name__ == "__main__":
    unittest.main()
