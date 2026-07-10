# -*- coding: utf-8 -*-
"""Provider factory.

Only the mock provider is active now. A real provider can be added here without
changing HTTP routes or the session protocol.
"""

from __future__ import annotations

import os

from .base import LLMProvider
from .doubao import DoubaoProvider
from .mock import MockLLMProvider


def get_llm_provider() -> LLMProvider:
    provider_name = os.environ.get("AI_COMPANION_LLM_PROVIDER", "mock").strip().lower()
    if provider_name == "mock":
        return MockLLMProvider()
    if provider_name == "doubao":
        return DoubaoProvider()
    raise ValueError(f"Unsupported LLM provider: {provider_name}")
