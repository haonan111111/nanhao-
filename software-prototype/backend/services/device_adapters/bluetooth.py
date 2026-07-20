# -*- coding: utf-8 -*-
"""Disclosed BLE stub adapter (Stage 3, P0-1).

This is NOT real hardware. It executes commands with mock semantics but tags
every result with the ``bluetooth_stub`` transport so the disclosure is
honest. When ``AI_COMPANION_DEVICE_SIMULATE_TRANSPORT_DROP=true`` it
raises :class:`DeviceTransportError` to exercise the reconnect/backoff path
with no real radio.
"""

from __future__ import annotations

import os

from typing import Any

from services.device_adapters.base import DeviceExecutionResult, DeviceTransportError
from services.device_commands import default_device_capabilities


class BluetoothStubAdapter:
    name = "bluetooth_stub"

    def capabilities(self) -> list[str]:
        return default_device_capabilities()

    def execute(self, command: dict[str, Any]) -> DeviceExecutionResult:
        if _simulate_transport_drop():
            raise DeviceTransportError(
                "bluetooth stub transport dropped (simulated); not a real radio"
            )
        command_id = str(command.get("command_id", "")).strip()
        ok, detail = describe_stub_command(command, transport="bluetooth")
        event_type = (
            f"{self.name}.command_executed" if ok else f"{self.name}.command_failed"
        )
        return DeviceExecutionResult(
            command_id=command_id,
            success=ok,
            should_ack=ok and bool(command_id),
            event_type=event_type,
            detail=detail,
        )


def _simulate_transport_drop() -> bool:
    return os.environ.get("AI_COMPANION_DEVICE_SIMULATE_TRANSPORT_DROP", "").strip().lower() == "true"


def describe_stub_command(command: dict[str, Any], *, transport: str) -> tuple[bool, str]:
    command_type = str(command.get("type", "unknown"))
    payload = command.get("payload", {})
    if not isinstance(payload, dict):
        payload = {}
    if command_type == "avatar_state":
        return True, (
            f"[{transport}] avatar_state "
            f"state={payload.get('state', 'unknown')} "
            f"emotion={payload.get('emotion', 'neutral')} "
            f"action={payload.get('action', 'idle')}"
        )
    if command_type == "audio_tts":
        text = str(payload.get("text", ""))
        duration_ms = payload.get("duration_ms", 0)
        return True, f"[{transport}] audio_tts text={text[:40]} duration_ms={duration_ms}"
    if command_type == "reminder_sync":
        items = payload.get("items", [])
        count = len(items) if isinstance(items, list) else 0
        return True, f"[{transport}] reminder_sync items={count}"
    return False, f"[{transport}] unsupported command type: {command_type}"
