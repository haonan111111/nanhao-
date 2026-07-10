# -*- coding: utf-8 -*-
"""Dialogue orchestration for the desktop AI companion prototype.

This module owns the response protocol. Replacing the mock rules with a real
LLM provider should happen here, not in the HTTP server.
"""

from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone
from itertools import count
from typing import Any

from services.device_commands import (
    filter_supported_device_commands,
    validate_device_command,
    validate_execution_options,
)
from services.providers import get_llm_provider
from services.providers.mock import MockLLMProvider
from services.tts import get_tts_provider
from services.tts.mock import MockTTSProvider


SCHEMA_VERSION = "session.message.v1"
_REQUEST_COUNTER = count()


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def utc_after_ms(ttl_ms: int) -> str:
    return (datetime.now(timezone.utc) + timedelta(milliseconds=ttl_ms)).isoformat()


def make_request_id(prefix: str = "msg") -> str:
    return f"{prefix}-{time.time_ns()}-{next(_REQUEST_COUNTER)}"


def maybe_capture_reminder(text: str) -> dict[str, str] | None:
    import re

    if not re.search(r"提醒|闹钟|待办", text):
        return None
    match = re.search(r"(今天|明天|今晚|明晚|周末|[0-9]{1,2}\s*点)", text)
    time_text = match.group(0) if match else "待确认时间"
    clean_text = re.sub(r"提醒我|提醒|闹钟|待办", "", text).strip() or text
    return {"id": make_request_id("rem"), "time": time_text, "text": clean_text}


def maybe_update_memory(state: dict[str, Any], text: str) -> str | None:
    import re

    if not re.search(r"喜欢|记住|我叫|以后|偏好", text):
        return None
    memory = f"用户确认信息：{text}"
    state["summaryMemory"] = [memory, *state.get("summaryMemory", [])][:8]
    return memory


def build_safety(persona: str) -> dict[str, Any]:
    notes: list[str] = []
    if persona == "intimate":
        notes.append("adult_opt_in_required")
    return {
        "mode": persona,
        "level": "normal",
        "notes": notes,
    }


def build_device_commands(
    reply: dict[str, Any],
    reminders: list[dict[str, Any]],
    audio: dict[str, Any],
) -> list[dict[str, Any]]:
    commands: list[dict[str, Any]] = [
        {
            "type": "avatar_state",
            "payload": {
                "state": "speaking",
                "emotion": reply["emotion"],
                "action": reply["action"],
            },
        },
        {
            "type": "audio_tts",
            "payload": {
                "text": reply["tts_text"],
                "voice": audio.get("voice", "default"),
                "mode": audio.get("mode", "mock"),
                "provider": audio.get("provider", "unknown"),
                "audio_url": audio.get("audio_url"),
                "audio_base64": audio.get("audio_base64"),
                "mime_type": audio.get("mime_type"),
                "duration_ms": audio.get("duration_ms"),
            },
        },
    ]
    if reminders:
        commands.append(
            {
                "type": "reminder_sync",
                "payload": {"items": reminders},
            }
        )
    return commands


def queue_device_commands(
    state: dict[str, Any],
    request_id: str,
    commands: list[dict[str, Any]],
    *,
    device_id: str,
    capabilities: list[str],
) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    supported_commands, skipped_commands = filter_supported_device_commands(commands, capabilities)
    queued: list[dict[str, Any]] = []
    for index, command in enumerate(supported_commands, start=1):
        validated = validate_device_command(command)
        execution = validate_execution_options(command)
        ttl_ms = execution["ttl_ms"]
        validated["command_id"] = execution["command_id"] or f"{request_id}-cmd-{index}"
        queued.append(
            {
                "time": utc_now(),
                "request_id": request_id,
                "device_id": device_id,
                "ttl_ms": ttl_ms,
                "expires_at": utc_after_ms(ttl_ms),
                "attempt_count": 0,
                "max_attempts": execution["max_attempts"],
                "last_delivered_at": None,
                **validated,
            }
        )
    state["deviceCommands"] = [*queued, *state.get("deviceCommands", [])][:100]
    return queued, skipped_commands


def build_session_response(
    *,
    request_id: str,
    reply: dict[str, Any],
    persona: str,
    provider_name: str,
    fallback_error: str | None,
    tts_provider_name: str,
    tts_fallback_error: str | None,
    memory_ops: list[dict[str, Any]],
    tool_calls: list[dict[str, Any]],
    device_commands: list[dict[str, Any]],
    skipped_device_commands: list[dict[str, Any]],
    device: dict[str, Any],
    state: dict[str, Any],
) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "request_id": request_id,
        "reply": {
            "text": reply["text"],
            "tts_text": reply["tts_text"],
            "display_text": reply["display_text"],
            "intent": reply["intent"],
            "emotion": reply["emotion"],
            "action": reply["action"],
            "safety": build_safety(persona),
        },
        "memory_ops": memory_ops,
        "tool_calls": tool_calls,
        "device_commands": device_commands,
        "skipped_device_commands": skipped_device_commands,
        "device": device,
        "state": {
            "summary_memory": state.get("summaryMemory", []),
            "full_history_enabled": bool(state.get("fullHistoryEnabled", False)),
            "full_history_count": len(state.get("fullHistory", [])),
            "reminders": state.get("reminders", []),
        },
        "debug": {
            "source": provider_name,
            "fallback_error": fallback_error,
            "tts_source": tts_provider_name,
            "tts_fallback_error": tts_fallback_error,
            "created_at": utc_now(),
        },
    }


def handle_session_message(
    state: dict[str, Any],
    *,
    text: str,
    nickname: str,
    persona: str,
    full_memory: bool,
    device_id: str,
    device_capabilities: list[str],
) -> dict[str, Any]:
    request_id = make_request_id()
    provider = get_llm_provider()
    fallback_error: str | None = None
    try:
        reply = provider.generate(
            text=text,
            nickname=nickname,
            persona=persona,
            summary_memory=list(state.get("summaryMemory", [])),
        )
    except Exception as exc:  # Keep mock prototype resilient without hiding real provider failures.
        if provider.name != "mock":
            raise
        fallback_error = f"{type(exc).__name__}: {exc}"
        provider = MockLLMProvider()
        reply = provider.generate(
            text=text,
            nickname=nickname,
            persona=persona,
            summary_memory=list(state.get("summaryMemory", [])),
        )
    tts_provider = get_tts_provider()
    tts_fallback_error: str | None = None
    try:
        audio = tts_provider.synthesize(
            text=reply["tts_text"],
            voice="default",
            emotion=reply["emotion"],
        )
    except Exception as exc:
        if tts_provider.name != "mock":
            raise
        tts_fallback_error = f"{type(exc).__name__}: {exc}"
        tts_provider = MockTTSProvider()
        audio = tts_provider.synthesize(
            text=reply["tts_text"],
            voice="default",
            emotion=reply["emotion"],
        )
    memory_ops: list[dict[str, Any]] = []
    tool_calls: list[dict[str, Any]] = []

    reminder = maybe_capture_reminder(text)
    if reminder:
        state["reminders"] = [reminder, *state.get("reminders", [])][:50]
        tool_calls.append(
            {
                "type": "reminder.create",
                "status": "created",
                "payload": reminder,
            }
        )

    memory_update = maybe_update_memory(state, text)
    if memory_update:
        memory_ops.append(
            {
                "op": "append_summary",
                "status": "applied",
                "scope": "user_confirmed",
                "text": memory_update,
            }
        )

    state["fullHistoryEnabled"] = full_memory
    if full_memory:
        state["fullHistory"] = [
            {
                "time": utc_now(),
                "request_id": request_id,
                "user": text,
                "ai": reply["text"],
                "intent": reply["intent"],
                "emotion": reply["emotion"],
            },
            *state.get("fullHistory", []),
        ][:200]
        memory_ops.append(
            {
                "op": "write_full_history",
                "status": "applied",
                "scope": "user_enabled",
            }
        )
    else:
        memory_ops.append(
            {
                "op": "write_full_history",
                "status": "skipped",
                "scope": "disabled",
            }
        )

    candidate_device_commands = build_device_commands(reply, state.get("reminders", []), audio)
    device_commands, skipped_device_commands = queue_device_commands(
        state,
        request_id,
        candidate_device_commands,
        device_id=device_id,
        capabilities=device_capabilities,
    )

    return build_session_response(
        request_id=request_id,
        reply=reply,
        persona=persona,
        provider_name=provider.name,
        fallback_error=fallback_error,
        tts_provider_name=tts_provider.name,
        tts_fallback_error=tts_fallback_error,
        memory_ops=memory_ops,
        tool_calls=tool_calls,
        device_commands=device_commands,
        skipped_device_commands=skipped_device_commands,
        device={"id": device_id, "capabilities": device_capabilities},
        state=state,
    )
