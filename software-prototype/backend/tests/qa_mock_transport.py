# -*- coding: utf-8 -*-
"""Stdlib-only mock device transports for the Stage 8 network-failure harness.

These classes implement ``services.device_adapters.base.DeviceAdapter`` -- the
exact protocol the production adapters honour -- but live ENTIRELY inside the
test harness. They never touch ``services/device_adapters/*``, so the product
source stays untouched (Lead decision: no product changes for Stage 8).

Fault profiles available (P1-3 configurable fault画像):

  * ``MockLatencyAdapter``  -- ``execute()`` succeeds but sleeps a configured
                               delay (models a slow / high-latency link).
  * ``MockReorderAdapter``  -- ``execute()`` succeeds but flags reordered
                               delivery (models out-of-order transport).
  * ``DropAlwaysAdapter``   -- ``execute()`` raises ``DeviceTransportError``
                               (same semantics as the serial_stub
                               ``AI_COMPANION_DEVICE_SIMULATE_TRANSPORT_DROP``
                               path), so the control loop treats it as a
                               connection error -> ``RECONNECTING`` + backoff.

Zero third-party dependencies (Python 3.13 stdlib only).
"""

from __future__ import annotations

import time
from typing import Any

from services.device_adapters.base import DeviceExecutionResult, DeviceTransportError
from services.device_adapters.mock import describe_mock_command
from services.device_commands import default_device_capabilities


class MockLatencyAdapter:
    """Adapter that executes successfully but injects a configurable latency."""

    name = "mock_latency"

    def __init__(self, delay_ms: int = 200) -> None:
        self.delay_ms = max(0, int(delay_ms))

    def capabilities(self) -> list[str]:
        return default_device_capabilities()

    def execute(self, command: dict[str, Any]) -> DeviceExecutionResult:
        if self.delay_ms:
            time.sleep(self.delay_ms / 1000.0)
        command_id = str(command.get("command_id", "")).strip()
        ok, detail = describe_mock_command(command)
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


class MockReorderAdapter:
    """Adapter that executes successfully but flags reordered delivery."""

    name = "mock_reorder"

    def __init__(self, reorder_probability: float = 0.5) -> None:
        self.reorder_probability = max(0.0, min(1.0, float(reorder_probability)))

    def capabilities(self) -> list[str]:
        return default_device_capabilities()

    def execute(self, command: dict[str, Any]) -> DeviceExecutionResult:
        command_id = str(command.get("command_id", "")).strip()
        ok, detail = describe_mock_command(command)
        # Simulate delivery reordering by tagging the detail (never silent loss).
        if self.reorder_probability > 0:
            detail = f"reordered({detail})"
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


class DropAlwaysAdapter:
    """Adapter whose ``execute()`` always raises ``DeviceTransportError``.

    Drives the control loop into the honest ``RECONNECTING`` + backoff path
    (the loop classifies ``DeviceTransportError`` as a connection error), exactly
    like a real transport drop -- without touching any product source.
    """

    name = "mock_drop_always"

    def capabilities(self) -> list[str]:
        return default_device_capabilities()

    def execute(self, command: dict[str, Any]) -> DeviceExecutionResult:
        raise DeviceTransportError(
            "mock transport dropped (injected by Stage 8 harness); not a real link"
        )
