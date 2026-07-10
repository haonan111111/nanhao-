# -*- coding: utf-8 -*-
"""Mock TTS provider used before real audio synthesis is connected."""

from __future__ import annotations

from typing import Any

from .base import normalize_tts_result


class MockTTSProvider:
    name = "mock_tts"

    def synthesize(
        self,
        *,
        text: str,
        voice: str,
        emotion: str,
    ) -> dict[str, Any]:
        # Approximate duration for UI and hardware scheduling tests.
        duration_ms = max(600, min(8000, len(text) * 180))
        return normalize_tts_result(
            {
                "mode": "mock",
                "text": text,
                "voice": voice or "default",
                "emotion": emotion,
                "audio_url": None,
                "audio_base64": None,
                "mime_type": None,
                "duration_ms": duration_ms,
                "provider": self.name,
            }
        )
