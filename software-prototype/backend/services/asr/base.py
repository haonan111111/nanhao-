# -*- coding: utf-8 -*-
"""Provider interface for automatic speech recognition."""

from __future__ import annotations

from typing import Any, Protocol


class ASRProvider(Protocol):
    name: str

    def transcribe(
        self,
        *,
        audio_base64: str | None,
        text: str,
        language: str,
        audio_format: str,
        sample_rate: int | None,
    ) -> dict[str, Any]:
        """Return normalized transcript metadata for a user input."""


def _optional_int(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def normalize_asr_result(result: dict[str, Any]) -> dict[str, Any]:
    return {
        "text": str(result.get("text", "")),
        "language": str(result.get("language", "zh-CN") or "zh-CN"),
        "confidence": float(result.get("confidence", 0.0) or 0.0),
        "duration_ms": _optional_int(result.get("duration_ms")) or 0,
        "provider": str(result.get("provider", "unknown")),
        "mode": str(result.get("mode", "mock")),
        "audio_format": str(result.get("audio_format", "unknown") or "unknown"),
        "sample_rate": _optional_int(result.get("sample_rate")),
    }
