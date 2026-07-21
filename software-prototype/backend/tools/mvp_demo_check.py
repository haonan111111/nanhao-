# -*- coding: utf-8 -*-
"""MVP demo acceptance check.

This script verifies the demoable software loop with fixed product scenarios.
It checks readiness visibility, dialogue intents, reminder creation, privacy
defaults, and device command acknowledgement through the adapter boundary.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Protocol
from urllib.error import HTTPError, URLError

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.device_adapters import DeviceAdapter, get_device_adapter  # noqa: E402
from tools.e2e_smoke import HttpSmokeClient  # noqa: E402
from tools.mock_device_runner import run_once  # noqa: E402


TEST_PURPOSES = ("supplier_sample", "regression", "comparison", "other")
REVIEW_STATUSES = ("not_flagged", "needs_review")


class DemoScenarioError(RuntimeError):
    """Raised when one demo scenario does not meet the MVP contract."""


class MvpDemoClient(Protocol):
    def get_health(self) -> dict[str, Any]:
        """Return backend health."""

    def get_diagnostics(self) -> dict[str, Any]:
        """Return diagnostics."""

    def get_policy(self) -> dict[str, Any]:
        """Return policy."""

    def get_provider_status(self) -> dict[str, Any]:
        """Return provider readiness."""

    def get_device_adapter_status(self) -> dict[str, Any]:
        """Return device adapter readiness."""

    def delete_commands(self) -> dict[str, Any]:
        """Clear pending device commands."""

    def delete_reminders(self) -> dict[str, Any]:
        """Clear reminders."""

    def get_reminders(self) -> dict[str, Any]:
        """Return reminders."""

    def get_memory_full_history(self) -> dict[str, Any]:
        """Return full-history state."""

    def set_full_history(self, enabled: bool) -> dict[str, Any]:
        """Set full-history opt-in state."""

    def delete_full_history(self) -> dict[str, Any]:
        """Delete full-history entries."""

    def post_voice_message(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Create a voice-message session."""

    def set_last_interaction_at(self, timestamp: str) -> dict[str, Any]:
        """Backdate the session's last interaction timestamp (idle/wake demo aid)."""

    def get_pending(self, *, device_id: str, limit: int) -> dict[str, Any]:
        """Return pending commands."""

    def post_event(self, *, event_type: str, detail: str) -> dict[str, Any]:
        """Post a device event."""

    def ack_commands(self, *, command_ids: list[str], device_id: str) -> dict[str, Any]:
        """Acknowledge commands."""

    def get_events(self) -> dict[str, Any]:
        """Return device events."""


class HttpMvpDemoClient(HttpSmokeClient):
    def get_health(self) -> dict[str, Any]:
        return self._request("/health")

    def get_diagnostics(self) -> dict[str, Any]:
        return self._request("/diagnostics")

    def get_policy(self) -> dict[str, Any]:
        return self._request("/policy")

    def get_provider_status(self) -> dict[str, Any]:
        return self._request("/providers/status")

    def get_device_adapter_status(self) -> dict[str, Any]:
        return self._request("/device/adapter/status")

    def delete_reminders(self) -> dict[str, Any]:
        return self._request("/reminders", method="DELETE")

    def get_reminders(self) -> dict[str, Any]:
        return self._request("/reminders")

    def set_last_interaction_at(self, timestamp: str) -> dict[str, Any]:
        return self._request(
            "/session/debug",
            method="POST",
            payload={"last_interaction_at": timestamp},
        )

    def get_memory_full_history(self) -> dict[str, Any]:
        return self._request("/memory/full-history")

    def set_full_history(self, enabled: bool) -> dict[str, Any]:
        return self._request("/memory/full-history", method="POST", payload={"enabled": enabled})

    def delete_full_history(self) -> dict[str, Any]:
        return self._request("/memory/full-history", method="DELETE")


def expect(condition: bool, message: str) -> None:
    if not condition:
        raise DemoScenarioError(message)


def _items(payload: dict[str, Any]) -> list[Any]:
    items = payload.get("items", [])
    return items if isinstance(items, list) else []


def _pending_count(payload: dict[str, Any]) -> int:
    total = payload.get("total_pending")
    if isinstance(total, int):
        return total
    count = payload.get("count")
    if isinstance(count, int):
        return count
    return len(_items(payload))


def _session_payload(voice: dict[str, Any]) -> dict[str, Any]:
    expect(voice.get("schema_version") == "session.voice_message.v1", "voice-message schema mismatch")
    session = voice.get("session")
    expect(isinstance(session, dict), "voice-message response is missing session payload")
    expect(session.get("schema_version") == "session.message.v1", "session schema mismatch")
    return session


def _command_types(session: dict[str, Any]) -> set[str]:
    commands = session.get("device_commands", [])
    expect(isinstance(commands, list) and commands, "session did not return device commands")
    return {str(command.get("type", "")) for command in commands if isinstance(command, dict)}


def _execute_pending(
    client: MvpDemoClient,
    *,
    adapter: DeviceAdapter,
    device_id: str,
    limit: int,
) -> dict[str, Any]:
    pending_before = _pending_count(client.get_pending(device_id=device_id, limit=limit))
    expect(pending_before > 0, "no pending device commands to execute")

    runner = run_once(client, device_id=device_id, limit=limit, adapter=adapter)
    expect(runner.get("failed") == 0, f"device runner failed commands: {runner.get('failed')}")
    expect(runner.get("executed") == pending_before, "device runner executed count mismatch")

    pending_after = _pending_count(client.get_pending(device_id=device_id, limit=limit))
    expect(pending_after == 0, f"pending commands remain after ack: {pending_after}")
    return {
        "pending_before": pending_before,
        "executed": runner.get("executed", 0),
        "pending_after": pending_after,
        "adapter": runner.get("adapter"),
    }


def scenario_readiness_visibility(client: MvpDemoClient) -> dict[str, Any]:
    health = client.get_health()
    diagnostics = client.get_diagnostics()
    policy = client.get_policy()
    providers = client.get_provider_status()
    adapter = client.get_device_adapter_status()

    expect(health.get("ok") is True, "backend health is not ok")
    expect(diagnostics.get("schema_version") == "diagnostics.v1", "diagnostics schema mismatch")
    expect(policy.get("schema_version") == "policy.v1", "policy schema mismatch")
    expect(providers.get("schema_version") == "providers.status.v1", "provider status schema mismatch")
    expect(adapter.get("schema_version") == "device_adapter.status.v1", "adapter status schema mismatch")
    expect(not providers.get("blocking"), f"provider blocking: {providers.get('blocking')}")
    expect(not adapter.get("blocking"), f"device adapter blocking: {adapter.get('blocking')}")
    expect("device_adapter_readiness" in diagnostics, "diagnostics is missing device adapter readiness")

    provider_details = providers.get("providers", {})
    adapter_detail = adapter.get("adapter", {})
    missing_config = adapter_detail.get("missing_config", []) if isinstance(adapter_detail, dict) else []
    if not isinstance(missing_config, list):
        missing_config = []
    return {
        "server_version": diagnostics.get("server_version"),
        "providers": sorted(provider_details) if isinstance(provider_details, dict) else [],
        "device_adapter": adapter_detail.get("selected") if isinstance(adapter_detail, dict) else None,
        "device_adapter_status": adapter_detail.get("status") if isinstance(adapter_detail, dict) else None,
        "device_adapter_missing_config": missing_config,
        "mock_disclosure_required": bool(providers.get("mock_disclosure_required", False)),
    }


def _voice_scenario(
    client: MvpDemoClient,
    *,
    text: str,
    persona: str,
    expected_intent: str,
    expected_action: str,
    adapter: DeviceAdapter,
    device_id: str,
    limit: int,
    expect_tool_call: str | None = None,
    expect_command_type: str | None = None,
) -> dict[str, Any]:
    client.delete_commands()
    voice = client.post_voice_message(
        {
            "text": text,
            "language": "zh-CN",
            "audio_format": "mock",
            "nickname": "主人",
            "persona": persona,
            "fullMemory": False,
        }
    )
    session = _session_payload(voice)
    reply = session.get("reply", {})
    expect(isinstance(reply, dict), "session reply is missing")
    expect(reply.get("intent") == expected_intent, f"unexpected intent: {reply.get('intent')}")
    expect(reply.get("action") == expected_action, f"unexpected action: {reply.get('action')}")
    expect(bool(reply.get("display_text")), "reply display_text is required for demo")

    command_types = _command_types(session)
    expect("avatar_state" in command_types, "avatar_state command missing")
    expect("audio_tts" in command_types, "audio_tts command missing")
    if expect_command_type:
        expect(expect_command_type in command_types, f"{expect_command_type} command missing")

    tool_calls = session.get("tool_calls", [])
    if expect_tool_call:
        expect(
            any(isinstance(call, dict) and call.get("type") == expect_tool_call for call in tool_calls),
            f"{expect_tool_call} tool call missing",
        )

    execution = _execute_pending(client, adapter=adapter, device_id=device_id, limit=limit)
    return {
        "intent": reply.get("intent"),
        "action": reply.get("action"),
        "command_types": sorted(command_types),
        **execution,
    }


def scenario_homecoming_wake(
    client: MvpDemoClient,
    *,
    adapter: DeviceAdapter,
    device_id: str,
    limit: int,
) -> dict[str, Any]:
    return _voice_scenario(
        client,
        text="宝宝我回来了",
        persona="friend",
        expected_intent="homecoming",
        expected_action="wake_and_wave",
        adapter=adapter,
        device_id=device_id,
        limit=limit,
    )


def scenario_companion_chat(
    client: MvpDemoClient,
    *,
    adapter: DeviceAdapter,
    device_id: str,
    limit: int,
) -> dict[str, Any]:
    return _voice_scenario(
        client,
        text="今天有点累，想复盘一下",
        persona="friend",
        expected_intent="emotional_support",
        expected_action="listen",
        adapter=adapter,
        device_id=device_id,
        limit=limit,
    )


def scenario_reminder_creation(
    client: MvpDemoClient,
    *,
    adapter: DeviceAdapter,
    device_id: str,
    limit: int,
) -> dict[str, Any]:
    client.delete_reminders()
    result = _voice_scenario(
        client,
        text="明晚 8 点提醒我运动",
        persona="friend",
        expected_intent="reminder",
        expected_action="confirm",
        adapter=adapter,
        device_id=device_id,
        limit=limit,
        expect_tool_call="reminder.create",
        expect_command_type="reminder_sync",
    )
    reminders = _items(client.get_reminders())
    expect(len(reminders) >= 1, "reminder was not persisted")
    return {**result, "reminder_count": len(reminders)}


def scenario_memory_privacy(client: MvpDemoClient) -> dict[str, Any]:
    client.delete_commands()
    client.delete_full_history()
    client.set_full_history(False)

    initial = client.get_memory_full_history()
    expect(initial.get("enabled") is False, "full history should start disabled for demo")
    expect(len(_items(initial)) == 0, "full history should start empty for demo")

    disabled_voice = client.post_voice_message(
        {
            "text": "记住我喜欢科幻角色",
            "language": "zh-CN",
            "audio_format": "mock",
            "nickname": "主人",
            "persona": "friend",
            "fullMemory": False,
        }
    )
    disabled_session = _session_payload(disabled_voice)
    disabled_history = client.get_memory_full_history()
    expect(disabled_history.get("enabled") is False, "full history opt-in changed unexpectedly")
    expect(len(_items(disabled_history)) == 0, "full history was written while disabled")
    client.delete_commands()

    enabled_voice = client.post_voice_message(
        {
            "text": "记住我喜欢科幻角色",
            "language": "zh-CN",
            "audio_format": "mock",
            "nickname": "主人",
            "persona": "friend",
            "fullMemory": True,
        }
    )
    enabled_session = _session_payload(enabled_voice)
    enabled_history = client.get_memory_full_history()
    expect(enabled_history.get("enabled") is True, "full history did not enable after opt-in")
    expect(len(_items(enabled_history)) >= 1, "full history was not written after opt-in")

    client.delete_commands()
    client.set_full_history(False)
    client.delete_full_history()
    return {
        "disabled_memory_ops": len(disabled_session.get("memory_ops", [])),
        "enabled_memory_ops": len(enabled_session.get("memory_ops", [])),
        "full_history_count_after_opt_in": len(_items(enabled_history)),
    }


def scenario_idle_wake(
    client: MvpDemoClient,
    *,
    adapter: DeviceAdapter,
    device_id: str,
    limit: int,
) -> dict[str, Any]:
    client.delete_commands()
    # Backdate the last interaction beyond the idle threshold so the next
    # message is treated as a wake (idle/sleeping -> waking).
    idle_iso = (datetime.now(timezone.utc) - timedelta(seconds=120)).isoformat()
    client.set_last_interaction_at(idle_iso)

    voice = client.post_voice_message(
        {
            "text": "宝宝我回来了",
            "language": "zh-CN",
            "audio_format": "mock",
            "nickname": "主人",
            "persona": "friend",
            "fullMemory": False,
        }
    )
    session = _session_payload(voice)
    reply = session.get("reply", {})
    expect(isinstance(reply, dict), "session reply is missing")
    expect(bool(reply.get("display_text")), "reply display_text is required for demo")

    command_types = _command_types(session)
    expect("avatar_state" in command_types, "avatar_state command missing")
    expect("audio_tts" in command_types, "audio_tts command missing")

    avatar_command = next(
        (
            command
            for command in session.get("device_commands", [])
            if isinstance(command, dict) and command.get("type") == "avatar_state"
        ),
        None,
    )
    expect(avatar_command is not None, "avatar_state command missing in device_commands")
    payload = avatar_command.get("payload", {})
    state_value = payload.get("state")
    action_value = payload.get("action")
    # I7: a waking first message yields an avatar state of waking/homecoming/
    # speaking (the 9-state vocab; homecoming is a special wake) and an action
    # within {wake_and_wave, listen, confirm, idle_talk}.
    expect(state_value in ("waking", "homecoming", "speaking"), f"unexpected avatar_state: {state_value}")
    expect(action_value in ("wake_and_wave", "listen", "confirm", "idle_talk"), f"unexpected action: {action_value}")

    execution = _execute_pending(client, adapter=adapter, device_id=device_id, limit=limit)
    return {
        "intent": reply.get("intent"),
        "action": action_value,
        "avatar_state": state_value,
        **execution,
    }


def _run_named(name: str, callback: Any) -> dict[str, Any]:
    try:
        details = callback()
    except Exception as exc:  # noqa: BLE001 - demo result should report scenario failures as data.
        return {"name": name, "ok": False, "error": f"{type(exc).__name__}: {exc}"}
    return {"name": name, "ok": True, **details}


def build_evaluation(scenarios: list[dict[str, Any]]) -> dict[str, Any]:
    failures = [
        {
            "name": str(scenario.get("name", "unknown")),
            "error": str(scenario.get("error", "unknown error")),
        }
        for scenario in scenarios
        if scenario.get("ok") is not True
    ]
    total = len(scenarios)
    passed = total - len(failures)
    return {
        "schema_version": "mvp.demo_evaluation.v1",
        "status": "pass" if not failures else "blocked",
        "total_scenarios": total,
        "passed_scenarios": passed,
        "failed_scenarios": len(failures),
        "pass_rate": round(passed / total, 4) if total else 0.0,
        "failures": failures,
    }


def _optional_text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def build_hardware_sample(adapter_type: str, metadata: dict[str, Any] | None = None) -> dict[str, Any]:
    metadata = metadata or {}
    return {
        "schema_version": "mvp.hardware_sample.v1",
        "adapter_type": adapter_type,
        "supplier_name": _optional_text(metadata.get("supplier_name")),
        "hardware_sample_id": _optional_text(metadata.get("hardware_sample_id")),
        "firmware_version": _optional_text(metadata.get("firmware_version")),
        "test_batch_id": _optional_text(metadata.get("test_batch_id")),
        "notes": _optional_text(metadata.get("notes")),
    }


def build_sample_test_record(
    metadata: dict[str, Any] | None = None,
    *,
    tested_at: str | None = None,
) -> dict[str, Any]:
    metadata = metadata or {}
    test_purpose = _optional_text(metadata.get("test_purpose")) or "supplier_sample"
    review_status = _optional_text(metadata.get("review_status")) or "not_flagged"
    test_notes = _optional_text(metadata.get("test_notes"))
    review_notes = _optional_text(metadata.get("review_notes"))

    if test_purpose not in TEST_PURPOSES:
        raise ValueError(f"unsupported test purpose: {test_purpose}")
    if review_status not in REVIEW_STATUSES:
        raise ValueError(f"unsupported review status: {review_status}")
    if test_purpose == "other" and test_notes is None:
        raise ValueError("test_notes is required when test_purpose is other")
    if review_status == "needs_review" and review_notes is None:
        raise ValueError("review_notes is required when review_status is needs_review")

    return {
        "schema_version": "mvp.sample_test_record.v1",
        "tested_at": _optional_text(tested_at)
        or datetime.now().astimezone().isoformat(timespec="seconds"),
        "test_operator": _optional_text(metadata.get("test_operator")),
        "test_location": _optional_text(metadata.get("test_location")),
        "test_purpose": test_purpose,
        "test_notes": test_notes,
        "review_status": review_status,
        "review_notes": review_notes,
    }


def run_demo(
    client: MvpDemoClient,
    *,
    adapter: DeviceAdapter | None = None,
    device_id: str = "prototype-device",
    limit: int = 20,
    sample_metadata: dict[str, Any] | None = None,
    test_metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    adapter = adapter or get_device_adapter()
    sample_test_record = build_sample_test_record(test_metadata)
    scenarios = [
        _run_named("readiness_visibility", lambda: scenario_readiness_visibility(client)),
        _run_named(
            "homecoming_wake",
            lambda: scenario_homecoming_wake(client, adapter=adapter, device_id=device_id, limit=limit),
        ),
        _run_named(
            "companion_chat",
            lambda: scenario_companion_chat(client, adapter=adapter, device_id=device_id, limit=limit),
        ),
        _run_named(
            "reminder_creation",
            lambda: scenario_reminder_creation(client, adapter=adapter, device_id=device_id, limit=limit),
        ),
        _run_named("memory_privacy", lambda: scenario_memory_privacy(client)),
        _run_named(
            "idle_wake",
            lambda: scenario_idle_wake(client, adapter=adapter, device_id=device_id, limit=limit),
        ),
    ]
    evaluation = build_evaluation(scenarios)
    return {
        "schema_version": "mvp.demo_check.v1",
        "ok": evaluation["status"] == "pass",
        "device_id": device_id,
        "adapter": adapter.name,
        "hardware_sample": build_hardware_sample(adapter.name, sample_metadata),
        "sample_test_record": sample_test_record,
        "evaluation": evaluation,
        "scenarios": scenarios,
    }


def write_report(result: dict[str, Any], report_file: str | Path) -> Path:
    report_path = Path(report_file)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report_path


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run the MVP demo acceptance check.")
    parser.add_argument("--base-url", default="http://127.0.0.1:8787")
    parser.add_argument("--device-id", default="prototype-device")
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--adapter", default=None)
    parser.add_argument("--report-file", default="")
    parser.add_argument("--supplier-name", default="")
    parser.add_argument("--hardware-sample-id", default="")
    parser.add_argument("--firmware-version", default="")
    parser.add_argument("--hardware-notes", default="")
    parser.add_argument("--test-batch-id", default="")
    parser.add_argument("--test-operator", default="")
    parser.add_argument("--test-location", default="")
    parser.add_argument("--test-purpose", choices=TEST_PURPOSES, default="supplier_sample")
    parser.add_argument("--test-notes", default="")
    parser.add_argument("--review-status", choices=REVIEW_STATUSES, default="not_flagged")
    parser.add_argument("--review-notes", default="")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    client = HttpMvpDemoClient(args.base_url)
    adapter = get_device_adapter(args.adapter)
    sample_metadata = {
        "supplier_name": args.supplier_name,
        "hardware_sample_id": args.hardware_sample_id,
        "firmware_version": args.firmware_version,
        "test_batch_id": args.test_batch_id,
        "notes": args.hardware_notes,
    }
    test_metadata = {
        "test_operator": args.test_operator,
        "test_location": args.test_location,
        "test_purpose": args.test_purpose,
        "test_notes": args.test_notes,
        "review_status": args.review_status,
        "review_notes": args.review_notes,
    }
    try:
        build_sample_test_record(test_metadata)
    except ValueError as exc:
        parser.error(str(exc))
    try:
        result = run_demo(
            client,
            adapter=adapter,
            device_id=args.device_id,
            limit=args.limit,
            sample_metadata=sample_metadata,
            test_metadata=test_metadata,
        )
    except (HTTPError, URLError, TimeoutError, OSError) as exc:
        result = {
            "schema_version": "mvp.demo_check.v1",
            "ok": False,
            "adapter": adapter.name,
            "hardware_sample": build_hardware_sample(adapter.name, sample_metadata),
            "sample_test_record": build_sample_test_record(test_metadata),
            "error": f"{type(exc).__name__}: {exc}",
            "hint": "Start the prototype backend before running the MVP demo check.",
        }
    if args.report_file:
        report_path = Path(args.report_file)
        result["report_file"] = str(report_path)
        write_report(result, report_path)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("ok") is True else 1


if __name__ == "__main__":
    raise SystemExit(main())
