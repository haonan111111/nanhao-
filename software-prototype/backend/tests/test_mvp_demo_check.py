# -*- coding: utf-8 -*-
"""Tests for the MVP demo acceptance script."""

from __future__ import annotations

from datetime import datetime
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


BACKEND_DIR = Path(__file__).resolve().parents[1]
ROOT = BACKEND_DIR.parent
SCRIPT = BACKEND_DIR / "tools" / "mvp_demo_check.py"
WRAPPER = ROOT / "scripts" / "Run-MvpDemo.ps1"
sys.path.insert(0, str(BACKEND_DIR))

from services.device_adapters.base import DeviceExecutionResult  # noqa: E402


class DemoAdapter:
    name = "demo_adapter"

    def execute(self, command: dict[str, object]) -> DeviceExecutionResult:
        command_id = str(command.get("command_id", "")).strip()
        return DeviceExecutionResult(
            command_id=command_id,
            success=True,
            should_ack=True,
            event_type="demo_adapter.command_executed",
            detail=f"{command_id} executed",
        )


class FakeMvpDemoClient:
    def __init__(self, *, provider_blocking: bool = False, adapter_blocking: bool = False) -> None:
        self.provider_blocking = provider_blocking
        self.adapter_blocking = adapter_blocking
        self.commands: list[dict[str, object]] = []
        self.events: list[dict[str, object]] = []
        self.reminders: list[dict[str, object]] = []
        self.full_history_enabled = False
        self.full_history: list[dict[str, object]] = []
        self.deleted_commands = 0

    def get_health(self) -> dict[str, object]:
        return {"ok": True, "service": "software-prototype"}

    def get_diagnostics(self) -> dict[str, object]:
        return {
            "schema_version": "diagnostics.v1",
            "service": "software-prototype",
            "server_version": "CompanionPrototype/test",
            "provider_readiness": {
                "llm": {"status": "ready"},
                "asr": {"status": "ready"},
                "tts": {"status": "ready"},
            },
            "device_adapter": "mock",
            "device_adapter_readiness": {
                "selected": "mock",
                "status": "ready",
                "missing_config": [],
            },
            "counts": {
                "pending_device_commands": len(self.commands),
                "device_events": len(self.events),
            },
            "endpoints": ["/device/adapter/status", "/session/voice-message"],
        }

    def get_policy(self) -> dict[str, object]:
        return {
            "schema_version": "policy.v1",
            "privacy": {"full_history_requires_explicit_opt_in": True},
            "provider_disclosure": {"mock_disclosure_required": True},
            "capabilities": {
                "psychological_diagnosis": {"status": "blocked"},
                "medical_treatment": {"status": "blocked"},
            },
        }

    def get_provider_status(self) -> dict[str, object]:
        return {
            "schema_version": "providers.status.v1",
            "blocking": [{"kind": "llm", "status": "not_ready"}] if self.provider_blocking else [],
            "providers": {
                "llm": {"selected": "mock", "status": "ready", "is_mock": True},
                "asr": {"selected": "mock", "status": "ready", "is_mock": True},
                "tts": {"selected": "mock", "status": "ready", "is_mock": True},
            },
        }

    def get_device_adapter_status(self) -> dict[str, object]:
        return {
            "schema_version": "device_adapter.status.v1",
            "blocking": [{"selected": "http", "status": "not_ready"}] if self.adapter_blocking else [],
            "adapter": {
                "selected": "mock",
                "status": "ready",
                "missing_config": [],
                "supported_adapters": ["http", "mock"],
            },
        }

    def delete_commands(self) -> dict[str, object]:
        self.deleted_commands += 1
        self.commands = []
        return {"items": []}

    def delete_reminders(self) -> dict[str, object]:
        self.reminders = []
        return {"items": []}

    def get_reminders(self) -> dict[str, object]:
        return {"items": self.reminders}

    def get_memory_full_history(self) -> dict[str, object]:
        return {"enabled": self.full_history_enabled, "items": self.full_history}

    def set_full_history(self, enabled: bool) -> dict[str, object]:
        self.full_history_enabled = enabled
        return {"enabled": enabled}

    def delete_full_history(self) -> dict[str, object]:
        self.full_history = []
        return {"deleted": True, "items": []}

    def post_voice_message(self, payload: dict[str, object]) -> dict[str, object]:
        text = str(payload.get("text", ""))
        full_memory = bool(payload.get("fullMemory", False))
        if "回来" in text:
            intent, emotion, action = "homecoming", "surprised", "wake_and_wave"
            tool_calls: list[dict[str, object]] = []
        elif "提醒" in text:
            intent, emotion, action = "reminder", "focused", "confirm"
            reminder = {"id": "rem-1", "time": "明晚 8 点", "text": "运动"}
            self.reminders = [reminder, *self.reminders]
            tool_calls = [{"type": "reminder.create", "status": "created", "payload": reminder}]
        elif "累" in text or "复盘" in text:
            intent, emotion, action = "emotional_support", "calm", "listen"
            tool_calls = []
        else:
            intent, emotion, action = "conversation", "friendly", "idle_talk"
            tool_calls = []

        memory_ops = [
            {
                "op": "write_full_history",
                "status": "applied" if full_memory else "skipped",
                "scope": "user_enabled" if full_memory else "disabled",
            }
        ]
        if full_memory:
            self.full_history_enabled = True
            self.full_history = [{"user": text, "ai": "ok"}, *self.full_history]

        request_id = f"msg-{len(self.events)}"
        self.commands = [
            {
                "command_id": f"{request_id}-cmd-1",
                "device_id": "prototype-device",
                "type": "avatar_state",
                "payload": {"state": "speaking", "emotion": emotion, "action": action},
            },
            {
                "command_id": f"{request_id}-cmd-2",
                "device_id": "prototype-device",
                "type": "audio_tts",
                "payload": {"text": "ok", "duration_ms": 1200},
            },
        ]
        if tool_calls:
            self.commands.append(
                {
                    "command_id": f"{request_id}-cmd-3",
                    "device_id": "prototype-device",
                    "type": "reminder_sync",
                    "payload": {"items": self.reminders},
                }
            )

        return {
            "schema_version": "session.voice_message.v1",
            "session": {
                "schema_version": "session.message.v1",
                "request_id": request_id,
                "reply": {
                    "intent": intent,
                    "emotion": emotion,
                    "action": action,
                    "text": "ok",
                    "tts_text": "ok",
                    "display_text": "ok",
                    "safety": {"level": "normal"},
                },
                "tool_calls": tool_calls,
                "memory_ops": memory_ops,
                "device_commands": list(self.commands),
                "state": {
                    "full_history_enabled": self.full_history_enabled,
                    "full_history_count": len(self.full_history),
                    "reminders": self.reminders,
                },
            },
        }

    def get_pending(self, *, device_id: str, limit: int) -> dict[str, object]:
        return {
            "schema_version": "device.commands.pending.v1",
            "items": self.commands[:limit],
            "count": min(len(self.commands), limit),
            "total_pending": len(self.commands),
        }

    def post_event(self, *, event_type: str, detail: str) -> dict[str, object]:
        event = {"type": event_type, "detail": detail}
        self.events.append(event)
        return {"item": event}

    def ack_commands(self, *, command_ids: list[str], device_id: str) -> dict[str, object]:
        command_id_set = set(command_ids)
        acked = [command for command in self.commands if command["command_id"] in command_id_set]
        self.commands = [command for command in self.commands if command["command_id"] not in command_id_set]
        return {"schema_version": "device.commands.ack.v1", "acked": acked}

    def get_events(self) -> dict[str, object]:
        return {"items": self.events}

    def set_last_interaction_at(self, timestamp: str) -> dict[str, object]:
        self.last_interaction_at = timestamp
        return {"ok": True, "last_interaction_at": timestamp}


class MvpDemoCheckTests(unittest.TestCase):
    def load_module(self):
        self.assertTrue(SCRIPT.exists(), "mvp_demo_check.py should exist")
        spec = importlib.util.spec_from_file_location("mvp_demo_check", SCRIPT)
        self.assertIsNotNone(spec)
        self.assertIsNotNone(spec.loader)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_cli_help_works_when_script_is_executed_by_path(self) -> None:
        self.assertTrue(SCRIPT.exists(), "mvp_demo_check.py should exist")
        completed = subprocess.run(
            [sys.executable, str(SCRIPT), "--help"],
            capture_output=True,
            encoding="utf-8",
            check=False,
        )

        self.assertEqual(0, completed.returncode)
        self.assertIn("Run the MVP demo acceptance check.", completed.stdout)
        self.assertIn("--report-file", completed.stdout)
        self.assertIn("--supplier-name", completed.stdout)
        self.assertIn("--hardware-sample-id", completed.stdout)
        self.assertIn("--firmware-version", completed.stdout)
        self.assertIn("--hardware-notes", completed.stdout)
        self.assertIn("--test-batch-id", completed.stdout)
        self.assertIn("--test-operator", completed.stdout)
        self.assertIn("--test-location", completed.stdout)
        self.assertIn("--test-purpose", completed.stdout)
        self.assertIn("--test-notes", completed.stdout)
        self.assertIn("--review-status", completed.stdout)
        self.assertIn("--review-notes", completed.stdout)

    def test_powershell_wrapper_exists(self) -> None:
        self.assertTrue(WRAPPER.exists(), "Run-MvpDemo.ps1 should exist")
        content = WRAPPER.read_text(encoding="utf-8")
        self.assertIn("backend\\tools\\mvp_demo_check.py", content)
        self.assertIn("Python 3.12", content)
        self.assertIn("Do not continue with a fallback runtime", content)
        self.assertIn("--base-url", content)
        self.assertIn("ReportFile", content)
        self.assertIn("--report-file", content)
        self.assertIn("SupplierName", content)
        self.assertIn("--supplier-name", content)
        self.assertIn("HardwareSampleId", content)
        self.assertIn("--hardware-sample-id", content)
        self.assertIn("FirmwareVersion", content)
        self.assertIn("--firmware-version", content)
        self.assertIn("HardwareNotes", content)
        self.assertIn("--hardware-notes", content)
        self.assertIn("TestBatchId", content)
        self.assertIn("--test-batch-id", content)
        self.assertIn("--test-operator", content)
        self.assertIn("--test-location", content)
        self.assertIn("--test-purpose", content)
        self.assertIn("--test-notes", content)
        self.assertIn("--review-status", content)
        self.assertIn("--review-notes", content)

    def test_run_demo_accepts_all_mvp_scenarios(self) -> None:
        demo = self.load_module()

        result = demo.run_demo(FakeMvpDemoClient(), adapter=DemoAdapter(), device_id="prototype-device", limit=20)

        self.assertTrue(result["ok"])
        self.assertEqual("mvp.demo_check.v1", result["schema_version"])
        scenario_names = [scenario["name"] for scenario in result["scenarios"]]
        self.assertEqual(
            [
                "readiness_visibility",
                "homecoming_wake",
                "companion_chat",
                "reminder_creation",
                "memory_privacy",
                "idle_wake",
            ],
            scenario_names,
        )
        self.assertTrue(all(scenario["ok"] for scenario in result["scenarios"]))
        self.assertEqual(
            {
                "schema_version": "mvp.demo_evaluation.v1",
                "status": "pass",
                "total_scenarios": 6,
                "passed_scenarios": 6,
                "failed_scenarios": 0,
                "pass_rate": 1.0,
                "failures": [],
            },
            result["evaluation"],
        )

        readiness = result["scenarios"][0]
        self.assertEqual("CompanionPrototype/test", readiness["server_version"])
        self.assertEqual("ready", readiness["device_adapter_status"])
        self.assertEqual([], readiness["device_adapter_missing_config"])
        self.assertEqual(
            {
                "schema_version": "mvp.hardware_sample.v1",
                "adapter_type": "demo_adapter",
                "supplier_name": None,
                "hardware_sample_id": None,
                "firmware_version": None,
                "test_batch_id": None,
                "notes": None,
            },
            result["hardware_sample"],
        )

    def test_run_demo_records_supplier_sample_metadata(self) -> None:
        demo = self.load_module()

        result = demo.run_demo(
            FakeMvpDemoClient(),
            adapter=DemoAdapter(),
            device_id="prototype-device",
            limit=20,
            sample_metadata={
                "supplier_name": "  Vendor A  ",
                "hardware_sample_id": " sample-001 ",
                "firmware_version": " fw-0.3.1 ",
                "test_batch_id": " batch-202607 ",
                "notes": " first bench sample ",
            },
        )

        self.assertTrue(result["ok"])
        self.assertEqual(
            {
                "schema_version": "mvp.hardware_sample.v1",
                "adapter_type": "demo_adapter",
                "supplier_name": "Vendor A",
                "hardware_sample_id": "sample-001",
                "firmware_version": "fw-0.3.1",
                "test_batch_id": "batch-202607",
                "notes": "first bench sample",
            },
            result["hardware_sample"],
        )

    def test_run_demo_records_normalized_sample_test_context(self) -> None:
        demo = self.load_module()

        result = demo.run_demo(
            FakeMvpDemoClient(),
            adapter=DemoAdapter(),
            device_id="prototype-device",
            limit=20,
            test_metadata={
                "test_operator": "  QA One  ",
                "test_location": " Bench 3 ",
                "test_purpose": " comparison ",
                "test_notes": " side-by-side run ",
                "review_status": " needs_review ",
                "review_notes": " display flicker at startup ",
            },
        )

        self.assertTrue(result["ok"])
        self.assertEqual("pass", result["evaluation"]["status"])
        record = result["sample_test_record"]
        self.assertEqual("mvp.sample_test_record.v1", record["schema_version"])
        self.assertEqual("QA One", record["test_operator"])
        self.assertEqual("Bench 3", record["test_location"])
        self.assertEqual("comparison", record["test_purpose"])
        self.assertEqual("side-by-side run", record["test_notes"])
        self.assertEqual("needs_review", record["review_status"])
        self.assertEqual("display flicker at startup", record["review_notes"])
        parsed = datetime.fromisoformat(record["tested_at"])
        self.assertIsNotNone(parsed.utcoffset())

    def test_sample_test_record_defaults_and_validation(self) -> None:
        demo = self.load_module()

        record = demo.build_sample_test_record({}, tested_at="2026-07-13T10:30:00+08:00")
        self.assertEqual(
            {
                "schema_version": "mvp.sample_test_record.v1",
                "tested_at": "2026-07-13T10:30:00+08:00",
                "test_operator": None,
                "test_location": None,
                "test_purpose": "supplier_sample",
                "test_notes": None,
                "review_status": "not_flagged",
                "review_notes": None,
            },
            record,
        )

        with self.assertRaisesRegex(ValueError, "unsupported test purpose"):
            demo.build_sample_test_record({"test_purpose": "purchase_decision"})
        with self.assertRaisesRegex(ValueError, "review_notes is required"):
            demo.build_sample_test_record({"review_status": "needs_review"})
        with self.assertRaisesRegex(ValueError, "test_notes is required"):
            demo.build_sample_test_record({"test_purpose": "other"})

    def test_main_network_error_report_includes_normalized_sample_test_record(self) -> None:
        demo = self.load_module()

        def fail_run_demo(*args: object, **kwargs: object) -> dict[str, object]:
            raise OSError("backend unavailable")

        demo.run_demo = fail_run_demo
        with tempfile.TemporaryDirectory() as tmp:
            report_path = Path(tmp) / "network-error.json"
            return_code = demo.main(
                [
                    "--adapter",
                    "mock",
                    "--report-file",
                    str(report_path),
                    "--test-operator",
                    "  QA Two  ",
                    "--test-location",
                    " Bench 4 ",
                    "--test-purpose",
                    "regression",
                    "--test-notes",
                    " nightly run ",
                    "--review-status",
                    "needs_review",
                    "--review-notes",
                    " startup warning ",
                ]
            )

            self.assertEqual(1, return_code)
            report = json.loads(report_path.read_text(encoding="utf-8"))
            self.assertFalse(report["ok"])
            self.assertEqual("OSError: backend unavailable", report["error"])
            self.assertEqual(
                {
                    "schema_version": "mvp.sample_test_record.v1",
                    "test_operator": "QA Two",
                    "test_location": "Bench 4",
                    "test_purpose": "regression",
                    "test_notes": "nightly run",
                    "review_status": "needs_review",
                    "review_notes": "startup warning",
                },
                {
                    key: report["sample_test_record"][key]
                    for key in (
                        "schema_version",
                        "test_operator",
                        "test_location",
                        "test_purpose",
                        "test_notes",
                        "review_status",
                        "review_notes",
                    )
                },
            )

    def test_cli_rejects_needs_review_without_notes_before_backend_contact(self) -> None:
        completed = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "--adapter",
                "mock",
                "--base-url",
                "http://127.0.0.1:1",
                "--review-status",
                "needs_review",
            ],
            capture_output=True,
            encoding="utf-8",
            check=False,
        )

        self.assertEqual(2, completed.returncode)
        self.assertIn("review_notes is required when review_status is needs_review", completed.stderr)
        self.assertNotIn("ConnectionRefusedError", completed.stderr)

    def test_write_report_creates_parent_directory_and_preserves_result(self) -> None:
        demo = self.load_module()
        result = demo.run_demo(FakeMvpDemoClient(), adapter=DemoAdapter(), device_id="prototype-device", limit=20)

        with tempfile.TemporaryDirectory() as tmp:
            report_path = Path(tmp) / "nested" / "mvp-demo-report.json"

            returned_path = demo.write_report(result, report_path)

            self.assertEqual(report_path, returned_path)
            self.assertTrue(report_path.exists())
            saved = json.loads(report_path.read_text(encoding="utf-8"))
            self.assertEqual(result, saved)
            self.assertEqual("mvp.demo_check.v1", saved["schema_version"])
            self.assertTrue(saved["ok"])
            self.assertEqual(
                [
                    "readiness_visibility",
                    "homecoming_wake",
                    "companion_chat",
                    "reminder_creation",
                    "memory_privacy",
                    "idle_wake",
                ],
                [scenario["name"] for scenario in saved["scenarios"]],
            )

    def test_run_demo_fails_when_provider_or_adapter_status_blocks_demo(self) -> None:
        demo = self.load_module()

        result = demo.run_demo(
            FakeMvpDemoClient(provider_blocking=True, adapter_blocking=True),
            adapter=DemoAdapter(),
            device_id="prototype-device",
            limit=20,
        )

        self.assertFalse(result["ok"])
        readiness = result["scenarios"][0]
        self.assertEqual("readiness_visibility", readiness["name"])
        self.assertFalse(readiness["ok"])
        self.assertIn("blocking", readiness["error"])
        self.assertEqual("blocked", result["evaluation"]["status"])
        self.assertEqual(6, result["evaluation"]["total_scenarios"])
        self.assertEqual(5, result["evaluation"]["passed_scenarios"])
        self.assertEqual(1, result["evaluation"]["failed_scenarios"])
        self.assertEqual("readiness_visibility", result["evaluation"]["failures"][0]["name"])
        self.assertIn("blocking", result["evaluation"]["failures"][0]["error"])


if __name__ == "__main__":
    unittest.main()
