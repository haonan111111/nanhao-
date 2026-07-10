# -*- coding: utf-8 -*-
"""Provider interface for dialogue generation."""

from __future__ import annotations

from typing import Any, Protocol


REQUIRED_REPLY_FIELDS = ("text", "tts_text", "display_text", "intent", "emotion", "action")


class LLMProvider(Protocol):
    name: str

    def generate(
        self,
        *,
        text: str,
        nickname: str,
        persona: str,
        summary_memory: list[str],
    ) -> dict[str, Any]:
        """Return a normalized reply dict for the session protocol."""


class ProviderContractError(ValueError):
    """Raised when a real provider response does not match the device contract."""


def validate_reply_contract(reply: dict[str, Any], *, provider_name: str) -> dict[str, str]:
    missing = [field for field in REQUIRED_REPLY_FIELDS if field not in reply]
    if missing:
        raise ProviderContractError(
            f"{provider_name} response missing required reply fields: {', '.join(missing)}"
        )

    invalid = [
        field
        for field in REQUIRED_REPLY_FIELDS
        if not isinstance(reply[field], str) or not reply[field].strip()
    ]
    if invalid:
        raise ProviderContractError(
            f"{provider_name} response has invalid required reply fields: {', '.join(invalid)}"
        )

    return {field: reply[field].strip() for field in REQUIRED_REPLY_FIELDS}


def normalize_reply(reply: dict[str, Any]) -> dict[str, Any]:
    text = str(reply.get("text", "")).strip() or "我在。"
    return {
        "intent": str(reply.get("intent", "conversation")),
        "emotion": str(reply.get("emotion", "friendly")),
        "action": str(reply.get("action", "idle_talk")),
        "text": text,
        "tts_text": str(reply.get("tts_text", text)),
        "display_text": str(reply.get("display_text", text)),
    }
