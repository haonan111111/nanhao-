# -*- coding: utf-8 -*-
"""Rate limiting for the AI service (Stage 4).

Two algorithms are provided:
- :class:`TokenBucket` (P0 default): a counter refilled at a fixed rate using
  monotonic time, suitable for bursts.
- :class:`SlidingWindow` (P1-3 switchable): counts hits within a rolling window.

A single :class:`RateLimiter` registers one bucket per ``(kind, scope)`` and is
configured by ``AI_COMPANION_RATE_LIMIT_*`` env vars. Exhausting a bucket yields
``(allowed=False, ...)``; the orchestration layer turns that into a hard
``RateLimitExceededError`` (HTTP 429) -- there is no silent admission.

No third-party dependencies: only the Python standard library.
"""

from __future__ import annotations

import os
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return default
    if value < 0:
        return default
    return value


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return default
    if value < 0:
        return default
    return value


class TokenBucket:
    """Token bucket with monotonic refill."""

    def __init__(self, capacity: int, refill_per_sec: float) -> None:
        # A capacity of 0 is intentional: it models a disabled/blocked limiter
        # that rejects every acquire (used by tests and by an explicit
        # ``..._CAPACITY=0`` config). We therefore allow 0 (not forced to 1).
        self.capacity = float(max(0, int(capacity)))
        self.refill_per_sec = float(refill_per_sec)
        self.tokens = float(self.capacity)
        self.last_refill = time.monotonic()

    def _refill(self, now: float) -> None:
        if now > self.last_refill:
            elapsed = now - self.last_refill
            self.tokens = min(self.capacity, self.tokens + elapsed * self.refill_per_sec)
            self.last_refill = now

    def try_acquire(self, n: int = 1, now: float | None = None) -> bool:
        now = time.monotonic() if now is None else now
        self._refill(now)
        if self.tokens >= n:
            self.tokens -= n
            return True
        return False

    def remaining(self, now: float | None = None) -> float:
        now = time.monotonic() if now is None else now
        self._refill(now)
        return self.tokens

    def reset_at_ms(self, now: float | None = None) -> str | None:
        """ISO-8601 UTC time when at least one token becomes available."""
        now = time.monotonic() if now is None else now
        self._refill(now)
        if self.tokens >= 1:
            return None
        if self.refill_per_sec <= 0:
            # Never refills: caller should treat as a long backoff.
            return None
        deficit = 1 - self.tokens
        secs = deficit / self.refill_per_sec
        return (datetime.now(timezone.utc) + timedelta(seconds=secs)).isoformat()


class SlidingWindow:
    """Sliding-window counter over a fixed window in milliseconds."""

    def __init__(self, capacity: int, window_ms: int) -> None:
        self.capacity = max(1, int(capacity))
        self.window_ms = max(1, int(window_ms))
        self.hits: list[float] = []

    def _evict(self, now_ms: float) -> None:
        cutoff = now_ms - self.window_ms
        self.hits = [t for t in self.hits if t > cutoff]

    def try_acquire(self, n: int = 1, now: float | None = None) -> bool:
        now_ms = (time.monotonic() if now is None else now) * 1000.0
        self._evict(now_ms)
        if len(self.hits) + n <= self.capacity:
            for _ in range(n):
                self.hits.append(now_ms)
            return True
        return False

    def remaining(self, now: float | None = None) -> int:
        now_ms = (time.monotonic() if now is None else now) * 1000.0
        self._evict(now_ms)
        return max(0, self.capacity - len(self.hits))

    def reset_at_ms(self, now: float | None = None) -> str | None:
        now_ms = (time.monotonic() if now is None else now) * 1000.0
        self._evict(now_ms)
        if len(self.hits) < self.capacity:
            return None
        oldest = self.hits[0]
        secs = (oldest + self.window_ms - now_ms) / 1000.0
        if secs <= 0:
            return None
        return (datetime.now(timezone.utc) + timedelta(seconds=secs)).isoformat()


class RateLimiter:
    """Per-(kind, scope) rate limiter, algorithm selected by env config."""

    ALGO_ENV = "AI_COMPANION_RATE_LIMIT_ALGO"
    DEFAULT_ALGO = "token_bucket"

    def __init__(self) -> None:
        self._buckets: dict[Any, Any] = {}
        self._lock = threading.Lock()

    def _config_for(self, kind: str) -> tuple[int, float, int]:
        kind_u = kind.upper()
        # Prototype defaults are deliberately generous (1000 burst / 100 per
        # second) so a single-user desktop companion is never throttled under
        # normal use. They are fully config-driven: set
        # ``AI_COMPANION_RATE_LIMIT_LLM_CAPACITY`` / ``..._REFILL_PER_SEC`` (and
        # the ``ASR`` / ``TTS`` variants) to production values such as 20 / 2.
        # The mechanism itself is proven by the unit tests with explicit small
        # capacities, and disabling a limiter is ``..._CAPACITY=0``.
        capacity = _env_int(f"AI_COMPANION_RATE_LIMIT_{kind_u}_CAPACITY", 1000)
        refill = _env_float(f"AI_COMPANION_RATE_LIMIT_{kind_u}_REFILL_PER_SEC", 100)
        window_ms = _env_int(f"AI_COMPANION_RATE_LIMIT_{kind_u}_WINDOW_MS", 60000)
        return capacity, refill, window_ms

    def _get_bucket(self, kind: str, scope: str) -> Any:
        algo = (os.environ.get(self.ALGO_ENV) or self.DEFAULT_ALGO).strip().lower() or self.DEFAULT_ALGO
        key = (kind, scope, algo)
        if key not in self._buckets:
            capacity, refill, window_ms = self._config_for(kind)
            if algo == "sliding_window":
                self._buckets[key] = SlidingWindow(capacity, window_ms)
            else:
                self._buckets[key] = TokenBucket(capacity, refill)
        return self._buckets[key]

    def acquire(self, kind: str, scope: str = "global") -> tuple[bool, int, str | None]:
        """Attempt to consume one token.

        Returns ``(allowed, remaining, reset_at)``. The orchestration layer
        raises :class:`RateLimitExceededError` when ``allowed`` is ``False``.
        """
        bucket = self._get_bucket(kind, scope)
        now = time.monotonic()
        allowed = bucket.try_acquire(1, now)
        remaining = bucket.remaining(now)
        reset_at = bucket.reset_at_ms(now)
        remaining_int = int(remaining) if remaining >= 0 else 0
        return allowed, remaining_int, reset_at

    def get_status(self, kind: str, scope: str = "global") -> dict[str, Any]:
        """Read-only snapshot of the current bucket (no token consumed)."""
        key = (kind, scope, (os.environ.get(self.ALGO_ENV) or self.DEFAULT_ALGO).strip().lower() or self.DEFAULT_ALGO)
        if key not in self._buckets:
            capacity, _refill, _window = self._config_for(kind)
            return {"remaining": capacity, "reset_at": None}
        bucket = self._buckets[key]
        now = time.monotonic()
        remaining = bucket.remaining(now)
        return {"remaining": int(remaining) if remaining >= 0 else 0, "reset_at": bucket.reset_at_ms(now)}

    def reset(self) -> None:
        """Clear all buckets (used by tests for isolation)."""
        with self._lock:
            self._buckets = {}


# Module-level singleton used by the orchestration layer.
rate_limiter = RateLimiter()
