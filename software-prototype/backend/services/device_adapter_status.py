# -*- coding: utf-8 -*-
"""Device adapter readiness inspection without exposing secrets."""

from __future__ import annotations

import os
from collections.abc import Mapping
from typing import Any


ADAPTER_ENV_KEY = "AI_COMPANION_DEVICE_ADAPTER"
ADAPTER_SPECS: dict[str, dict[str, Any]] = {
    "mock": {
        "required_config": [],
        "is_mock": True,
        "transport": "mock",
    },
    "http": {
        "required_config": [
            "AI_COMPANION_DEVICE_HTTP_BASE_URL",
        ],
        "is_mock": False,
        "transport": "wifi",
    },
    "bluetooth": {
        "required_config": [],
        "is_mock": True,
        "transport": "ble",
    },
    "serial": {
        "required_config": [],
        "is_mock": True,
        "transport": "serial",
    },
}


def env_value(env: Mapping[str, str], key: str, default: str = "") -> str:
    return str(env.get(key, default)).strip()


def selected_adapter(env: Mapping[str, str]) -> str:
    return env_value(env, ADAPTER_ENV_KEY, "mock").lower() or "mock"


def adapter_detail(env: Mapping[str, str]) -> dict[str, Any]:
    selected = selected_adapter(env)
    supported_adapters = sorted(ADAPTER_SPECS)
    spec = ADAPTER_SPECS.get(selected)
    if spec is None:
        return {
            "selected": selected,
            "status": "unsupported",
            "is_mock": False,
            "transport": "unknown",
            "required_config": [],
            "missing_config": [],
            "supported_adapters": supported_adapters,
            "message": f"Unsupported device adapter: {selected}",
        }

    required_config = list(spec["required_config"])
    missing_config = [key for key in required_config if not env_value(env, key)]
    is_mock = bool(spec["is_mock"])
    transport = str(spec.get("transport", "mock"))
    status = "ready" if not missing_config else "not_ready"
    if is_mock:
        if selected in ("bluetooth", "serial"):
            message = (
                f"{selected} adapter is a disclosed stub, not real hardware; "
                "available for local protocol testing only."
            )
        else:
            message = "Mock device adapter is available for local protocol testing only."
    elif status == "ready":
        message = "Device adapter configuration is present; supplier runtime execution may still fail visibly."
    else:
        message = "Real device adapter is selected but required configuration is missing."

    return {
        "selected": selected,
        "status": status,
        "is_mock": is_mock,
        "transport": transport,
        "required_config": required_config,
        "missing_config": missing_config,
        "supported_adapters": supported_adapters,
        "message": message,
    }


def build_device_adapter_status(env: Mapping[str, str] | None = None) -> dict[str, Any]:
    source_env = os.environ if env is None else env
    adapter = adapter_detail(source_env)
    blocking = []
    if adapter["status"] in {"not_ready", "unsupported"}:
        blocking.append(
            {
                "selected": adapter["selected"],
                "status": adapter["status"],
                "missing_config": adapter["missing_config"],
                "message": adapter["message"],
            }
        )
    return {
        "schema_version": "device_adapter.status.v1",
        "adapter": adapter,
        "blocking": blocking,
    }
