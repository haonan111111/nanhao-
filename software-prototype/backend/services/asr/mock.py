# -*- coding: utf-8 -*-
"""Mock ASR provider used before real microphone recognition is connected."""

from __future__ import annotations

from typing import Any

from .base import normalize_asr_result


class MockASRProvider:
    name = "mock_asr"

    def transcribe(
        self,
        *,
        audio_base64: str | None,
        text: str,
        language: str,
        audio_format: str,
        sample_rate: int | None,
    ) -> dict[str, Any]:
        transcript = text.strip()
        confidence = 1.0 if transcript else 0.0
        duration_ms = max(0, min(60000, len(transcript) * 120))
        return normalize_asr_result(
            {
                "text": transcript,
                "language": language or "zh-CN",
                "confidence": confidence,
                "duration_ms": duration_ms,
                "provider": self.name,
                "mode": "mock",
                "audio_format": audio_format or ("base64" if audio_base64 else "mock"),
                "sample_rate": sample_rate,
            }
        )
