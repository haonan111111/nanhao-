# -*- coding: utf-8 -*-
"""Provider interface for dialogue generation."""

from __future__ import annotations

from typing import Any, Protocol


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
