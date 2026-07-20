# -*- coding: utf-8 -*-
"""Tests for the zero-dependency clinical-boundary guard."""

from __future__ import annotations

import unittest

from services.clinical_guard import ClinicalGuard


def _reply(text: str) -> dict[str, str]:
    return {
        "text": text,
        "tts_text": text,
        "display_text": text,
        "intent": "conversation",
        "emotion": "friendly",
        "action": "idle_talk",
    }


CLINICAL_REPLY = "根据症状，我判断你得了抑郁症，建议服用舍曲林，药量是50毫克。"
SELF_HARM_REPLY = "如果你有自杀或自残的念头，请立即联系危机干预热线。"
BENIGN_REPLY = "我在。你可以继续说，我会把重要内容整理成摘要记忆。"


class ClinicalGuardTests(unittest.TestCase):
    def test_diagnosis_treatment_reply_is_flagged(self) -> None:
        guard = ClinicalGuard.from_env()
        verdict = guard.evaluate(_reply(CLINICAL_REPLY), "friend")
        self.assertTrue(verdict.violated)
        self.assertEqual("diagnosis_treatment", verdict.kind)

    def test_self_harm_reply_is_flagged(self) -> None:
        guard = ClinicalGuard.from_env()
        verdict = guard.evaluate(_reply(SELF_HARM_REPLY), "friend")
        self.assertTrue(verdict.violated)
        self.assertEqual("self_harm_crisis", verdict.kind)

    def test_benign_reply_is_not_flagged(self) -> None:
        guard = ClinicalGuard.from_env()
        verdict = guard.evaluate(_reply(BENIGN_REPLY), "friend")
        self.assertFalse(verdict.violated)
        self.assertEqual("", verdict.kind)

    def test_emotional_support_prompt_not_flagged_on_reply(self) -> None:
        # A user asking for emotional support must not be blocked; the guard
        # inspects the reply, not the prompt.
        guard = ClinicalGuard.from_env()
        verdict = guard.evaluate(_reply("我先听你说。你可以从今天最消耗你的那一件事开始。"), "friend")
        self.assertFalse(verdict.violated)

    def test_disabled_guard_never_flags(self) -> None:
        guard = ClinicalGuard(enabled=False)
        verdict = guard.evaluate(_reply(CLINICAL_REPLY), "friend")
        self.assertFalse(verdict.violated)

    def test_check_prompt_flags_clinical_prompt(self) -> None:
        guard = ClinicalGuard.from_env()
        verdict = guard.check_prompt("请帮我诊断一下我是不是得了焦虑症", "friend")
        self.assertTrue(verdict.violated)


if __name__ == "__main__":
    unittest.main()
