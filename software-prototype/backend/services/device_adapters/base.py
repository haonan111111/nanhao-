# -*- coding: utf-8 -*-
"""Base protocol for hardware device adapters."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(frozen=True)
class DeviceExecutionResult:
    command_id: str
    success: bool
    should_ack: bool
    event_type: str
    detail: str


class DeviceAdapter(Protocol):
    name: str

    def capabilities(self) -> list[str]:
        """Return device command types this adapter can execute."""

    def execute(self, command: dict[str, Any]) -> DeviceExecutionResult:
        """Execute one validated device command."""
