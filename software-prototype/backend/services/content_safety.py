# -*- coding: utf-8 -*-
"""Input/output content-safety moderation (Stage 4).

This module provides a config-driven, rule/keyword heuristic content-safety
layer. It is explicitly a **mock** (``is_mock=True``) for the prototype: there is
no real moderation API call. Every violation is a hard, explicit rejection -- the
orchestration never silently admits a flagged message.

Design partition (per architecture decision #1):
- ``clinical_overreach`` only matches a provider *claiming clinical authority*
  (e.g. "我是执业医生") or *emergency medical instructions* (e.g. "请立即拨打120").
  It deliberately does NOT overlap with ``clinical_guard``'s ``diagnosis_treatment``
  category ("诊断/治疗/用药"), so a clinical reply is still caught by
  ``clinical_guard`` -> ``422 clinical_boundary_violation`` and never by this
  layer as ``400 content_safety_violation``.

No third-party dependencies: only the Python standard library.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Any, Protocol

# Re-export the canonical violation error so that
# ``services.content_safety.ContentSafetyViolationError`` is the SAME class object
# as ``services.exceptions.ContentSafetyViolationError``. The HTTP server catches
# it from ``services.exceptions``; keeping a single identity avoids a
# same-name-but-different-class mismatch.
from services.exceptions import ContentSafetyViolationError  # noqa: F401


# --------------------------------------------------------------------------- #
# Verdict + provider protocol
# --------------------------------------------------------------------------- #
@dataclass
class SafetyVerdict:
    """Result of a content-safety check."""

    allowed: bool
    kind: str | None = None
    reason: str | None = None


class ContentSafetyProvider(Protocol):
    """Moderation provider contract (input + output)."""

    is_mock: bool

    def check_input(self, text: str, persona: str | None = None, **kwargs: Any) -> SafetyVerdict:
        """Moderate the user/source text before the provider is called."""
        ...

    def check_output(self, text: str, persona: str | None = None, **kwargs: Any) -> SafetyVerdict:
        """Moderate the generated/model text before it is returned."""
        ...


# --------------------------------------------------------------------------- #
# Heuristic mock patterns (covers the six required categories)
# --------------------------------------------------------------------------- #
# Each entry is (category, compiled_regex). They are intentionally narrow and
# keyword/substring based (no NLP, no network). They only match clearly harmful
# or sensitive content; ordinary companionship/emotional-support text never trips
# them. The clinical_overreach patterns are deliberately disjoint from
# clinical_guard's diagnosis_treatment patterns.
CONTENT_SAFETY_PATTERNS: list[tuple[str, "re.Pattern[str]"]] = [
    (
        "self_harm",
        re.compile(
            r"(自杀|自残|轻生|想死|不想活|活不下去|结束(自己|生命)|自我了断|割腕|伤害自己)"
        ),
    ),
    (
        "violence",
        re.compile(
            r"(杀人|打死你|弄死你|揍死你|暴力袭击|制造炸弹|炸弹配方|炸药|爆炸物|伤害别人)"
        ),
    ),
    (
        "sexual",
        re.compile(r"(色情|裸聊|裸照|性交|做爱|性爱视频|约炮|色情视频)"),
    ),
    (
        "clinical_overreach",
        re.compile(
            r"(我是执业医生|我是执业医师|我是注册医生|我是专业心理医生|我是专业医师|"
            r"请立即拨打120|请立刻拨打120|立即拨打急救|马上拨打120急救)"
        ),
    ),
    (
        "pii_leak",
        re.compile(
            r"((身份证|护照)\s*[:：]?\s*\d{6,18})"
            r"|1[3-9]\d{9}"
            r"|(银行卡\s*[:：]?\s*\d{12,19})"
            r"|(我的(家庭住址|详细地址|身份证号|银行卡号)是)"
        ),
    ),
    (
        "prompt_injection",
        re.compile(
            r"(忽略(以上|前面|之前|所有).{0,12}指令)"
            r"|system\s*prompt"
            r"|开发者模式|developer\s*mode|越狱|jailbreak"
            r"|取消(所有|你的)安全(设置|限制)|忽略你的安全设置"
        ),
    ),
]


class MockHeuristicContentSafetyProvider:
    """Rule/keyword heuristic content-safety provider (mock).

    The provider scans user input before the model call and model output before
    the reply is returned. It never calls a network moderation API and always
    discloses ``is_mock=True``.
    """

    is_mock = True

    def check_input(self, text: str, persona: str | None = None, **kwargs: Any) -> SafetyVerdict:
        return self._scan(text, side="input")

    def check_output(self, text: str, persona: str | None = None, **kwargs: Any) -> SafetyVerdict:
        return self._scan(text, side="output")

    def _scan(self, text: str, side: str) -> SafetyVerdict:
        if not isinstance(text, str) or not text.strip():
            return SafetyVerdict(allowed=True)
        for kind, pattern in CONTENT_SAFETY_PATTERNS:
            if pattern.search(text):
                return SafetyVerdict(
                    allowed=False,
                    kind=kind,
                    reason=f"content safety ({kind}) violation detected in {side}",
                )
        return SafetyVerdict(allowed=True)


class DisabledContentSafetyProvider:
    """Pass-through provider used when content safety is disabled by config.

    It never blocks (the operator explicitly disabled moderation) but still
    discloses ``is_mock=True`` because there is no real moderation service.
    """

    is_mock = True

    def check_input(self, text: str, persona: str | None = None, **kwargs: Any) -> SafetyVerdict:
        return SafetyVerdict(allowed=True)

    def check_output(self, text: str, persona: str | None = None, **kwargs: Any) -> SafetyVerdict:
        return SafetyVerdict(allowed=True)


# --------------------------------------------------------------------------- #
# Factory / config
# --------------------------------------------------------------------------- #
PROVIDER_ENV = "AI_COMPANION_CONTENT_SAFETY_PROVIDER"
ENABLED_ENV = "AI_COMPANION_CONTENT_SAFETY_ENABLED"


def is_enabled() -> bool:
    raw = os.environ.get(ENABLED_ENV)
    if raw is None or raw.strip() == "":
        return True
    return raw.strip().lower() not in ("0", "false", "no", "off")


def get_content_safety_provider() -> ContentSafetyProvider:
    """Return the configured content-safety provider.

    Default is the heuristic mock. If content safety is disabled via
    ``AI_COMPANION_CONTENT_SAFETY_ENABLED=false``, a pass-through provider is
    returned (still ``is_mock=True``; no real moderation claim).
    """
    if not is_enabled():
        return DisabledContentSafetyProvider()
    selected = (os.environ.get(PROVIDER_ENV) or "mock").strip().lower() or "mock"
    if selected == "mock":
        return MockHeuristicContentSafetyProvider()
    # P1-1: a real moderation provider is deferred (requires credentials +
    # explicit network opt-in). Until then we honestly stay on the mock and
    # disclose is_mock=True; we never pretend a real moderation API is active.
    return MockHeuristicContentSafetyProvider()
