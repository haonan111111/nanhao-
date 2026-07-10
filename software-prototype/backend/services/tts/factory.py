# -*- coding: utf-8 -*-
"""TTS provider factory."""

from __future__ import annotations

import os

from .base import TTSProvider
from .mock import MockTTSProvider


def get_tts_provider() -> TTSProvider:
    provider_name = os.environ.get("AI_COMPANION_TTS_PROVIDER", "mock").strip().lower()
    if provider_name == "mock":
        return MockTTSProvider()
    raise ValueError(f"Unsupported TTS provider: {provider_name}")
