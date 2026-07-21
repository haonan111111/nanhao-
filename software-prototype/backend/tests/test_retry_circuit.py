# -*- coding: utf-8 -*-
"""Unit tests for retry/backoff and the circuit breaker (Stage 4)."""

from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from services.exceptions import CircuitOpenError
from services.retry import (
    CircuitBreaker,
    get_circuit_status,
    reset_circuits,
    with_provider_call,
    with_retry,
)


class RetryUnitTests(unittest.TestCase):
    def test_retry_exhausts_and_raises_original(self) -> None:
        env = {
            "AI_COMPANION_AI_RETRY_MAX_ATTEMPTS": "3",
            "AI_COMPANION_AI_RETRY_BASE_MS": "0",
            "AI_COMPANION_AI_RETRY_MAX_MS": "0",
            "AI_COMPANION_AI_RETRY_FACTOR": "1",
            "AI_COMPANION_AI_RETRY_JITTER_RATIO": "0",
        }
        calls = {"n": 0}

        def flaky() -> str:
            calls["n"] += 1
            raise RuntimeError("boom")

        with patch.dict(os.environ, env, clear=False), patch("services.retry.time.sleep"):
            with self.assertRaises(RuntimeError) as ctx:
                with_retry(flaky)
        self.assertEqual("boom", str(ctx.exception))
        self.assertEqual(3, calls["n"])

    def test_retry_succeeds_after_transient_failure(self) -> None:
        env = {
            "AI_COMPANION_AI_RETRY_MAX_ATTEMPTS": "3",
            "AI_COMPANION_AI_RETRY_BASE_MS": "0",
            "AI_COMPANION_AI_RETRY_MAX_MS": "0",
            "AI_COMPANION_AI_RETRY_FACTOR": "1",
            "AI_COMPANION_AI_RETRY_JITTER_RATIO": "0",
        }
        calls = {"n": 0}

        def flaky() -> str:
            calls["n"] += 1
            if calls["n"] < 2:
                raise RuntimeError("transient")
            return "ok"

        with patch.dict(os.environ, env, clear=False), patch("services.retry.time.sleep"):
            result = with_retry(flaky)
        self.assertEqual("ok", result)
        self.assertEqual(2, calls["n"])

    def test_retry_sleeps_with_backoff_and_jitter(self) -> None:
        env = {
            "AI_COMPANION_AI_RETRY_MAX_ATTEMPTS": "3",
            "AI_COMPANION_AI_RETRY_BASE_MS": "100",
            "AI_COMPANION_AI_RETRY_MAX_MS": "1000",
            "AI_COMPANION_AI_RETRY_FACTOR": "2",
            "AI_COMPANION_AI_RETRY_JITTER_RATIO": "0",
        }
        sleeps: list[float] = []

        def flaky() -> str:
            raise RuntimeError("always")

        with patch.dict(os.environ, env, clear=False), patch(
            "services.retry.time.sleep", side_effect=lambda s: sleeps.append(s)
        ):
            with self.assertRaises(RuntimeError):
                with_retry(flaky)
        # 2 sleeps before the final (3rd) attempt. Backoff: 100, 200 (capped 1000).
        self.assertEqual(2, len(sleeps))
        self.assertAlmostEqual(0.1, sleeps[0], places=3)
        self.assertAlmostEqual(0.2, sleeps[1], places=3)


class CircuitBreakerUnitTests(unittest.TestCase):
    def setUp(self) -> None:
        reset_circuits()

    def test_opens_after_threshold_and_blocks(self) -> None:
        env = {
            "AI_COMPANION_AI_CIRCUIT_FAILURE_THRESHOLD": "2",
            "AI_COMPANION_AI_CIRCUIT_COOLDOWN_MS": "100000",
        }
        breaker = CircuitBreaker("llm")
        with patch.dict(os.environ, env, clear=False):
            self.assertTrue(breaker.allow())
            breaker.record_failure()
            self.assertTrue(breaker.allow())  # 1 < 2, still closed
            breaker.record_failure()
            self.assertFalse(breaker.allow())  # opened
            self.assertEqual("open", breaker.state())

    def test_success_resets_circuit(self) -> None:
        env = {
            "AI_COMPANION_AI_CIRCUIT_FAILURE_THRESHOLD": "1",
            "AI_COMPANION_AI_CIRCUIT_COOLDOWN_MS": "100000",
        }
        breaker = CircuitBreaker("llm")
        with patch.dict(os.environ, env, clear=False):
            breaker.record_failure()
            self.assertFalse(breaker.allow())
            breaker.record_success()
            self.assertTrue(breaker.allow())

    def test_with_provider_call_opens_and_short_circuits(self) -> None:
        env = {
            "AI_COMPANION_AI_RETRY_MAX_ATTEMPTS": "1",
            "AI_COMPANION_AI_RETRY_BASE_MS": "0",
            "AI_COMPANION_AI_RETRY_MAX_MS": "0",
            "AI_COMPANION_AI_RETRY_FACTOR": "1",
            "AI_COMPANION_AI_RETRY_JITTER_RATIO": "0",
            "AI_COMPANION_AI_CIRCUIT_FAILURE_THRESHOLD": "1",
            "AI_COMPANION_AI_CIRCUIT_COOLDOWN_MS": "100000",
        }
        calls = {"n": 0}

        def always_fail() -> str:
            calls["n"] += 1
            raise RuntimeError("down")

        with patch.dict(os.environ, env, clear=False), patch("services.retry.time.sleep"):
            # First call: 1 failure -> circuit opens, original error raised.
            with self.assertRaises(RuntimeError):
                with_provider_call("llm", always_fail)
            # Second call: circuit open -> CircuitOpenError immediately, no call.
            with self.assertRaises(CircuitOpenError) as ctx:
                with_provider_call("llm", always_fail)
        self.assertEqual("llm", ctx.exception.kind)
        self.assertTrue(isinstance(ctx.exception, ValueError))
        self.assertEqual(1, calls["n"])  # second call short-circuited

    def test_mock_idempotent_safe_and_reports_status(self) -> None:
        env = {
            "AI_COMPANION_AI_RETRY_MAX_ATTEMPTS": "1",
            "AI_COMPANION_AI_CIRCUIT_FAILURE_THRESHOLD": "5",
            "AI_COMPANION_AI_CIRCUIT_COOLDOWN_MS": "100000",
        }

        def stable() -> str:
            return "mock-reply"

        with patch.dict(os.environ, env, clear=False):
            result = with_provider_call("llm", stable)
            self.assertEqual("mock-reply", result)
            self.assertEqual("closed", get_circuit_status("llm"))


if __name__ == "__main__":
    unittest.main()
