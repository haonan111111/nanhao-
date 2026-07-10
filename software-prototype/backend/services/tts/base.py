# -*- coding: utf-8 -*-
"""Provider interface for text-to-speech synthesis."""

from __future__ import annotations

from typing import Any, Protocol


class TTSProvider(Protocol):
    name: str

    def synthesize(
        self,
        *,
        text: str,
        voice: str,
        emotion: str,
    ) -> dict[str, Any]:
        """Return normalized audio metadata for a device command."""


def normalize_tts_result(result: dict[str, Any]) -> dict[str, Any]:
    return {
        "mode": str(result.get("mode", "mock")),
        "text": str(result.get("text", "")),
        "voice": str(result.get("voice", "default")),
        "emotion": str(result.get("emotion", "neutral")),
        "audio_url": result.get("audio_url"),
        "audio_base64": result.get("audio_base64"),
        "mime_type": result.get("mime_type"),
        "duration_ms": result.get("duration_ms"),
        "provider": str(result.get("provider", "unknown")),
    }
