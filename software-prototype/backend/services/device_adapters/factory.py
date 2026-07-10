# -*- coding: utf-8 -*-
"""Device adapter selection."""

from __future__ import annotations

import os

from services.device_adapters.base import DeviceAdapter
from services.device_adapters.mock import MockDeviceAdapter


class DeviceAdapterConfigError(ValueError):
    def __init__(self, adapter_name: str, supported_adapters: list[str]) -> None:
        self.adapter_name = adapter_name
        self.supported_adapters = supported_adapters
        super().__init__(f"unsupported device adapter: {adapter_name}")


def adapter_setting(name: str | None = None) -> str:
    value = name if name is not None else os.environ.get("AI_COMPANION_DEVICE_ADAPTER", "mock")
    return str(value).strip().lower() or "mock"


def get_device_adapter(name: str | None = None) -> DeviceAdapter:
    selected = adapter_setting(name)
    if selected == "mock":
        return MockDeviceAdapter()
    raise DeviceAdapterConfigError(selected, ["mock"])
