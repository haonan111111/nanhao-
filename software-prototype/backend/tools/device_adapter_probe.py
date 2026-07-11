# -*- coding: utf-8 -*-
"""Device adapter connectivity probe.

The probe verifies the selected hardware adapter through the same factory used
by runner tools. Real supplier endpoints are only contacted when
--allow-network is passed.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import sys
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.device_adapters.factory import (  # noqa: E402
    SUPPORTED_ADAPTERS,
    DeviceAdapterConfigError,
    adapter_setting,
    get_device_adapter,
)


DEVICE_ADAPTER_ENV_KEYS = {
    "AI_COMPANION_DEVICE_ADAPTER",
    "AI_COMPANION_DEVICE_HTTP_BASE_URL",
    "AI_COMPANION_DEVICE_HTTP_COMMAND_PATH",
    "AI_COMPANION_DEVICE_HTTP_TOKEN",
    "AI_COMPANION_DEVICE_HTTP_TIMEOUT",
}
SECRET_KEY_MARKERS = ("KEY", "TOKEN", "SECRET", "PASSWORD")
PROBE_COMMAND_ID = "device-adapter-probe"


def load_env_file(path: str | Path) -> dict[str, str]:
    env_path = Path(path)
    if not env_path.exists():
        return {}

    values: dict[str, str] = {}
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.lstrip("\ufeff").strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and ((value[0] == value[-1] == '"') or (value[0] == value[-1] == "'")):
            value = value[1:-1]
        if key.replace("_", "").isalnum() and (key[0].isalpha() or key[0] == "_"):
            values[key] = value
    return values


def effective_env(env: dict[str, str] | None) -> dict[str, str]:
    if env is None:
        return dict(os.environ)

    result = dict(os.environ)
    for key in DEVICE_ADAPTER_ENV_KEYS:
        result.pop(key, None)
    result.update({str(key): str(value) for key, value in env.items()})
    return result


@contextlib.contextmanager
def device_adapter_environment(env: dict[str, str]):
    touched_keys = set(DEVICE_ADAPTER_ENV_KEYS) | set(env.keys())
    old_values = {key: os.environ.get(key) for key in touched_keys}
    try:
        for key in DEVICE_ADAPTER_ENV_KEYS:
            os.environ.pop(key, None)
        for key, value in env.items():
            os.environ[key] = value
        yield
    finally:
        for key, value in old_values.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def secret_values(env: dict[str, str]) -> list[str]:
    values: list[str] = []
    for key, value in env.items():
        if not value:
            continue
        upper_key = key.upper()
        if any(marker in upper_key for marker in SECRET_KEY_MARKERS):
            values.append(value)
    return sorted(set(values), key=len, reverse=True)


def redact(text: str, env: dict[str, str]) -> str:
    redacted = text
    for secret in secret_values(env):
        redacted = redacted.replace(secret, "[redacted]")
    return redacted


def probe_command() -> dict[str, Any]:
    return {
        "command_id": PROBE_COMMAND_ID,
        "request_id": PROBE_COMMAND_ID,
        "device_id": "prototype-device",
        "type": "avatar_state",
        "payload": {
            "state": "speaking",
            "emotion": "friendly",
            "action": "confirm",
        },
    }


def base_result(selected: str) -> dict[str, Any]:
    return {
        "schema_version": "device_adapter.probe.v1",
        "adapter": {
            "selected": selected,
        },
        "network_attempted": False,
    }


def execution_summary(execution: Any, env: dict[str, str]) -> dict[str, Any]:
    return {
        "command_id": execution.command_id,
        "success": execution.success,
        "should_ack": execution.should_ack,
        "event_type": execution.event_type,
        "detail": redact(str(execution.detail), env),
    }


def run_probe(
    *,
    allow_network: bool,
    env: dict[str, str] | None = None,
) -> tuple[int, dict[str, Any]]:
    source_env = effective_env(env)
    selected = adapter_setting(source_env.get("AI_COMPANION_DEVICE_ADAPTER"))
    result = base_result(selected)

    if selected == "http" and not source_env.get("AI_COMPANION_DEVICE_HTTP_BASE_URL", "").strip():
        result.update(
            {
                "status": "blocked",
                "message": "HTTP device adapter is missing required configuration.",
            }
        )
        result["adapter"].update(
            {
                "missing_config": ["AI_COMPANION_DEVICE_HTTP_BASE_URL"],
                "supported_adapters": SUPPORTED_ADAPTERS,
            }
        )
        return 2, result

    if selected == "http" and not allow_network:
        result.update(
            {
                "status": "network_not_allowed",
                "message": "HTTP device adapter is configured, but supplier probing requires --allow-network.",
            }
        )
        result["adapter"]["supported_adapters"] = SUPPORTED_ADAPTERS
        return 3, result

    try:
        with device_adapter_environment(source_env):
            adapter = get_device_adapter(selected)
            execution = adapter.execute(probe_command())
    except DeviceAdapterConfigError as exc:
        result.update(
            {
                "status": "blocked",
                "message": redact(str(exc), source_env),
            }
        )
        result["adapter"].update(
            {
                "supported_adapters": exc.supported_adapters,
            }
        )
        return 2, result
    except Exception as exc:  # noqa: BLE001 - probe must report adapter failures as data.
        result.update(
            {
                "status": "failed",
                "network_attempted": selected == "http" and allow_network,
                "error": {
                    "type": type(exc).__name__,
                    "message": redact(str(exc), source_env),
                },
            }
        )
        result["adapter"]["supported_adapters"] = SUPPORTED_ADAPTERS
        return 4, result

    result["adapter"].update(
        {
            "name": adapter.name,
            "supported_adapters": SUPPORTED_ADAPTERS,
        }
    )
    result.update(
        {
            "status": "ready" if execution.success and execution.should_ack else "failed",
            "network_attempted": selected == "http",
            "execution": execution_summary(execution, source_env),
        }
    )
    return (0 if execution.success and execution.should_ack else 4), result


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Probe the selected device adapter.")
    parser.add_argument("--env-file", default="")
    parser.add_argument("--allow-network", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    env = dict(os.environ)
    if args.env_file:
        env.update(load_env_file(args.env_file))

    exit_code, result = run_probe(allow_network=args.allow_network, env=env)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
