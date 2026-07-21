# -*- coding: utf-8 -*-
"""ASR provider factory."""

from __future__ import annotations

import os

from .base import ASRProvider
from .mock import MockASRProvider


class DeferredASRProvider:
    """Placeholder for a planned real ASR provider (whisper / azure).

    The real implementation is deferred (P1). Its ``name`` is explicitly NOT
    ``"mock"``, and ``transcribe`` raises on every call. This guarantees the
    orchestration surfaces a 503 (same口径 as a real LLM doubao runtime
    failure) and NEVER silently disguises the call as a mock success.
    """

    name = "deferred_asr"
    deferred = True

    def transcribe(
        self,
        *,
        audio_base64: str | None,
        text: str,
        language: str,
        audio_format: str,
        sample_rate: int | None,
    ) -> dict[str, object]:
        raise ValueError(
            "ASR provider is deferred (not implemented); the call is not silently mocked."
        )


def get_asr_provider() -> ASRProvider:
    provider_name = os.environ.get("AI_COMPANION_ASR_PROVIDER", "mock").strip().lower()
    if provider_name == "mock":
        return MockASRProvider()
    # whisper / azure are planned real providers whose implementation is deferred.
    # They must NEVER silently fall back to the mock: calling transcribe raises
    # so the caller surfaces a hard 503 (no disguised success).
    if provider_name in ("whisper", "azure"):
        return DeferredASRProvider()
    raise ValueError(f"Unsupported ASR provider: {provider_name}")
