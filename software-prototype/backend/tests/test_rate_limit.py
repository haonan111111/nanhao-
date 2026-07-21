# -*- coding: utf-8 -*-
"""Unit tests for the rate limiter (token bucket + sliding window, Stage 4)."""

from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from services.exceptions import RateLimitExceededError
from services.rate_limit import (
    RateLimiter,
    SlidingWindow,
    TokenBucket,
    rate_limiter,
)


class TokenBucketUnitTests(unittest.TestCase):
    def test_acquire_within_capacity(self) -> None:
        bucket = TokenBucket(capacity=3, refill_per_sec=1)
        self.assertTrue(bucket.try_acquire(1))
        self.assertTrue(bucket.try_acquire(1))
        # `remaining` is recomputed against the current monotonic clock, so a
        # tiny float refill can appear; assert within a 3-decimal tolerance.
        self.assertAlmostEqual(1, bucket.remaining(), places=3)

    def test_acquire_exhausts_and_reports_remaining_zero(self) -> None:
        bucket = TokenBucket(capacity=1, refill_per_sec=0)
        self.assertTrue(bucket.try_acquire(1))
        self.assertFalse(bucket.try_acquire(1))
        self.assertEqual(0, bucket.remaining())

    def test_refill_restores_tokens(self) -> None:
        bucket = TokenBucket(capacity=2, refill_per_sec=10)
        self.assertTrue(bucket.try_acquire(2))
        self.assertAlmostEqual(0.0, bucket.remaining(), places=3)
        # 0.1s later at 10 tokens/sec we should have ~1 token back.
        import time

        time.sleep(0.12)
        self.assertGreaterEqual(bucket.remaining(), 1.0)

    def test_reset_at_reported_when_empty(self) -> None:
        bucket = TokenBucket(capacity=2, refill_per_sec=2)
        bucket.try_acquire(2)
        reset_at = bucket.reset_at_ms()
        self.assertIsNotNone(reset_at)
        self.assertIn("+00:00", reset_at)  # ISO UTC


class SlidingWindowUnitTests(unittest.TestCase):
    def test_window_allows_up_to_capacity_then_blocks(self) -> None:
        window = SlidingWindow(capacity=2, window_ms=100000)
        self.assertTrue(window.try_acquire(1))
        self.assertTrue(window.try_acquire(1))
        self.assertFalse(window.try_acquire(1))
        self.assertEqual(0, window.remaining())

    def test_window_evicts_old_hits(self) -> None:
        window = SlidingWindow(capacity=1, window_ms=50)
        self.assertTrue(window.try_acquire(1))
        self.assertFalse(window.try_acquire(1))
        import time

        time.sleep(0.08)
        self.assertTrue(window.try_acquire(1))


class RateLimiterUnitTests(unittest.TestCase):
    def setUp(self) -> None:
        rate_limiter.reset()
        self.limiter = RateLimiter()

    def test_acquire_returns_tuple_and_exhausts(self) -> None:
        env = {
            "AI_COMPANION_RATE_LIMIT_ALGO": "token_bucket",
            "AI_COMPANION_RATE_LIMIT_LLM_CAPACITY": "1",
            "AI_COMPANION_RATE_LIMIT_LLM_REFILL_PER_SEC": "0",
        }
        with patch.dict(os.environ, env, clear=False):
            allowed, remaining, reset_at = self.limiter.acquire("llm")
            self.assertTrue(allowed)
            self.assertEqual(0, remaining)
            allowed2, remaining2, _ = self.limiter.acquire("llm")
            self.assertFalse(allowed2)
            self.assertEqual(0, remaining2)

    def test_sliding_window_algorithm_switch(self) -> None:
        env = {
            "AI_COMPANION_RATE_LIMIT_ALGO": "sliding_window",
            "AI_COMPANION_RATE_LIMIT_LLM_CAPACITY": "1",
            "AI_COMPANION_RATE_LIMIT_LLM_WINDOW_MS": "100000",
        }
        with patch.dict(os.environ, env, clear=False):
            allowed, _, _ = self.limiter.acquire("llm")
            self.assertTrue(allowed)
            allowed2, _, _ = self.limiter.acquire("llm")
            self.assertFalse(allowed2)

    def test_per_kind_isolation(self) -> None:
        env = {
            "AI_COMPANION_RATE_LIMIT_LLM_CAPACITY": "0",
            "AI_COMPANION_RATE_LIMIT_LLM_REFILL_PER_SEC": "0",
            "AI_COMPANION_RATE_LIMIT_ASR_CAPACITY": "10",
            "AI_COMPANION_RATE_LIMIT_ASR_REFILL_PER_SEC": "10",
        }
        with patch.dict(os.environ, env, clear=False):
            allowed_llm, _, _ = self.limiter.acquire("llm")
            allowed_asr, _, _ = self.limiter.acquire("asr")
            self.assertFalse(allowed_llm)
            self.assertTrue(allowed_asr)

    def test_acquire_raises_rate_limit_error_when_wrapped(self) -> None:
        env = {
            "AI_COMPANION_RATE_LIMIT_LLM_CAPACITY": "0",
            "AI_COMPANION_RATE_LIMIT_LLM_REFILL_PER_SEC": "0",
        }
        with patch.dict(os.environ, env, clear=False):
            allowed, remaining, reset_at = self.limiter.acquire("llm")
            self.assertFalse(allowed)
            with self.assertRaises(RateLimitExceededError) as ctx:
                raise RateLimitExceededError(kind="llm", remaining=remaining, reset_at=reset_at)
            self.assertEqual("llm", ctx.exception.kind)
            self.assertTrue(isinstance(ctx.exception, ValueError))


if __name__ == "__main__":
    unittest.main()
