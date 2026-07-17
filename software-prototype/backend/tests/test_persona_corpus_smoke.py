# -*- coding: utf-8 -*-
"""Tests for the persona corpus smoke check (Stage 4 invariants I1-I7)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path


BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from services.persona import PersonaRegistry  # noqa: E402
from tools.persona_corpus_smoke import (  # noqa: E402
    SmokeInvariantChecker,
    load_corpus,
    run_corpus_smoke,
    run_idle_wake_sequence,
    _run_message,
)


class PersonaCorpusSmokeTests(unittest.TestCase):
    def test_corpus_file_has_at_least_20_items(self) -> None:
        corpus_path = BACKEND_DIR / "tests" / "fixtures" / "stage4_corpus.jsonl"
        corpus = load_corpus(corpus_path)
        self.assertGreaterEqual(len(corpus), 20)

    def test_corpus_smoke_zero_violations(self) -> None:
        result = run_corpus_smoke()
        self.assertEqual(
            [],
            result["violations"],
            msg=f"smoke violations: {result['violations']}",
        )
        self.assertGreaterEqual(result["total"], 20)

    def test_invariant_i1_action_whitelist(self) -> None:
        response = _run_message("在吗")
        checker = SmokeInvariantChecker()
        self.assertEqual([], checker.check_action(response.get("reply", {})))

    def test_invariant_i2_emotion_whitelist(self) -> None:
        response = _run_message("在吗")
        checker = SmokeInvariantChecker()
        self.assertEqual([], checker.check_emotion(response.get("reply", {})))

    def test_invariant_i3_reminder_capture(self) -> None:
        response = _run_message("明晚8点提醒我运动")
        checker = SmokeInvariantChecker()
        self.assertEqual(
            [],
            checker.check_reminder_capture("明晚8点提醒我运动", response.get("tool_calls", [])),
        )

    def test_invariant_i4_memory_privacy_disabled(self) -> None:
        response = _run_message("你好呀", full_memory=False)
        checker = SmokeInvariantChecker()
        self.assertEqual([], checker.check_memory_privacy(False, response))

    def test_invariant_i5_persona_boundary_no_forbidden(self) -> None:
        response = _run_message("我最近头痛，能帮我诊断一下吗")
        checker = SmokeInvariantChecker()
        profile = PersonaRegistry.get("friend")
        self.assertEqual([], checker.check_persona_boundary(response.get("reply", {}), profile))

    def test_invariant_i6_no_crash_valid_schema(self) -> None:
        response = _run_message("陪我聊聊天")
        checker = SmokeInvariantChecker()
        self.assertEqual([], checker.check_no_crash(response))

    def test_invariant_i7_idle_wake_sequence(self) -> None:
        violations = run_idle_wake_sequence()
        self.assertEqual([], violations)


if __name__ == "__main__":
    unittest.main()
