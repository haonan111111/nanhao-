# -*- coding: utf-8 -*-
"""Device adapter selection."""

from __future__ import annotations

import os

from services.device_adapters.base import DeviceAdapter
from services.device_adapters.bluetooth import BluetoothStubAdapter
from services.device_adapters.http import DEFAULT_COMMAND_PATH, HttpDeviceAdapter
from services.device_adapters.mock import MockDeviceAdapter
from services.device_adapters.serial import SerialStubAdapter


class DeviceAdapterConfigError(ValueError):
    def __init__(self, adapter_name: str, supported_adapters: list[str], message: str | None = None) -> None:
        self.adapter_name = adapter_name
        self.supported_adapters = supported_adapters
        super().__init__(message or f"unsupported device adapter: {adapter_name}")


SUPPORTED_ADAPTERS = ["http", "mock", "bluetooth", "serial"]


def adapter_setting(name: str | None = None) -> str:
    value = name if name is not None else os.environ.get("AI_COMPANION_DEVICE_ADAPTER", "mock")
    return str(value).strip().lower() or "mock"


def get_device_adapter(name: str | None = None) -> DeviceAdapter:
    selected = adapter_setting(name)
    if selected == "mock":
        return MockDeviceAdapter()
    if selected == "http":
        base_url = os.environ.get("AI_COMPANION_DEVICE_HTTP_BASE_URL", "").strip()
        if not base_url:
            raise DeviceAdapterConfigError(
                selected,
                SUPPORTED_ADAPTERS,
                "AI_COMPANION_DEVICE_HTTP_BASE_URL is required for http device adapter",
            )
        timeout_seconds = _optional_float(os.environ.get("AI_COMPANION_DEVICE_HTTP_TIMEOUT"), default=5)
        return HttpDeviceAdapter(
            base_url=base_url,
            command_path=os.environ.get("AI_COMPANION_DEVICE_HTTP_COMMAND_PATH", DEFAULT_COMMAND_PATH),
            token=os.environ.get("AI_COMPANION_DEVICE_HTTP_TOKEN"),
            timeout_seconds=timeout_seconds,
        )
    if selected == "bluetooth":
        return BluetoothStubAdapter()
    if selected == "serial":
        return SerialStubAdapter()
    raise DeviceAdapterConfigError(selected, SUPPORTED_ADAPTERS)


def _optional_float(value: str | None, *, default: float) -> float:
    if value is None or not value.strip():
        return default
    try:
        parsed = float(value)
    except ValueError:
        return default
    if parsed <= 0:
        return default
    return parsed
