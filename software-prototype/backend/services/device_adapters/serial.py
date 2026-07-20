# -*- coding: utf-8 -*-
"""Disclosed serial stub adapter (Stage 3, P0-1).

This is NOT real hardware. It executes commands with mock semantics but tags
every result with the ``serial_stub`` transport so the disclosure is
honest. When ``AI_COMPANION_DEVICE_SIMULATE_TRANSPORT_DROP=true`` it
raises :class:`DeviceTransportError` to exercise the reconnect/backoff path
with no real UART.
"""

from __future__ import annotations

import os

from typing import Any

from services.device_adapters.base import DeviceExecutionResult, DeviceTransportError
from services.device_adapters.bluetooth import describe_stub_command
from services.device_commands import default_device_capabilities


class SerialStubAdapter:
    name = "serial_stub"

    def capabilities(self) -> list[str]:
        return default_device_capabilities()

    def execute(self, command: dict[str, Any]) -> DeviceExecutionResult:
        if _simulate_transport_drop():
            raise DeviceTransportError(
                "serial stub transport dropped (simulated); not a real UART"
            )
        command_id = str(command.get("command_id", "")).strip()
        ok, detail = describe_stub_command(command, transport="serial")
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
