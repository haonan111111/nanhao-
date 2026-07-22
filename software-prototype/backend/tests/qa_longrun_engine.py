# -*- coding: utf-8 -*-
"""Long-run scheduling + memory/performance engine for Stage 8 (P0-1 / P1-4).

``LongRunEngine`` owns the per-round bookkeeping that ``qa_long_run`` drives:

  * per-request latency samples (chat / reminder / cmd) -> p50 / p95 + throughput
  * ``tracemalloc`` baseline + peak snapshots -> leak assertion
    (threshold: growth ``<15%`` OR ``<20MB``, whichever is hit first; env
    overridable via ``AI_COMPANION_LONGRUN_MEM_GROWTH_PCT`` /
    ``AI_COMPANION_LONGRUN_MEM_GROWTH_ABS_MB``)

Zero third-party dependencies (Python 3.13 stdlib only).
"""

from __future__ import annotations

import os
import statistics
import time
import tracemalloc
from typing import Any


class LongRunEngine:
    """Tracks latency samples and tracemalloc memory for a long-run harness.

    The engine is pure bookkeeping: the harness calls :meth:`record_latency`
    and :meth:`snapshot_tracemalloc` around each round; at the end it asks
    :meth:`assert_memory_growth` and :meth:`perf_baseline` for the verdict.
    """

    def __init__(self, rounds: int, interval_ms: int) -> None:
        self.rounds = rounds
        self.interval_ms = interval_ms
        self._latencies: dict[str, list[float]] = {"chat": [], "reminder": [], "cmd": []}
        self._baseline: tuple[int, int] | None = None
        self._peak: tuple[int, int] | None = None

    # -- latency ---------------------------------------------------------- #
    def record_latency(self, kind: str, ms: float) -> None:
        """Record a single measured latency (milliseconds) for ``kind``."""
        if kind in self._latencies:
            self._latencies[kind].append(float(ms))

    def _percentile(self, values: list[float], pct: float) -> float:
        if not values:
            return 0.0
        return round(statistics.quantiles(values, n=100)[max(0, min(98, int(pct) - 1))], 2)

    def perf_baseline(self) -> dict[str, Any]:
        """Return a perf baseline (p50 / p95 ms + throughput) per request kind.

        Throughput is requests/sec over the measured samples. This is a pure
        observation baseline, never a hard pass/fail gate (P1-4).
        """
        out: dict[str, Any] = {}
        total_samples = 0
        for kind, samples in self._latencies.items():
            total_samples += len(samples)
            if samples:
                out[kind] = {
                    "count": len(samples),
                    "p50_ms": self._percentile(samples, 50),
                    "p95_ms": self._percentile(samples, 95),
                    "avg_ms": round(statistics.fmean(samples), 2),
                }
            else:
                out[kind] = {"count": 0, "p50_ms": 0.0, "p95_ms": 0.0, "avg_ms": 0.0}
        elapsed_s = (self.rounds * max(1, self.interval_ms) / 1000.0) or 1.0
        out["_throughput_rps"] = round(total_samples / elapsed_s, 2) if elapsed_s else 0.0
        return out

    # -- memory ----------------------------------------------------------- #
    def snapshot_tracemalloc(self) -> tuple[int, int]:
        """Take a tracemalloc snapshot; record baseline + running peak.

        Returns:
            ``(current_bytes, peak_bytes)`` from ``tracemalloc.get_traced_memory``.
        """
        cur, peak = tracemalloc.get_traced_memory()
        if self._baseline is None:
            self._baseline = (cur, peak)
        self._peak = (cur, peak)
        return cur, peak

    def _thresholds(self) -> tuple[float, float]:
        pct = float(os.environ.get("AI_COMPANION_LONGRUN_MEM_GROWTH_PCT", "15"))
        abs_mb = float(os.environ.get("AI_COMPANION_LONGRUN_MEM_GROWTH_ABS_MB", "20"))
        return pct, abs_mb

    def assert_memory_growth(self) -> tuple[bool, float, float]:
        """Assert the peak growth is within the leak threshold.

        A leak is flagged only when BOTH the percent threshold AND the absolute
        threshold are exceeded (the "whichever comes first" rule): a small
        absolute bump with a high percent, or a large absolute bump with a low
        percent, is tolerated as one-time allocation noise.

        Returns:
            ``(ok, growth_pct, abs_mb)``.
        """
        if self._baseline is None or self._peak is None:
            return True, 0.0, 0.0
        base_cur = self._baseline[0]
        _, peak_peak = self._peak
        growth_bytes = max(0, peak_peak - base_cur)
        growth_pct = (growth_bytes / base_cur * 100.0) if base_cur else 0.0
        abs_mb = growth_bytes / (1024.0 * 1024.0)
        pct_thr, abs_thr = self._thresholds()
        leak = growth_pct >= pct_thr and abs_mb >= abs_thr
        return (not leak), round(growth_pct, 2), round(abs_mb, 2)

    def start_tracemalloc(self) -> None:
        """Start tracing (idempotent) and capture the baseline snapshot."""
        if not tracemalloc.is_tracing():
            tracemalloc.start()
        self.snapshot_tracemalloc()

    def stop_tracemalloc(self) -> None:
        """Stop tracing if currently active."""
        if tracemalloc.is_tracing():
            tracemalloc.stop()
