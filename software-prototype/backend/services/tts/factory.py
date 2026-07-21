# -*- coding: utf-8 -*-
"""TTS provider factory."""

from __future__ import annotations

import os

from .base import TTSProvider
from .mock import MockTTSProvider


class DeferredTTSProvider:
    """Placeholder for a planned real TTS provider (whisper / azure).

    The real implementation is deferred (P1). Its ``name`` is explicitly NOT
    ``"mock"``, and ``synthesize`` raises on every call. The orchestration
    therefore surfaces a 503 and NEVER silently disguises the call as a mock.
    """

    name = "deferred_tts"
    deferred = True

    def synthesize(
        self,
        *,
        text: str,
        voice: str,
        emotion: str,
    ) -> dict[str, object]:
        raise ValueError(
            "TTS provider is deferred (not implemented); the call is not silently mocked."
        )


def get_tts_provider() -> TTSProvider:
    provider_name = os.environ.get("AI_COMPANION_TTS_PROVIDER", "mock").strip().lower()
    if provider_name == "mock":
        return MockTTSProvider()
    # whisper / azure are planned real providers whose implementation is deferred.
    # They must NEVER silently fall back to the mock: calling synthesize raises
    # so the caller surfaces a hard 503 (no disguised success).
    if provider_name in ("whisper", "azure"):
        return DeferredTTSProvider()
    raise ValueError(f"Unsupported TTS provider: {provider_name}")
