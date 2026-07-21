# -*- coding: utf-8 -*-
"""Retry with exponential backoff + full jitter, and a simple circuit breaker
(Stage 4).

:func:`with_retry` runs a callable with exponential backoff and full jitter. A
per-kind :class:`CircuitBreaker` opens after a configurable number of
consecutive failures and short-circuits subsequent calls with
:class:`CircuitOpenError` (HTTP 503) during its cooldown -- so a persistently
failing real provider is visible and not spun-retried forever.

:func:`with_provider_call` composes the two for provider calls:
circuit check -> retry -> success/failure bookkeeping. Both mock and real
providers go through the same wrapper (idempotent-safe for mock); a real
provider whose retries are exhausted still raises (never silently replaced by a
mock success).

No third-party dependencies: only the Python standard library.
"""

from __future__ import annotations

import os
import secrets
import threading
import time
from typing import Any, Callable, TypeVar

from services.exceptions import CircuitOpenError


T = TypeVar("T")

# Retry config env keys (defaults per the master decision).
RETRY_MAX_ATTEMPTS_ENV = "AI_COMPANION_AI_RETRY_MAX_ATTEMPTS"
RETRY_BASE_MS_ENV = "AI_COMPANION_AI_RETRY_BASE_MS"
RETRY_MAX_MS_ENV = "AI_COMPANION_AI_RETRY_MAX_MS"
RETRY_FACTOR_ENV = "AI_COMPANION_AI_RETRY_FACTOR"
RETRY_JITTER_ENV = "AI_COMPANION_AI_RETRY_JITTER_RATIO"

# Circuit config env keys (defaults per the master decision).
CIRCUIT_THRESHOLD_ENV = "AI_COMPANION_AI_CIRCUIT_FAILURE_THRESHOLD"
CIRCUIT_COOLDOWN_MS_ENV = "AI_COMPANION_AI_CIRCUIT_COOLDOWN_MS"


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


class RetryConfig:
    """Resolved retry parameters (read from env at call time)."""

    def __init__(self) -> None:
        self.max_attempts = _env_int(RETRY_MAX_ATTEMPTS_ENV, 3)
        self.base_ms = _env_int(RETRY_BASE_MS_ENV, 200)
        self.max_ms = _env_int(RETRY_MAX_MS_ENV, 2000)
        self.factor = _env_float(RETRY_FACTOR_ENV, 2.0)
        self.jitter_ratio = _env_float(RETRY_JITTER_ENV, 0.5)


class CircuitConfig:
    """Resolved circuit-breaker parameters (read from env at call time)."""

    def __init__(self) -> None:
        self.threshold = _env_int(CIRCUIT_THRESHOLD_ENV, 5)
        self.cooldown_ms = _env_int(CIRCUIT_COOLDOWN_MS_ENV, 30000)


def get_retry_config() -> RetryConfig:
    return RetryConfig()


def get_circuit_config() -> CircuitConfig:
    return CircuitConfig()


def _jitter_factor(jitter_ratio: float) -> float:
    """Uniform multiplier in ``[1 - jitter_ratio, 1 + jitter_ratio]``."""
    span = int(jitter_ratio * 1000)
    if span <= 0:
        return 1.0
    # secrets is part of the explicitly allowed stdlib list; used for jitter.
    return 1.0 + (secrets.randbelow(2 * span + 1) - span) / 1000.0


def _compute_delay(attempt: int, config: RetryConfig) -> float:
    """Delay in seconds before the next retry attempt (capped at max_ms)."""
    uncapped_ms = config.base_ms * (config.factor ** attempt)
    capped_ms = min(uncapped_ms, config.max_ms)
    return (capped_ms * _jitter_factor(config.jitter_ratio)) / 1000.0


def with_retry(
    call: Callable[[], T],
    *,
    max_attempts: int | None = None,
    base_ms: int | None = None,
    max_ms: int | None = None,
    factor: float | None = None,
    jitter_ratio: float | None = None,
) -> T:
    """Run ``call`` with exponential backoff + full jitter.

    Retries up to ``max_attempts`` total invocations. On the final failure the
    original exception is re-raised.
    """
    config = get_retry_config()
    attempts = config.max_attempts if max_attempts is None else max_attempts
    attempts = max(1, int(attempts))
    base = config.base_ms if base_ms is None else base_ms
    mx = config.max_ms if max_ms is None else max_ms
    fac = config.factor if factor is None else factor
    jit = config.jitter_ratio if jitter_ratio is None else jitter_ratio
    effective = RetryConfig()
    effective.max_attempts = attempts
    effective.base_ms = base
    effective.max_ms = mx
    effective.factor = fac
    effective.jitter_ratio = jit

    last_exc: BaseException | None = None
    for attempt in range(attempts):
        try:
            return call()
        except CircuitOpenError:
            # Circuit-open is authoritative; do not retry.
            raise
        except Exception as exc:  # noqa: BLE001 - we re-raise the original
            last_exc = exc
            if attempt < attempts - 1:
                time.sleep(_compute_delay(attempt, effective))
    assert last_exc is not None
    raise last_exc


class CircuitBreaker:
    """Simple per-kind circuit breaker.

    State is just a consecutive-failure count and the open timestamp. Threshold
    and cooldown are read from env on each call (``get_circuit_config``), so the
    breaker is fully config-driven and test-friendly without recreating it.
    """

    def __init__(self, kind: str) -> None:
        self.kind = kind
        self.failures = 0
        self.opened_at: float | None = None
        self._lock = threading.Lock()

    def _config(self) -> CircuitConfig:
        return get_circuit_config()

    def allow(self) -> bool:
        with self._lock:
            if self.opened_at is None:
                return True
            cfg = self._config()
            if cfg.cooldown_ms <= 0:
                # Cooldown disabled -> once open, stays open until a success.
                return False
            elapsed_ms = (time.monotonic() - self.opened_at) * 1000.0
            if elapsed_ms >= cfg.cooldown_ms:
                # Auto-recover (half-open): reset and allow the next attempt.
                self.opened_at = None
                self.failures = 0
                return True
            return False

    def record_success(self) -> None:
        with self._lock:
            self.failures = 0
            self.opened_at = None

    def record_failure(self) -> None:
        with self._lock:
            self.failures += 1
            cfg = self._config()
            if self.failures >= max(1, cfg.threshold):
                self.opened_at = time.monotonic()

    def state(self) -> str:
        with self._lock:
            if self.opened_at is None:
                return "closed"
            cfg = self._config()
            if cfg.cooldown_ms <= 0:
                return "open"
            elapsed_ms = (time.monotonic() - self.opened_at) * 1000.0
            return "closed" if elapsed_ms >= cfg.cooldown_ms else "open"


class _CircuitRegistry:
    """Per-kind circuit-breaker cache."""

    def __init__(self) -> None:
        self._breakers: dict[str, CircuitBreaker] = {}
        self._lock = threading.Lock()

    def get(self, kind: str) -> CircuitBreaker:
        with self._lock:
            breaker = self._breakers.get(kind)
            if breaker is None:
                breaker = CircuitBreaker(kind)
                self._breakers[kind] = breaker
            return breaker

    def reset(self) -> None:
        with self._lock:
            self._breakers = {}


_registry = _CircuitRegistry()


def get_circuit_breaker(kind: str) -> CircuitBreaker:
    return _registry.get(kind)


def get_circuit_status(kind: str) -> str:
    return _registry.get(kind).state()


def with_provider_call(kind: str, call: Callable[[], T]) -> T:
    """Wrap a provider call with circuit breaking + retry + bookkeeping.

    - If the breaker is open, raises :class:`CircuitOpenError` immediately
      (no spin-retry).
    - Otherwise runs ``call`` through :func:`with_retry`. On success the breaker
      records success; on final failure it records a failure (the breaker opens
      once the consecutive-failure threshold is reached) and re-raises the
      original exception.

    The orchestration layer is responsible for turning a real-provider failure
    into a 503 + degradation record; this wrapper only handles resilience.
    """
    breaker = get_circuit_breaker(kind)
    if not breaker.allow():
        raise CircuitOpenError(kind=kind)
    try:
        result = with_retry(call)
    except CircuitOpenError:
        raise
    except Exception:  # noqa: BLE001
        breaker.record_failure()
        raise
    breaker.record_success()
    return result


def reset_circuits() -> None:
    """Clear all circuit breakers (used by tests for isolation)."""
    _registry.reset()
