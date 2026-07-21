# -*- coding: utf-8 -*-
"""Validation for hardware-facing device commands."""

from __future__ import annotations

import os
from typing import Any

from services.event_log import record_device_event, utc_now


DEFAULT_ACK_TIMEOUT_MS = 30000
MAX_ACK_TIMEOUT_MS = 300000

MAX_TTS_TEXT_LENGTH = 500
MAX_REMINDER_ITEMS = 50
DEFAULT_COMMAND_TTL_MS = 60000
MAX_COMMAND_TTL_MS = 300000
DEFAULT_MAX_ATTEMPTS = 3
MAX_COMMAND_ATTEMPTS = 10
ALLOWED_COMMAND_TYPES = {"avatar_state", "audio_tts", "reminder_sync"}
# Single source of truth = the 9-state avatar vocabulary shared with the web
# frontend (services.avatar_state.AVATAR_STATES / frontend avatar.js). The
# legacy ``offline`` value is no longer produced: backend-unreachable is mapped
# to ``error`` on both the web and device channels. ``homecoming`` / ``blocked``
# are added for the Stage 5 avatar content pipeline.
ALLOWED_AVATAR_STATES = {
    "idle",
    "listening",
    "thinking",
    "speaking",
    "waking",
    "homecoming",
    "sleeping",
    "error",
    "blocked",
}
ALLOWED_EMOTIONS = {"neutral", "friendly", "surprised", "calm", "focused", "happy"}
ALLOWED_ACTIONS = {"idle", "idle_talk", "wake_and_wave", "listen", "confirm", "explain", "wave"}
ALLOWED_AUDIO_MODES = {"mock", "url", "base64"}
ALLOWED_AUDIO_MIME_TYPES = {
    "audio/mpeg",
    "audio/mp3",
    "audio/wav",
    "audio/x-wav",
    "audio/ogg",
    "audio/webm",
}


class DeviceCommandValidationError(ValueError):
    """Raised when a command is unsafe or does not match the device schema."""


class DeviceCapabilityValidationError(ValueError):
    """Raised when a device reports unsupported command capabilities."""


def _optional_positive_int(
    raw_value: Any,
    *,
    field: str,
    default: int,
    minimum: int,
    maximum: int,
) -> int:
    if raw_value is None or raw_value == "":
        return default
    if isinstance(raw_value, bool) or not isinstance(raw_value, int):
        raise DeviceCommandValidationError(f"{field} must be an integer")
    if raw_value < minimum or raw_value > maximum:
        raise DeviceCommandValidationError(f"{field} must be between {minimum} and {maximum}")
    return raw_value


def optional_command_id(raw_value: Any) -> str | None:
    if raw_value is None:
        return None
    if not isinstance(raw_value, str):
        raise DeviceCommandValidationError("command_id must be a string")
    command_id = raw_value.strip()
    if not command_id:
        raise DeviceCommandValidationError("command_id must be a non-empty string")
    if len(command_id) > 160:
        raise DeviceCommandValidationError("command_id exceeds 160 characters")
    return command_id


def validate_execution_options(command: dict[str, Any]) -> dict[str, Any]:
    return {
        "command_id": optional_command_id(command.get("command_id")),
        "ttl_ms": _optional_positive_int(
            command.get("ttl_ms"),
            field="ttl_ms",
            default=DEFAULT_COMMAND_TTL_MS,
            minimum=1,
            maximum=MAX_COMMAND_TTL_MS,
        ),
        "max_attempts": _optional_positive_int(
            command.get("max_attempts"),
            field="max_attempts",
            default=DEFAULT_MAX_ATTEMPTS,
            minimum=1,
            maximum=MAX_COMMAND_ATTEMPTS,
        ),
    }


def validate_device_capabilities(raw_capabilities: Any) -> list[str]:
    if not isinstance(raw_capabilities, list):
        raise DeviceCapabilityValidationError("capabilities must be a list")
    normalized = sorted({str(item).strip() for item in raw_capabilities if str(item).strip()})
    unsupported = [item for item in normalized if item not in ALLOWED_COMMAND_TYPES]
    if unsupported:
        raise DeviceCapabilityValidationError(f"unsupported capabilities: {', '.join(unsupported)}")
    return normalized


def default_device_capabilities() -> list[str]:
    return sorted(ALLOWED_COMMAND_TYPES)


def _payload(command: dict[str, Any]) -> dict[str, Any]:
    payload = command.get("payload", {})
    if not isinstance(payload, dict):
        raise DeviceCommandValidationError("payload must be an object")
    return payload


def _reject_unknown_fields(payload: dict[str, Any], allowed: set[str]) -> None:
    unknown = sorted(set(payload) - allowed)
    if unknown:
        raise DeviceCommandValidationError(f"unsupported payload fields: {', '.join(unknown)}")


def _require_fields(payload: dict[str, Any], fields: tuple[str, ...]) -> None:
    missing = [field for field in fields if field not in payload]
    if missing:
        raise DeviceCommandValidationError(f"missing required payload fields: {', '.join(missing)}")


def _required_string(payload: dict[str, Any], field: str, *, max_length: int = 120) -> str:
    value = payload.get(field)
    if not isinstance(value, str) or not value.strip():
        raise DeviceCommandValidationError(f"{field} must be a non-empty string")
    value = value.strip()
    if len(value) > max_length:
        raise DeviceCommandValidationError(f"{field} exceeds {max_length} characters")
    return value


def _optional_string_or_null(payload: dict[str, Any], field: str, *, max_length: int = 4000) -> str | None:
    value = payload.get(field)
    if value is None:
        return None
    if not isinstance(value, str):
        raise DeviceCommandValidationError(f"{field} must be a string or null")
    value = value.strip()
    if not value:
        return None
    if len(value) > max_length:
        raise DeviceCommandValidationError(f"{field} exceeds {max_length} characters")
    return value


def _optional_duration_ms(payload: dict[str, Any]) -> int | None:
    value = payload.get("duration_ms")
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise DeviceCommandValidationError("duration_ms must be an integer or null")
    if value < 0 or value > 300000:
        raise DeviceCommandValidationError("duration_ms must be between 0 and 300000")
    return value


def _enum(value: str, field: str, allowed: set[str]) -> str:
    if value not in allowed:
        raise DeviceCommandValidationError(f"{field} is not allowed: {value}")
    return value


def _validate_avatar_state(payload: dict[str, Any]) -> dict[str, Any]:
    allowed = {"state", "emotion", "action", "asset"}
    _reject_unknown_fields(payload, allowed)
    _require_fields(payload, ("state", "emotion", "action"))

    state = _enum(_required_string(payload, "state"), "state", ALLOWED_AVATAR_STATES)
    emotion = _enum(_required_string(payload, "emotion"), "emotion", ALLOWED_EMOTIONS)
    action = _enum(_required_string(payload, "action"), "action", ALLOWED_ACTIONS)
    asset = _optional_string_or_null(payload, "asset", max_length=120)

    normalized = {"state": state, "emotion": emotion, "action": action}
    if asset is not None:
        normalized["asset"] = asset
    return normalized


def _validate_audio_tts(payload: dict[str, Any]) -> dict[str, Any]:
    allowed = {
        "text",
        "voice",
        "mode",
        "provider",
        "audio_url",
        "audio_base64",
        "mime_type",
        "duration_ms",
    }
    _reject_unknown_fields(payload, allowed)
    _require_fields(payload, ("text", "voice", "mode", "provider"))

    text = _required_string(payload, "text", max_length=MAX_TTS_TEXT_LENGTH)
    voice = _required_string(payload, "voice", max_length=80)
    mode = _enum(_required_string(payload, "mode", max_length=40), "mode", ALLOWED_AUDIO_MODES)
    provider = _required_string(payload, "provider", max_length=80)
    audio_url = _optional_string_or_null(payload, "audio_url", max_length=2000)
    audio_base64 = _optional_string_or_null(payload, "audio_base64", max_length=200000)
    mime_type = _optional_string_or_null(payload, "mime_type", max_length=80)
    if mime_type is not None:
        _enum(mime_type, "mime_type", ALLOWED_AUDIO_MIME_TYPES)
    duration_ms = _optional_duration_ms(payload)

    return {
        "text": text,
        "voice": voice,
        "mode": mode,
        "provider": provider,
        "audio_url": audio_url,
        "audio_base64": audio_base64,
        "mime_type": mime_type,
        "duration_ms": duration_ms,
    }


def _validate_reminder_item(item: Any, index: int) -> dict[str, str]:
    if not isinstance(item, dict):
        raise DeviceCommandValidationError(f"reminder item {index} must be an object")
    allowed = {"id", "time", "text"}
    _reject_unknown_fields(item, allowed)
    _require_fields(item, ("id", "time", "text"))
    return {
        "id": _required_string(item, "id", max_length=120),
        "time": _required_string(item, "time", max_length=120),
        "text": _required_string(item, "text", max_length=240),
    }


def _validate_reminder_sync(payload: dict[str, Any]) -> dict[str, Any]:
    _reject_unknown_fields(payload, {"items"})
    _require_fields(payload, ("items",))
    items = payload.get("items")
    if not isinstance(items, list):
        raise DeviceCommandValidationError("items must be a list")
    if len(items) > MAX_REMINDER_ITEMS:
        raise DeviceCommandValidationError(f"items exceeds {MAX_REMINDER_ITEMS}")
    return {"items": [_validate_reminder_item(item, index) for index, item in enumerate(items)]}


def validate_device_command(command: dict[str, Any]) -> dict[str, Any]:
    command_type = str(command.get("type", "")).strip()
    if not command_type:
        raise DeviceCommandValidationError("type is required")
    if command_type not in ALLOWED_COMMAND_TYPES:
        raise DeviceCommandValidationError(f"unsupported command type: {command_type}")

    payload = _payload(command)
    if command_type == "avatar_state":
        normalized_payload = _validate_avatar_state(payload)
    elif command_type == "audio_tts":
        normalized_payload = _validate_audio_tts(payload)
    else:
        normalized_payload = _validate_reminder_sync(payload)

    return {"type": command_type, "payload": normalized_payload}


def filter_supported_device_commands(
    commands: list[dict[str, Any]],
    capabilities: list[str],
) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    supported_types = set(validate_device_capabilities(capabilities))
    supported: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []
    for command in commands:
        validated = validate_device_command(command)
        command_type = validated["type"]
        if command_type in supported_types:
            supported.append(validated)
        else:
            skipped.append(
                {
                    "type": command_type,
                    "reason": "unsupported_by_device",
                }
            )
    return supported, skipped


def ack_timeout_ms() -> int:
    """Return the configured ack-timeout window (ms) for device commands.

    Config driven via ``AI_COMPANION_DEVICE_ACK_TIMEOUT_MS`` (default
    ``DEFAULT_ACK_TIMEOUT_MS``); clamped to ``[1, MAX_ACK_TIMEOUT_MS]``.
    """
    raw = os.environ.get("AI_COMPANION_DEVICE_ACK_TIMEOUT_MS")
    if raw is None or str(raw).strip() == "":
        return DEFAULT_ACK_TIMEOUT_MS
    try:
        value = int(str(raw).strip())
    except ValueError:
        return DEFAULT_ACK_TIMEOUT_MS
    if value <= 0:
        return DEFAULT_ACK_TIMEOUT_MS
    return min(value, MAX_ACK_TIMEOUT_MS)


def nack_device_commands(
    state: dict[str, Any],
    body: dict[str, Any],
) -> tuple[int, dict[str, Any]]:
    """Remove explicitly-nacked commands (device reported failure).

    Mirrors :func:`ack_device_commands` but records a ``nack`` drop and a
    curated ``command.nack`` device-communication event so the failure is
    visible in ``/diagnostics``. Nacked commands are NOT replayed and
    count toward ``commands_failed`` (``run_once`` semantics).

    Returns ``(HTTP status, response dict)`` so the server endpoint can
    forward it directly.
    """
    raw_command_ids = body.get("command_ids")
    if not isinstance(raw_command_ids, list):
        return 400, {"error": "command_ids is required"}
    command_ids = [str(command_id).strip() for command_id in raw_command_ids if str(command_id).strip()]
    if not command_ids:
        return 400, {"error": "command_ids is required"}

    pending = list(state.get("deviceCommands", []))
    pending_by_id = {
        command.get("command_id"): command
        for command in pending
        if isinstance(command, dict) and command.get("command_id")
    }

    nacked: list[dict[str, Any]] = []
    missing: list[str] = []
    rejected: list[dict[str, str]] = []
    for command_id in command_ids:
        command = pending_by_id.get(command_id)
        if command is None:
            missing.append(command_id)
            continue
        command_device_id = str(command.get("device_id", "unknown")).strip() or "unknown"
        if command_device_id != (str(body.get("device_id", "unknown")).strip() or "unknown"):
            rejected.append(
                {
                    "command_id": command_id,
                    "reason": "device_mismatch",
                    "device_id": command_device_id,
                }
            )
            continue
        nacked.append(command)

    nacked_ids = {command.get("command_id") for command in nacked}
    state["deviceCommands"] = [
        command for command in pending if command.get("command_id") not in nacked_ids
    ]
    drop_records: list[dict[str, Any]] = []
    for command in nacked:
        drop_records.append(
            {
                "time": utc_now(),
                "command_id": command.get("command_id"),
                "device_id": command.get("device_id"),
                "type": command.get("type"),
                "reason": "nack",
            }
        )
        record_device_event(
            state,
            "command.nack",
            reason="nack",
            device_id=command.get("device_id"),
        )
    if drop_records:
        state["deviceCommandDrops"] = [
            *drop_records,
            *state.get("deviceCommandDrops", []),
        ][:100]
    return 200, {
        "schema_version": "device.commands.nack.v1",
        "nacked": nacked,
        "missing": missing,
        "rejected": rejected,
        "pending_count": len(state.get("deviceCommands", [])),
        "nack": {
            "time": utc_now(),
            "device_id": str(body.get("device_id", "unknown")).strip() or "unknown",
            "command_ids": [command["command_id"] for command in nacked],
            "missing": missing,
            "rejected": rejected,
        },
    }
