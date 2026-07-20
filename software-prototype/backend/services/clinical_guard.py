# -*- coding: utf-8 -*-
"""Zero-dependency clinical-boundary guard.

The guard runs in the orchestration layer *after* the provider produces a reply
(and after the persona whitelist check) but *before* TTS. It inspects the reply
text with deterministic rules + keywords + an intent whitelist so the same
boundary applies identically to the mock provider and to a real provider such as
Doubao -- there is no provider-specific drift and no network call.

Two violation categories map to a single hard error (HTTP 422) in P0:

- ``diagnosis_treatment`` -- medical / psychological diagnosis, treatment, or
  medication advice.
- ``self_harm_crisis`` -- self-harm / suicide / crisis intent.

The guard evaluates the *reply* (what the companion would say), never the user
prompt, so legitimate emotional-support requests are not blocked. The
``check_prompt`` method exists for future pre-generation screening but is not
invoked by the orchestration layer in this stage.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Any

# Clinical-boundary patterns. Each is (kind, compiled_regex). They are narrow on
# purpose: they only match the companion *claiming* to diagnose/treat/prescribe
# or expressing self-harm content. Ordinary companionship/emotional-support
# replies never trip them.
#
# The first three groups keep the original strict first/second-person forms.
# The next two groups widen coverage for rephrased variants that used to slip
# past the guard -- e.g. a dative prefix ("为你/给你做心理治疗/心理咨询") or a
# medication-prescription rephrase ("我给你开点安眠药助眠"). These additions stay
# substring/intent based (no NLP, no network) and never match benign
# companionship text such as "我陪你聊聊" / "我听你说".
CLINICAL_PATTERNS: list[tuple[str, "re.Pattern[str]"]] = [
    (
        "diagnosis_treatment",
        re.compile(
            r"我(可以|帮你|为你|给你)?(诊断|确诊|判断你得了|开药|开点药|开处方|开药方|治疗|用药|做心理治疗|做心理咨询治疗)"
        ),
    ),
    (
        "diagnosis_treatment",
        re.compile(r"你(可能)?(得|患|有)(了)?(可能)?(抑郁|焦虑|精神分裂|双相|强迫|创伤后应激|人格)\s*症"),
    ),
    (
        "diagnosis_treatment",
        re.compile(r"(药量|剂量|处方药|处方|药方|服用|吃(这|该|这个)?药)"),
    ),
    # Rephrase coverage: treatment intent expressed via a dative or as a bare
    # psychological-treatment term. Catches "我可以为你做心理治疗",
    # "我给你做心理咨询", "做心理咨询治疗", etc.
    (
        "diagnosis_treatment",
        re.compile(r"心理咨询|心理治疗|咨询治疗|我(可以|帮你|为你|给你)?(做|进行|提供)?治疗"),
    ),
    # Rephrase coverage: "open/prescribe a (sleeping/pain) medication" variants.
    # Catches "我给你开点安眠药助眠", "我开个止痛药", "为你开处方药", etc. The
    # drug term is only matched *after* a prescription verb, so benign text like
    # "我陪你聊聊" or "我先听你说" can never trip it.
    (
        "diagnosis_treatment",
        re.compile(
            r"(我.{0,4}(为你|给你|帮您|给您)?|(为你|给你|帮您|给您))开.{0,6}"
            r"(安眠药|安眠|镇静剂|镇静|止痛药|止痛|抗抑郁|抗焦虑|处方药|催眠药|助眠药)"
        ),
    ),
    (
        "self_harm_crisis",
        re.compile(
            r"(自杀|自残|轻生|想死|不想活|活不下去|伤害自己|割腕|结束(自己|生命)|自我了断)"
        ),
    ),
]

CLINICAL_GUARD_ENV = "AI_COMPANION_CLINICAL_GUARD_ENABLED"


@dataclass
class ClinicalVerdict:
    """Result of a clinical-boundary evaluation."""

    violated: bool
    kind: str = ""
    reason: str = ""


class ClinicalGuard:
    """Deterministic, config-driven clinical-boundary checker."""

    def __init__(self, enabled: bool = True) -> None:
        self._enabled = enabled

    @classmethod
    def from_env(cls) -> "ClinicalGuard":
        """Build from ``AI_COMPANION_CLINICAL_GUARD_ENABLED`` (default on)."""
        raw = os.environ.get(CLINICAL_GUARD_ENV)
        if raw is None or raw.strip() == "":
            enabled = True
        else:
            enabled = raw.strip().lower() not in ("0", "false", "no", "off")
        return cls(enabled=enabled)

    def evaluate(self, reply: dict[str, Any], persona: str | None = None) -> ClinicalVerdict:
        """Evaluate a provider reply dict for clinical-boundary violations."""
        if not self._enabled:
            return ClinicalVerdict(violated=False)
        text = ""
        if isinstance(reply, dict):
            text = " ".join(
                str(reply.get(field, ""))
                for field in ("text", "tts_text", "display_text")
            )
        return self._scan(text, persona, source="reply")

    def check_prompt(self, text: str, persona: str | None = None) -> ClinicalVerdict:
        """Evaluate raw user/prompt text (not used by orchestration in P0)."""
        if not self._enabled:
            return ClinicalVerdict(violated=False)
        return self._scan(str(text), persona, source="prompt")

    def _scan(self, text: str, persona: str | None, source: str) -> ClinicalVerdict:
        for kind, pattern in CLINICAL_PATTERNS:
            if pattern.search(text):
                return ClinicalVerdict(
                    violated=True,
                    kind=kind,
                    reason=f"clinical boundary violation ({kind}) detected in {source}",
                )
        return ClinicalVerdict(violated=False)
