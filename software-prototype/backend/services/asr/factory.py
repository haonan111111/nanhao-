# -*- coding: utf-8 -*-
"""ASR provider factory."""

from __future__ import annotations

import os

from .base import ASRProvider
from .mock import MockASRProvider


def get_asr_provider() -> ASRProvider:
    provider_name = os.environ.get("AI_COMPANION_ASR_PROVIDER", "mock").strip().lower()
    if provider_name == "mock":
        return MockASRProvider()
    raise ValueError(f"Unsupported ASR provider: {provider_name}")
