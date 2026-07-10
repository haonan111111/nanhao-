# -*- coding: utf-8 -*-
"""Mock hardware adapter used for local protocol validation."""

from __future__ import annotations

from typing import Any

from services.device_adapters.base import DeviceExecutionResult
from services.device_commands import default_device_capabilities


class MockDeviceAdapter:
    name = "mock_device"

    def capabilities(self) -> list[str]:
        return default_device_capabilities()

    def execute(self, command: dict[str, Any]) -> DeviceExecutionResult:
        command_id = str(command.get("command_id", "")).strip()
        ok, detail = describe_mock_command(command)
        event_type = f"{self.name}.command_executed" if ok else f"{self.name}.command_failed"
        return DeviceExecutionResult(
            command_id=command_id,
            success=ok,
            should_ack=ok and bool(command_id),
            event_type=event_type,
            detail=detail,
        )


def describe_mock_command(command: dict[str, Any]) -> tuple[bool, str]:
    command_type = str(command.get("type", "unknown"))
    payload = command.get("payload", {})
    if not isinstance(payload, dict):
        payload = {}

    if command_type == "avatar_state":
        return True, (
            "avatar_state "
            f"state={payload.get('state', 'unknown')} "
            f"emotion={payload.get('emotion', 'neutral')} "
            f"action={payload.get('action', 'idle')}"
        )

    if command_type == "audio_tts":
        text = str(payload.get("text", ""))
        duration_ms = payload.get("duration_ms", 0)
        return True, f"audio_tts text={text[:40]} duration_ms={duration_ms}"

    if command_type == "reminder_sync":
        items = payload.get("items", [])
        count = len(items) if isinstance(items, list) else 0
        return True, f"reminder_sync items={count}"

    return False, f"unsupported command type: {command_type}"
