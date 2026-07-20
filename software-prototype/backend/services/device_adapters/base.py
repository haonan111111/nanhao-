# -*- coding: utf-8 -*-
"""Base protocol for hardware device adapters."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol


class DeviceTransportError(Exception):
    """Raised by an adapter when the physical transport layer is unavailable.

    Examples: a BLE/serial stub asked to simulate a dropped link, or a
    real transport reporting a lost connection. The control loop treats it
    as a connection error (``RECONNECTING`` + backoff), exactly like a
    backend-unreachable error -- never as a silent success.
    """


@dataclass(frozen=True)
class DeviceExecutionResult:
    command_id: str
    success: bool
    should_ack: bool
    event_type: str
    detail: str
    nack: bool = False


class DeviceAdapter(Protocol):
    name: str

    def capabilities(self) -> list[str]:
        """Return device command types this adapter can execute."""

    def execute(self, command: dict[str, Any]) -> DeviceExecutionResult:
        """Execute one validated device command."""
