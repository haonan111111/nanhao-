# -*- coding: utf-8 -*-
"""Unit tests for token estimation and the budget tracker (Stage 4)."""

from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from services.cost_control import TokenBudgetTracker, estimate_tokens


class EstimateTokensUnitTests(unittest.TestCase):
    def test_empty_string_is_zero(self) -> None:
        self.assertEqual(0, estimate_tokens(""))
        self.assertEqual(0, estimate_tokens("   "))

    def test_cjk_estimate(self) -> None:
        # 8 CJK chars -> round(8/1.6)=5 tokens.
        self.assertEqual(5, estimate_tokens("今天天气真不错"))

    def test_english_by_word(self) -> None:
        # 3 English words; no CJK -> 3 tokens.
        self.assertEqual(3, estimate_tokens("hello world foo"))

    def test_mixed_text(self) -> None:
        # 5 CJK (round(5/1.6)=round(3.125)=3) + 1 English word -> 3 + 1 = 4.
        self.assertEqual(4, estimate_tokens("世界你好呀world"))

    def test_real_usage_preferred(self) -> None:
        self.assertEqual(99, estimate_tokens("任意文本", usage={"prompt_tokens": 99}))

    def test_whitespace_only_no_words(self) -> None:
        self.assertEqual(0, estimate_tokens("\n\t "))


class BudgetTrackerUnitTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tracker = TokenBudgetTracker()
        self.state: dict = {"aiCostControl": {}}

    def test_session_exceeded_blocks(self) -> None:
        env = {
            "AI_COMPANION_BUDGET_SESSION_TOKENS": "5",
            "AI_COMPANION_BUDGET_DAILY_TOKENS": "100000",
        }
        with patch.dict(os.environ, env, clear=False):
            allowed, kind = self.tracker.check_budget(self.state, in_tokens=3, out_tokens=0)
            self.assertTrue(allowed)
            self.tracker.add_usage(self.state, 3, 0)
            allowed2, kind2 = self.tracker.check_budget(self.state, in_tokens=3, out_tokens=0)
            self.assertFalse(allowed2)
            self.assertEqual("session", kind2)

    def test_daily_exceeded_blocks(self) -> None:
        env = {
            "AI_COMPANION_BUDGET_SESSION_TOKENS": "100000",
            "AI_COMPANION_BUDGET_DAILY_TOKENS": "4",
        }
        with patch.dict(os.environ, env, clear=False):
            allowed, kind = self.tracker.check_budget(self.state, in_tokens=3, out_tokens=0)
            self.assertTrue(allowed)
            self.tracker.add_usage(self.state, 3, 0)
            allowed2, kind2 = self.tracker.check_budget(self.state, in_tokens=2, out_tokens=0)
            self.assertFalse(allowed2)
            self.assertEqual("daily", kind2)

    def test_zero_limit_disables_budget(self) -> None:
        env = {
            "AI_COMPANION_BUDGET_SESSION_TOKENS": "0",
            "AI_COMPANION_BUDGET_DAILY_TOKENS": "0",
        }
        with patch.dict(os.environ, env, clear=False):
            allowed, kind = self.tracker.check_budget(self.state, in_tokens=100000, out_tokens=0)
            self.assertTrue(allowed)
            self.assertIsNone(kind)
            status = self.tracker.get_budget_status(self.state)
            self.assertEqual(0, status["session_tokens"]["limit"])
            self.assertIsNone(status["session_tokens"]["remaining"])

    def test_negative_limit_disables_budget(self) -> None:
        env = {
            "AI_COMPANION_BUDGET_SESSION_TOKENS": "-1",
            "AI_COMPANION_BUDGET_DAILY_TOKENS": "-1",
        }
        with patch.dict(os.environ, env, clear=False):
            allowed, kind = self.tracker.check_budget(self.state, in_tokens=99999, out_tokens=0)
            self.assertTrue(allowed)

    def test_status_reports_used_and_remaining(self) -> None:
        env = {
            "AI_COMPANION_BUDGET_SESSION_TOKENS": "100",
            "AI_COMPANION_BUDGET_DAILY_TOKENS": "100",
        }
        with patch.dict(os.environ, env, clear=False):
            self.tracker.add_usage(self.state, 30, 0)
            status = self.tracker.get_budget_status(self.state)
            self.assertEqual(30, status["session_tokens"]["used"])
            self.assertEqual(100, status["session_tokens"]["limit"])
            self.assertEqual(70, status["session_tokens"]["remaining"])

    def test_session_resets_on_new_day(self) -> None:
        env = {
            "AI_COMPANION_BUDGET_SESSION_TOKENS": "100",
            "AI_COMPANION_BUDGET_DAILY_TOKENS": "100",
        }
        with patch.dict(os.environ, env, clear=False):
            self.tracker.add_usage(self.state, 80, 0)
            self.assertEqual(80, self.tracker.get_budget_status(self.state)["session_tokens"]["used"])
            # Simulate a new day by backdating the session creation timestamp.
            self.state["aiCostControl"]["session"]["created_at"] = "2000-01-01T00:00:00+00:00"
            self.tracker.check_budget(self.state, in_tokens=1, out_tokens=0)
            self.assertEqual(0, self.tracker.get_budget_status(self.state)["session_tokens"]["used"])


if __name__ == "__main__":
    unittest.main()
