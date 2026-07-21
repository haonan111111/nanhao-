# -*- coding: utf-8 -*-
"""In-memory AI-service metrics singleton (Stage 4).

A single module-level :class:`AIMetrics` instance aggregates request counts,
latency samples, error rate, estimated token usage, and the rate-limited /
budget-exceeded / circuit-open counters. It is an in-memory prototype
observability surface: the values reset on process restart and are never
persisted to ``state.json`` (only the ring-buffer events in ``event_log`` are).

No third-party dependencies: only the Python standard library.
"""

from __future__ import annotations

import math
import threading
from typing import Any


def _percentile(sorted_samples: list[float], pct: float) -> float:
    """Nearest-rank percentile over an already-sorted sample list."""
    n = len(sorted_samples)
    if n == 0:
        return 0.0
    rank = max(1, min(n, int(math.ceil(pct / 100.0 * n))))
    return sorted_samples[rank - 1]


class AIMetrics:
    """Thread-safe, in-memory aggregator for AI-service metrics."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._request_count = 0
        self._latency_samples: list[float] = []
        self._error_count = 0
        self._token_in = 0
        self._token_out = 0
        self._rate_limited = 0
        self._budget_exceeded = 0
        self._circuit_open = 0

    def record_request(self, latency_ms: float) -> None:
        """Record one completed AI-service request and its latency (ms)."""
        with self._lock:
            self._request_count += 1
            try:
                value = float(latency_ms)
            except (TypeError, ValueError):
                value = 0.0
            self._latency_samples.append(value)
            # Bound memory: keep at most the most recent 1000 samples.
            if len(self._latency_samples) > 1000:
                self._latency_samples = self._latency_samples[-1000:]

    def record_error(self) -> None:
        """Record one AI-service error (rate-limited / circuit-open / failure)."""
        with self._lock:
            self._error_count += 1

    def record_tokens(self, in_t: int, out_t: int) -> None:
        """Record estimated token usage (input + output only, no plaintext)."""
        with self._lock:
            self._token_in += max(0, int(in_t))
            self._token_out += max(0, int(out_t))

    def record_rate_limited(self) -> None:
        """Record a rate-limited request."""
        with self._lock:
            self._rate_limited += 1

    def record_budget_exceeded(self) -> None:
        """Record a budget-exceeded request."""
        with self._lock:
            self._budget_exceeded += 1

    def record_circuit_open(self) -> None:
        """Record a circuit-open short-circuit."""
        with self._lock:
            self._circuit_open += 1

    def snapshot(self) -> dict[str, Any]:
        """Return a serializable snapshot of all aggregated metrics."""
        with self._lock:
            samples = sorted(self._latency_samples)
            n = len(samples)
            latency: dict[str, float] = {"p50": 0.0, "p95": 0.0, "max": 0.0}
            if n:
                latency["max"] = samples[-1]
                latency["p50"] = _percentile(samples, 50)
                latency["p95"] = _percentile(samples, 95)
            request_count = self._request_count
            error_rate = (self._error_count / request_count) if request_count else 0.0
            return {
                "request_count": request_count,
                "latency_ms": latency,
                "error_rate": error_rate,
                "token_usage": {
                    "input": self._token_in,
                    "output": self._token_out,
                },
                "rate_limited": self._rate_limited,
                "budget_exceeded": self._budget_exceeded,
                "circuit_open": self._circuit_open,
            }

    def reset(self) -> None:
        """Clear all aggregated metrics (used by tests for isolation)."""
        with self._lock:
            self._request_count = 0
            self._latency_samples = []
            self._error_count = 0
            self._token_in = 0
            self._token_out = 0
            self._rate_limited = 0
            self._budget_exceeded = 0
            self._circuit_open = 0


# Module-level singleton. Restarting the process clears it; it is never
# persisted to state.json (only the event_log ring buffer is).
_metrics = AIMetrics()


def record_request(latency_ms: float) -> None:
    _metrics.record_request(latency_ms)


def record_error() -> None:
    _metrics.record_error()


def record_tokens(in_t: int, out_t: int) -> None:
    _metrics.record_tokens(in_t, out_t)


def record_rate_limited() -> None:
    _metrics.record_rate_limited()


def record_budget_exceeded() -> None:
    _metrics.record_budget_exceeded()


def record_circuit_open() -> None:
    _metrics.record_circuit_open()


def snapshot() -> dict[str, Any]:
    return _metrics.snapshot()


def reset() -> None:
    _metrics.reset()
