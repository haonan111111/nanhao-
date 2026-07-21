# -*- coding: utf-8 -*-
"""Avatar state vocabulary -- single source of truth for the avatar pipeline.

Stage 5 (sellable) addition. This is a pure orchestration-support helper (in the
same spirit as ``rate_limit`` / ``content_safety``) living under ``services/``.
It is consumed by:

- ``dialogue.py`` -- to build the top-level ``avatar`` block in ``/session/*``
  responses and to drive the device ``avatar_state`` command (web and device
  channels stay in lockstep, same vocabulary, same values);
- ``server.py`` -- to disclose the placeholder render mode in ``/diagnostics``
  and (P1-1, zero-risk) to attach a friendly ``avatar`` block to error
  responses.

It does NOT touch ``providers/*``, ``asr/*`` or ``tts/*`` -- those interfaces
stay pure. The 9-state vocabulary below is the single source of truth: the web
frontend (``AvatarStateMachine``) only renders these states and never invents
its own names.
"""

from __future__ import annotations

from typing import Any, Optional

# The 9-state vocabulary shared by the backend (dialogue.py, server.py) and the
# web frontend (AvatarStateMachine). The frontend only renders these and never
# invents its own -- this set is the single source of truth.
AVATAR_STATES: frozenset[str] = frozenset(
    {
        "idle",  # 待机
        "listening",  # 听写中 (ASR active, frontend-derived)
        "thinking",  # 思考中 (LLM generating, frontend-derived)
        "speaking",  # 说话中
        "waking",  # 唤醒过渡
        "homecoming",  # 回家 (special wake)
        "sleeping",  # 休眠
        "error",  # 错误 / 降级
        "blocked",  # 边界拦截
    }
)

# Honest disclosure: the real 3D hologram renderer is deferred (Decision Rule).
# The web avatar is a placeholder. This constant is read by /diagnostics only
# and never pollutes the provider layer.
AVATAR_RENDER_MODE: str = "placeholder(deferred)"

# Neutral, non-technical captions for the main avatar area. Technical detail
# (provider name / error code / missing config) lives only in /diagnostics.
_AVATAR_ERROR_CAPTIONS: dict[str, str] = {
    "provider_not_ready": "服务降级：AI 暂不可用，请稍后",
    "circuit_open": "服务降级：AI 暂不可用，请稍后",
    "provider_request_failed": "服务降级：AI 暂不可用，请稍后",
    "rate_limited": "请求太频繁，请稍后再试",
    "budget_exceeded": "额度已用尽，请稍后再试",
    "content_safety_violation": "这条内容我需要先确认一下边界",
    "clinical_boundary_violation": "这个话题我需要先停一下",
    "age_consent_required": "这个模式需要先完成成年同意",
}

# Errors that map to the ``blocked`` (boundary intercept) visual rather than the
# generic ``error`` (degradation) visual. Reuses Stage 4 error-code semantics
# exactly -- no new codes are introduced.
_BLOCKED_ERRORS: frozenset[str] = frozenset(
    {
        "content_safety_violation",
        "clinical_boundary_violation",
        "age_consent_required",
    }
)


def is_valid_avatar_state(value: Any) -> bool:
    """Return ``True`` iff ``value`` is a known avatar state string."""
    return isinstance(value, str) and value in AVATAR_STATES


def build_avatar_state(
    state: str,
    emotion: str,
    action: str,
    reason: Optional[str] = None,
) -> dict[str, Any]:
    """Construct the authoritative avatar block returned in ``/session/*``.

    The returned dict is the single source of truth shared with the device
    ``avatar_state`` command, so the web and device channels stay in lockstep.
    """
    safe_state = state if is_valid_avatar_state(state) else "speaking"
    return {
        "state": safe_state,
        "emotion": emotion or "friendly",
        "action": action or "idle_talk",
        "reason": reason,
    }


def map_error_to_avatar(error: str, kind: Optional[str] = None) -> dict[str, Any]:
    """Map a Stage 4 error name to an honest avatar state + neutral caption.

    Reuses the Stage 4 error-code semantics exactly (no new codes):
    - 503 provider_not_ready / circuit_open / provider_request_failed -> ``error``
    - 429 rate_limited / budget_exceeded -> ``error``
    - 400 content_safety_violation -> ``blocked``
    - 422 clinical_boundary_violation -> ``blocked``
    - 403 age_consent_required -> ``blocked``
    """
    state = "blocked" if error in _BLOCKED_ERRORS else "error"
    reason = _AVATAR_ERROR_CAPTIONS.get(error, "服务暂时不可用，请稍后")
    return {
        "state": state,
        "reason": reason,
        "error": error,
        "kind": kind,
    }


def build_avatar_error(
    error: str,
    kind: Optional[str] = None,
    message: Optional[str] = None,
) -> dict[str, Any]:
    """P1-1 (zero-risk): build a friendly avatar block for an error response.

    This lets the web channel render honest state without inventing its own
    strings. It ONLY adds a friendly ``reason`` to the existing error payload --
    it does NOT touch ``providers/*``, ``asr/*`` or ``tts/*``.
    """
    mapped = map_error_to_avatar(error, kind)
    return {
        "state": mapped["state"],
        "emotion": None,
        "action": None,
        "reason": mapped["reason"],
        "error": error,
        "kind": kind,
        "message": message,
    }
