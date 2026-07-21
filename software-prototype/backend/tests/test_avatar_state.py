# -*- coding: utf-8 -*-
"""Unit tests for the avatar state vocabulary (Stage 5, sellable).

Covers the single source of truth for the avatar pipeline: the 9-state
vocabulary, the authoritative avatar block builder, the Stage 4 error -> avatar
mapping (no new error codes), and the placeholder render-mode disclosure.
"""

from __future__ import annotations

import unittest

from services.avatar_state import (
    AVATAR_RENDER_MODE,
    AVATAR_STATES,
    build_avatar_error,
    build_avatar_state,
    is_valid_avatar_state,
    map_error_to_avatar,
)


class AvatarStateVocabTests(unittest.TestCase):
    def test_nine_states_present(self) -> None:
        expected = {
            "idle",
            "listening",
            "thinking",
            "speaking",
            "waking",
            "homecoming",
            "sleeping",
            "error",
            "blocked",
        }
        self.assertEqual(expected, set(AVATAR_STATES))

    def test_render_mode_is_placeholder_deferred(self) -> None:
        # Honest disclosure that the real 3D renderer is deferred (Decision Rule).
        self.assertEqual("placeholder(deferred)", AVATAR_RENDER_MODE)

    def test_build_avatar_state_shape(self) -> None:
        block = build_avatar_state("speaking", "friendly", "idle_talk")
        self.assertEqual({"state", "emotion", "action", "reason"}, set(block.keys()))
        self.assertEqual("speaking", block["state"])
        self.assertEqual("friendly", block["emotion"])
        self.assertEqual("idle_talk", block["action"])
        self.assertIsNone(block["reason"])

    def test_build_avatar_state_defaults(self) -> None:
        block = build_avatar_state("waking", "", "")
        self.assertEqual("friendly", block["emotion"])
        self.assertEqual("idle_talk", block["action"])

    def test_build_avatar_state_invalid_state_falls_back_to_speaking(self) -> None:
        block = build_avatar_state("bogus", "friendly", "idle_talk")
        self.assertEqual("speaking", block["state"])

    def test_build_avatar_state_reason_passthrough(self) -> None:
        block = build_avatar_state("error", "neutral", "idle_talk", reason="x")
        self.assertEqual("x", block["reason"])

    def test_map_error_to_avatar_503_error(self) -> None:
        for err in ("provider_not_ready", "circuit_open", "provider_request_failed"):
            out = map_error_to_avatar(err, "llm")
            self.assertEqual("error", out["state"])
            self.assertIn("AI 暂不可用", out["reason"])

    def test_map_error_to_avatar_429_error(self) -> None:
        self.assertEqual("error", map_error_to_avatar("rate_limited")["state"])
        self.assertEqual("error", map_error_to_avatar("budget_exceeded")["state"])

    def test_map_error_to_avatar_blocked(self) -> None:
        self.assertEqual("blocked", map_error_to_avatar("content_safety_violation")["state"])
        self.assertEqual("blocked", map_error_to_avatar("clinical_boundary_violation")["state"])
        self.assertEqual("blocked", map_error_to_avatar("age_consent_required")["state"])

    def test_map_error_to_avatar_neutral_captions(self) -> None:
        self.assertEqual("请求太频繁，请稍后再试", map_error_to_avatar("rate_limited")["reason"])
        self.assertEqual("额度已用尽，请稍后再试", map_error_to_avatar("budget_exceeded")["reason"])
        self.assertEqual(
            "这条内容我需要先确认一下边界",
            map_error_to_avatar("content_safety_violation")["reason"],
        )
        self.assertEqual(
            "这个话题我需要先停一下",
            map_error_to_avatar("clinical_boundary_violation")["reason"],
        )
        self.assertEqual(
            "这个模式需要先完成成年同意",
            map_error_to_avatar("age_consent_required")["reason"],
        )

    def test_map_error_to_avatar_unknown_error_defaults(self) -> None:
        out = map_error_to_avatar("something_unknown")
        self.assertEqual("error", out["state"])
        self.assertEqual("服务暂时不可用，请稍后", out["reason"])

    def test_build_avatar_error_includes_friendly_reason(self) -> None:
        out = build_avatar_error("circuit_open", "llm", "boom")
        self.assertEqual("error", out["state"])
        self.assertEqual("circuit_open", out["error"])
        self.assertEqual("llm", out["kind"])
        self.assertEqual("boom", out["message"])
        self.assertIn("AI 暂不可用", out["reason"])
        # emotion/action are not meaningful on an error block.
        self.assertIsNone(out["emotion"])
        self.assertIsNone(out["action"])

    def test_is_valid_avatar_state(self) -> None:
        self.assertTrue(is_valid_avatar_state("speaking"))
        self.assertFalse(is_valid_avatar_state("bogus"))
        self.assertFalse(is_valid_avatar_state(None))
        self.assertFalse(is_valid_avatar_state(42))


if __name__ == "__main__":
    unittest.main()
