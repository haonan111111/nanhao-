# -*- coding: utf-8 -*-
"""Tests for provider disclosure completeness (P0-5)."""

from __future__ import annotations

import unittest

from services.policy_version import POLICY_VERSION
from services.provider_status import build_provider_status


def _env(**overrides: str) -> dict[str, str]:
    env = {
        "AI_COMPANION_LLM_PROVIDER": "mock",
        "AI_COMPANION_ASR_PROVIDER": "mock",
        "AI_COMPANION_TTS_PROVIDER": "mock",
    }
    env.update(overrides)
    return env


class ProviderDisclosureTests(unittest.TestCase):
    def test_mock_provider_is_disclosure_complete_but_not_real_ai(self) -> None:
        status = build_provider_status(env=_env())
        llm = status["providers"]["llm"]
        self.assertTrue(llm["is_mock"])
        self.assertTrue(llm["disclosure_complete"])
        self.assertFalse(llm["can_claim_real_ai"])
        self.assertFalse(status["can_claim_real_ai"])

    def test_doubao_ready_with_vendor_and_version_can_claim_real_ai(self) -> None:
        env = _env(
            AI_COMPANION_LLM_PROVIDER="doubao",
            AI_COMPANION_DOUBAO_API_BASE="https://example.invalid/v1",
            AI_COMPANION_DOUBAO_API_KEY="secret",
            AI_COMPANION_DOUBAO_MODEL="doubao-seed-1",
            # vendor env absent -> defaults to "Volcengine Doubao"
        )
        status = build_provider_status(env=env)
        llm = status["providers"]["llm"]
        self.assertEqual("ready", llm["status"])
        self.assertEqual("Volcengine Doubao", llm["vendor"])
        self.assertEqual("doubao-seed-1", llm["version"])
        self.assertTrue(llm["disclosure_complete"])
        self.assertTrue(llm["can_claim_real_ai"])

    def test_doubao_missing_vendor_blocks_real_ai_claim(self) -> None:
        env = _env(
            AI_COMPANION_LLM_PROVIDER="doubao",
            AI_COMPANION_DOUBAO_API_BASE="https://example.invalid/v1",
            AI_COMPANION_DOUBAO_API_KEY="secret",
            AI_COMPANION_DOUBAO_MODEL="doubao-seed-1",
            AI_COMPANION_DOUBAO_VENDOR="",  # explicitly empty -> incomplete
        )
        status = build_provider_status(env=env)
        llm = status["providers"]["llm"]
        self.assertEqual("ready", llm["status"])
        self.assertIsNone(llm["vendor"])
        self.assertFalse(llm["disclosure_complete"])
        self.assertFalse(llm["can_claim_real_ai"])

    def test_mock_provider_status_field_shape_unchanged(self) -> None:
        # The flat provider readiness shape must keep the keys the existing
        # policy test relies on.
        status = build_provider_status(env=_env())
        llm = status["providers"]["llm"]
        for key in ("selected", "status", "is_mock", "missing_config", "can_claim_real_ai"):
            self.assertIn(key, llm)


if __name__ == "__main__":
    unittest.main()
