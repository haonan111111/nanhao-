# -*- coding: utf-8 -*-
"""Token estimation and budget control for the AI service (Stage 4).

:func:`estimate_tokens` heuristically estimates token counts from text (CJK
~chars/1.6; English by word). Real providers that return a ``usage`` field take
precedence, but the mock provider has no such field and falls back to the
heuristic.

:class:`TokenBudgetTracker` maintains a session-level and a daily token budget,
persisted in ``state["aiCostControl"]``. A ``0`` or negative limit means the
budget is explicitly **disabled** (not a silent "unlimited" pass) -- the caller
still sees the limit and may surface it.

No third-party dependencies: only the Python standard library.
"""

from __future__ import annotations

import os
import re
from datetime import datetime, timezone
from typing import Any


CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
WORD_RE = re.compile(r"[A-Za-z0-9]+")

SESSION_LIMIT_ENV = "AI_COMPANION_BUDGET_SESSION_TOKENS"
DAILY_LIMIT_ENV = "AI_COMPANION_BUDGET_DAILY_TOKENS"
DEFAULT_SESSION_LIMIT = 20000
DEFAULT_DAILY_LIMIT = 100000


def estimate_tokens(text: str, usage: dict[str, Any] | None = None) -> int:
    """Estimate the token count of ``text``.

    Args:
        text: the source text. Empty/whitespace -> ``0``.
        usage: optional real-provider usage object with ``prompt_tokens`` (or
            nested ``usage.prompt_tokens``). When present and positive, the real
            value is used instead of the heuristic.

    Returns:
        A non-negative integer token estimate.
    """
    if usage is not None and isinstance(usage, dict):
        prompt_tokens = usage.get("prompt_tokens")
        if not isinstance(prompt_tokens, int):
            nested = usage.get("usage")
            if isinstance(nested, dict):
                prompt_tokens = nested.get("prompt_tokens")
        if isinstance(prompt_tokens, int) and prompt_tokens > 0:
            return prompt_tokens

    if not isinstance(text, str) or not text.strip():
        return 0

    cjk = len(CJK_RE.findall(text))
    rest = CJK_RE.sub("", text)
    words = WORD_RE.findall(rest)
    if cjk == 0 and not words:
        return 0
    return max(0, round(cjk / 1.6)) + max(1, len(words))


class TokenBudgetTracker:
    """Session-level + daily token budget, persisted in ``state``."""

    def _ensure_structure(self, state: dict[str, Any]) -> None:
        if "aiCostControl" not in state or not isinstance(state.get("aiCostControl"), dict):
            state["aiCostControl"] = {}
        cc = state["aiCostControl"]
        now = datetime.now(timezone.utc)
        today = now.date().isoformat()

        if "session" not in cc or not isinstance(cc.get("session"), dict):
            cc["session"] = {"tokens": 0, "created_at": now.isoformat(), "limit": 0}
        if "daily" not in cc or not isinstance(cc.get("daily"), dict):
            cc["daily"] = {"tokens": 0, "day": today, "limit": 0}

        # Reset daily counter on day rollover (and cascade to session).
        daily = cc["daily"]
        if daily.get("day") != today:
            daily["tokens"] = 0
            daily["day"] = today
            session = cc["session"]
            session["tokens"] = 0
            session["created_at"] = now.isoformat()
        else:
            # Session budget resets when its creation day differs from today.
            session = cc["session"]
            created = session.get("created_at")
            created_day = None
            if isinstance(created, str) and created:
                try:
                    created_day = datetime.fromisoformat(created.replace("Z", "+00:00")).date().isoformat()
                except ValueError:
                    created_day = None
            if created_day != today:
                session["tokens"] = 0
                session["created_at"] = now.isoformat()

        # Limits are always sourced from env (config-driven). 0/negative => off.
        cc["session"]["limit"] = self._limit(SESSION_LIMIT_ENV, DEFAULT_SESSION_LIMIT)
        cc["daily"]["limit"] = self._limit(DAILY_LIMIT_ENV, DEFAULT_DAILY_LIMIT)

    @staticmethod
    def _limit(env_name: str, default: int) -> int:
        raw = os.environ.get(env_name)
        if raw is None or raw.strip() == "":
            return default
        try:
            value = int(raw)
        except (TypeError, ValueError):
            return default
        return value  # 0 or negative means "disabled"

    def check_budget(
        self, state: dict[str, Any], in_tokens: int, out_tokens: int = 0
    ) -> tuple[bool, str | None]:
        """Return ``(allowed, budget_kind_or_None)`` before a provider call.

        ``budget_kind`` is ``"session"`` or ``"daily"`` when exceeded; ``None``
        when allowed. A disabled budget (limit <= 0) is always allowed.
        """
        self._ensure_structure(state)
        cc = state["aiCostControl"]
        session_limit = cc["session"]["limit"]
        daily_limit = cc["daily"]["limit"]
        total = max(0, int(in_tokens)) + max(0, int(out_tokens))
        if session_limit > 0 and cc["session"]["tokens"] + total > session_limit:
            return False, "session"
        if daily_limit > 0 and cc["daily"]["tokens"] + total > daily_limit:
            return False, "daily"
        return True, None

    def add_usage(self, state: dict[str, Any], in_tokens: int, out_tokens: int) -> None:
        """Add consumed tokens after a successful provider call."""
        self._ensure_structure(state)
        cc = state["aiCostControl"]
        delta = max(0, int(in_tokens)) + max(0, int(out_tokens))
        cc["session"]["tokens"] += delta
        cc["daily"]["tokens"] += delta

    def get_budget_status(self, state: dict[str, Any]) -> dict[str, Any]:
        """Read-only budget snapshot for ``/ai/status`` / ``/diagnostics``."""
        self._ensure_structure(state)
        cc = state["aiCostControl"]

        def _block(bucket: dict[str, Any]) -> dict[str, Any]:
            limit = bucket["limit"]
            used = bucket["tokens"]
            remaining = None if limit <= 0 else max(0, limit - used)
            return {"used": used, "limit": limit, "remaining": remaining}

        return {
            "session_tokens": _block(cc["session"]),
            "daily_tokens": _block(cc["daily"]),
        }


# Module-level singleton used by the orchestration layer.
budget_tracker = TokenBudgetTracker()
