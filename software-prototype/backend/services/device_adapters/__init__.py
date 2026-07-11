# -*- coding: utf-8 -*-
"""Hardware adapter boundary for executing validated device commands."""

from .base import DeviceAdapter, DeviceExecutionResult
from .factory import DeviceAdapterConfigError, get_device_adapter
from .http import HttpDeviceAdapter
from .mock import MockDeviceAdapter

__all__ = [
    "DeviceAdapter",
    "DeviceAdapterConfigError",
    "DeviceExecutionResult",
    "HttpDeviceAdapter",
    "MockDeviceAdapter",
    "get_device_adapter",
]
