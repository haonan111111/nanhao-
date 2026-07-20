# -*- coding: utf-8 -*-
"""Continuous mobile-device control loop with reconnect/backoff and failure injection.

This is a one-shot demo CLI runner (not wired into server.py). It drives the
existing ``run_once`` engine from ``tools.mock_device_runner`` in a sustained
``while not stopped`` loop, with an explicit connection state machine and an
exponential backoff controller for backend unreachability.

Design constraints (Stage 3 hard rules):
- Reuses ``run_once`` / ``DeviceCommandClient`` / ``get_device_adapter`` only.
- Never silently downgrades: connection failures are reported explicitly as
  ``RECONNECTING`` / ``STOPPED``; mock vs real is disclosed via ``is_mock``.
- Config driven, zero new third-party dependencies (Python 3.12 stdlib only).
- Adapter boundary is never bypassed.
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import time
import urllib.error
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Protocol

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.mock_device_runner import HttpDeviceCommandClient, run_once
from services.device_adapters import DeviceAdapter, get_device_adapter
from services.device_adapters.base import DeviceTransportError
from services.device_adapter_status import build_device_adapter_status


# --------------------------------------------------------------------------- #
# State machine
# --------------------------------------------------------------------------- #
class LoopState(Enum):
    """Explicit control-loop connection state.

    Every transition is reported to ``/device/events`` as ``loop.state_changed``
    so the loop is never silently dead or faking a live connection.
    """

    IDLE = "IDLE"
    POLLING = "POLLING"
    RECONNECTING = "RECONNECTING"
    STOPPED = "STOPPED"


# --------------------------------------------------------------------------- #
# Configuration & report data structures
# --------------------------------------------------------------------------- #
@dataclass
class LoopConfig:
    """Configuration for one control-loop run.

    Every field is config driven (environment variable or CLI flag) with a safe
    default so the runner runs out-of-the-box for local prototype testing.
    """

    poll_interval_ms: int = 2000
    max_cycles: int | None = None
    duration_ms: int | None = None
    device_id: str = "prototype-device"
    adapter_name: str | None = None
    limit: int = 20
    base_url: str = "http://127.0.0.1:8787"


@dataclass
class LoopReport:
    """Observable summary returned when the loop stops."""

    state: str = "STOPPED"
    cycles: int = 0
    commands_executed: int = 0
    commands_failed: int = 0
    reconnects: int = 0
    stopped_reason: str = ""
    events_emitted: int = 0


# --------------------------------------------------------------------------- #
# Exponential backoff controller
# --------------------------------------------------------------------------- #
class BackoffController:
    """Exponential backoff with a hard ceiling and a max-attempts stop.

    Delay for the next reconnect probe: ``min(base_ms * factor ** attempts, max_ms)``.
    After ``max_attempts`` consecutive failed probes the loop stops (STOPPED)
    instead of spinning forever.
    """

    def __init__(
        self,
        *,
        base_ms: int = 1000,
        max_ms: int = 30000,
        factor: int = 2,
        max_attempts: int = 10,
    ) -> None:
        self.base_ms = base_ms
        self.max_ms = max_ms
        self.factor = factor
        self.max_attempts = max_attempts
        self.attempts = 0

    def current_delay_ms(self) -> int:
        """Delay (ms) for the *next* reconnect probe."""
        return min(self.base_ms * (self.factor**self.attempts), self.max_ms)

    def register_attempt(self) -> None:
        """Record one failed reconnect probe."""
        self.attempts += 1

    def has_exceeded(self) -> bool:
        """True once consecutive failed probes reach ``max_attempts``."""
        return self.attempts >= self.max_attempts

    def reset(self) -> None:
        """Reset the attempt counter after a successful reconnect."""
        self.attempts = 0


# --------------------------------------------------------------------------- #
# Connection-error classification
# --------------------------------------------------------------------------- #
def is_connection_error(exc: BaseException) -> bool:
    """Classify an exception as a backend-unreachable (connection) error.

    Connection errors drive the loop into ``RECONNECTING`` + backoff. Any other
    exception is treated as an in-cycle fault: recorded as ``loop.cycle_failed``
    and the loop continues without crashing.
    """
    return isinstance(exc, (urllib.error.URLError, OSError, TimeoutError, DeviceTransportError))


# --------------------------------------------------------------------------- #
# Event detail builders
# --------------------------------------------------------------------------- #
def build_state_changed_detail(
    *,
    state: str,
    adapter: str,
    is_mock: bool,
    device_id: str,
    detail: str,
    attempt: int,
    backoff_ms: int | None,
    cycle_count: int,
) -> str:
    """Serialize the ``loop.state_changed`` event ``detail`` to a JSON string.

    This is the canonical schema reported to ``POST /device/events``:
    ``{type: "loop.state_changed", detail: <json>, device_id: <id>}``.
    """
    payload: dict[str, Any] = {
        "state": state,
        "adapter": adapter,
        "is_mock": is_mock,
        "device_id": device_id,
        "detail": detail,
        "attempt": attempt,
        "backoff_ms": backoff_ms,
        "cycle_count": cycle_count,
    }
    return json.dumps(payload, ensure_ascii=False)


# --------------------------------------------------------------------------- #
# Control loop
# --------------------------------------------------------------------------- #
class DeviceControlLoop:
    """Dependency-injected, sustained device control loop.

    The loop holds an injectable ``DeviceCommandClient`` and ``DeviceAdapter`` so
    tests can inject fault fixtures (``FailingClient`` / ``RaisingAdapter`` /
    ``RecordingAdapter``). It owns a ``BackoffController`` and drives the
    existing ``run_once`` engine each cycle.
    """

    def __init__(
        self,
        client: DeviceCommandClient,
        adapter: DeviceAdapter | None = None,
        *,
        config: LoopConfig | None = None,
        backoff: BackoffController | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.client = client
        self.config = config or LoopConfig()
        self.adapter = adapter if adapter is not None else get_device_adapter(self.config.adapter_name)
        self.backoff = backoff or BackoffController()
        self._sleep = sleep

        # Authoritative mock/real disclosure comes from the adapter status probe.
        status = build_device_adapter_status()
        self.is_mock = bool(status.get("adapter", {}).get("is_mock", True))
        self.adapter_name = self.adapter.name

        self.state: LoopState = LoopState.IDLE
        self.cycle_count: int = 0
        self.commands_executed: int = 0
        self.commands_failed: int = 0
        self.reconnect_count: int = 0
        self.consecutive_failures: int = 0
        self.stopped: bool = False
        self.stopped_reason: str = ""
        self.events_emitted: int = 0
        self._started_at: float = 0.0

    # -- public API -------------------------------------------------------- #
    def run(self) -> LoopReport:
        """Run the sustained loop until a stop condition is met; return a report."""
        # Reset all transient counters so run() is idempotent.
        self.stopped = False
        self.stopped_reason = ""
        self.state = LoopState.IDLE
        self.cycle_count = 0
        self.commands_executed = 0
        self.commands_failed = 0
        self.reconnect_count = 0
        self.consecutive_failures = 0
        self.events_emitted = 0
        self.backoff.reset()
        self._started_at = time.monotonic()

        # IDLE -> POLLING transition.
        self._set_state(LoopState.POLLING, "control loop started")

        while not self.stopped:
            reason = self._window_exceeded()
            if reason is not None:
                self.stop(reason)
                break

            # Count every poll iteration so the run window bounds the loop even
            # when cycles keep failing (adapter errors, persistent connection loss).
            self.cycle_count += 1
            try:
                result = self._poll_once()
            except Exception as exc:  # noqa: BLE001 - never crash the loop
                if is_connection_error(exc):
                    self._on_connection_error(exc)
                else:
                    self._on_cycle_error(exc)
                # If reconnect exceeded and stopped, the while-check exits next.
                continue

            # Successful poll cycle (run_once completed without raising).
            self.commands_executed += int(result.get("executed", 0) or 0)
            self.commands_failed += int(result.get("failed", 0) or 0)
            self.consecutive_failures = 0

            reason = self._window_exceeded()
            if reason is not None:
                self.stop(reason)
                break

            self._sleep(self.config.poll_interval_ms / 1000.0)

        # Guarantee a final STOPPED event on every exit path (graceful shutdown).
        if self.state != LoopState.STOPPED:
            self._set_state(LoopState.STOPPED, self.stopped_reason or "stopped")
        return self._build_report()

    def stop(self, reason: str = "stopped", *, emit: bool = True) -> None:
        """Request a graceful stop.

        ``emit=False`` is used by the SIGINT handler so the network call that
        reports STOPPED happens outside the signal handler (deferred to run()).
        """
        self.stopped = True
        if not self.stopped_reason:
            self.stopped_reason = reason
        if emit:
            self._set_state(LoopState.STOPPED, self.stopped_reason)

    # -- cycle engine ------------------------------------------------------ #
    def _poll_once(self) -> dict[str, Any]:
        """Execute exactly one polling cycle via the existing ``run_once`` engine.

        May raise a connection error (get_pending / post_event / ack) or an
        in-cycle fault (adapter.execute). Both are handled by ``run()``.
        """
        return run_once(
            self.client,
            device_id=self.config.device_id,
            limit=self.config.limit,
            adapter=self.adapter,
        )

    def _on_connection_error(self, exc: BaseException) -> None:
        """Backend unreachable: transition to RECONNECTING and run backoff."""
        self.consecutive_failures += 1
        self.reconnect_count += 1
        self._set_state(
            LoopState.RECONNECTING,
            f"connection error: {type(exc).__name__}: {str(exc)[:200]}",
        )
        self._reconnect()

    def _on_cycle_error(self, exc: BaseException) -> None:
        """In-cycle fault (non-connection): record and continue, never crash."""
        self.consecutive_failures += 1
        detail = json.dumps(
            {
                "error_type": type(exc).__name__,
                "error": str(exc)[:500],
                "device_id": self.config.device_id,
                "cycle_count": self.cycle_count,
            },
            ensure_ascii=False,
        )
        self._post_loop_event("loop.cycle_failed", detail)

    def _reconnect(self) -> None:
        """Backoff reconnect loop: probe until recovery or max attempts reached."""
        while not self.stopped:
            if self.backoff.has_exceeded():
                self.state = LoopState.STOPPED
                self.stopped = True
                self.stopped_reason = "max_reconnect_attempts"
                self._emit_state_changed(
                    LoopState.STOPPED,
                    f"exceeded max reconnect attempts ({self.backoff.max_attempts})",
                )
                return

            delay = self.backoff.current_delay_ms()
            self._sleep(delay / 1000.0)
            if self.stopped:
                return

            try:
                # Reconnect probe: a minimal pending fetch.
                self.client.get_pending(device_id=self.config.device_id, limit=self.config.limit)
            except Exception as exc:  # noqa: BLE001 - any probe failure backs off
                self.backoff.register_attempt()
                if is_connection_error(exc):
                    reason = (
                        f"reconnect attempt {self.backoff.attempts} failed: "
                        f"backend unreachable ({type(exc).__name__})"
                    )
                else:
                    reason = (
                        f"reconnect attempt {self.backoff.attempts} failed: "
                        f"{type(exc).__name__}: {str(exc)[:200]}"
                    )
                self._emit_state_changed(
                    LoopState.RECONNECTING,
                    reason,
                    backoff_ms=self.backoff.current_delay_ms(),
                )
                continue

            # Recovered: reset backoff and return to POLLING.
            self.backoff.reset()
            self.state = LoopState.POLLING
            self._emit_state_changed(LoopState.POLLING, "reconnected to backend")
            return

    # -- state + event helpers -------------------------------------------- #
    def _set_state(self, new_state: LoopState, detail: str) -> None:
        """Transition state and emit ``loop.state_changed`` only on a real change."""
        if self.state == new_state:
            return
        self.state = new_state
        self._emit_state_changed(new_state, detail)

    def _emit_state_changed(
        self,
        state: LoopState,
        detail: str,
        *,
        attempt: int | None = None,
        backoff_ms: int | None = None,
    ) -> None:
        payload = build_state_changed_detail(
            state=state.name,
            adapter=self.adapter_name,
            is_mock=self.is_mock,
            device_id=self.config.device_id,
            detail=detail,
            attempt=self.backoff.attempts if attempt is None else attempt,
            backoff_ms=backoff_ms,
            cycle_count=self.cycle_count,
        )
        self._post_loop_event("loop.state_changed", payload)

    def _post_loop_event(self, event_type: str, detail: str) -> None:
        """Emit a loop-level event. Reporting failures never crash the loop."""
        try:
            self.client.post_event(event_type=event_type, detail=detail)
            self.events_emitted += 1
        except Exception as exc:  # noqa: BLE001 - reporting must not kill the loop
            sys.stderr.write(
                f"[device_control_loop] failed to emit {event_type}: {exc}\n"
            )

    def _window_exceeded(self) -> str | None:
        """Return the stop reason if a run-window limit is reached, else None."""
        if (
            self.config.max_cycles is not None
            and self.cycle_count >= self.config.max_cycles
        ):
            return "max_cycles"
        if self.config.duration_ms is not None:
            elapsed_ms = (time.monotonic() - self._started_at) * 1000
            if elapsed_ms >= self.config.duration_ms:
                return "duration_ms"
        return None

    def _build_report(self) -> LoopReport:
        return LoopReport(
            state=self.state.name,
            cycles=self.cycle_count,
            commands_executed=self.commands_executed,
            commands_failed=self.commands_failed,
            reconnects=self.reconnect_count,
            stopped_reason=self.stopped_reason,
            events_emitted=self.events_emitted,
        )


# --------------------------------------------------------------------------- #
# Config loaders (environment driven)
# --------------------------------------------------------------------------- #
def _int_env(
    source: dict[str, str],
    key: str,
    default: int,
    minimum: int | None = None,
    maximum: int | None = None,
) -> int:
    raw = source.get(key)
    if raw is None or str(raw).strip() == "":
        return default
    try:
        value = int(str(raw).strip())
    except ValueError:
        return default
    if minimum is not None and value < minimum:
        return minimum
    if maximum is not None and value > maximum:
        return maximum
    return value


def _optional_int_env(source: dict[str, str], key: str) -> int | None:
    raw = source.get(key)
    if raw is None or str(raw).strip() == "":
        return None
    try:
        return int(str(raw).strip())
    except ValueError:
        return None


def load_loop_config_from_env(env: dict[str, str] | None = None) -> LoopConfig:
    """Build a ``LoopConfig`` from ``AI_COMPANION_DEVICE_*`` environment variables."""
    source = os.environ if env is None else env
    return LoopConfig(
        poll_interval_ms=_int_env(
            source, "AI_COMPANION_DEVICE_POLL_INTERVAL_MS", 2000, 200, 60000
        ),
        max_cycles=_optional_int_env(source, "AI_COMPANION_DEVICE_LOOP_MAX_CYCLES"),
        duration_ms=_optional_int_env(source, "AI_COMPANION_DEVICE_LOOP_DURATION_MS"),
        device_id=source.get("AI_COMPANION_DEVICE_LOOP_DEVICE_ID", "prototype-device").strip()
        or "prototype-device",
        adapter_name=source.get("AI_COMPANION_DEVICE_ADAPTER") or None,
        limit=_int_env(source, "AI_COMPANION_DEVICE_LOOP_LIMIT", 20, 1, 200),
        base_url=source.get("AI_COMPANION_DEVICE_LOOP_BASE_URL", "http://127.0.0.1:8787").strip()
        or "http://127.0.0.1:8787",
    )


def load_backoff_from_env(env: dict[str, str] | None = None) -> BackoffController:
    """Build a ``BackoffController`` from ``AI_COMPANION_DEVICE_RECONNECT_*`` env vars."""
    source = os.environ if env is None else env
    return BackoffController(
        base_ms=_int_env(source, "AI_COMPANION_DEVICE_RECONNECT_BASE_MS", 1000, 1, 600000),
        max_ms=_int_env(source, "AI_COMPANION_DEVICE_RECONNECT_MAX_MS", 30000, 1, 600000),
        factor=2,
        max_attempts=_int_env(
            source, "AI_COMPANION_DEVICE_RECONNECT_MAX_ATTEMPTS", 10, 1, 1000
        ),
    )


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run the sustained mobile-device control loop (Stage 3 demo)."
    )
    parser.add_argument("--poll-interval-ms", type=int, default=None)
    parser.add_argument("--max-cycles", type=int, default=None)
    parser.add_argument("--duration-ms", type=int, default=None)
    parser.add_argument("--adapter", default=None)
    parser.add_argument("--device-id", default=None)
    parser.add_argument("--base-url", default=None)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    config = load_loop_config_from_env()
    # CLI flags override environment values when explicitly provided.
    if args.poll_interval_ms is not None:
        config.poll_interval_ms = args.poll_interval_ms
    if args.max_cycles is not None:
        config.max_cycles = args.max_cycles
    if args.duration_ms is not None:
        config.duration_ms = args.duration_ms
    if args.adapter is not None:
        config.adapter_name = args.adapter
    if args.device_id is not None:
        config.device_id = args.device_id
    if args.base_url is not None:
        config.base_url = args.base_url

    backoff = load_backoff_from_env()
    client = HttpDeviceCommandClient(config.base_url)
    adapter = get_device_adapter(config.adapter_name)
    loop = DeviceControlLoop(client, adapter, config=config, backoff=backoff)

    def _handle_sigint(signum: int, frame: Any) -> None:  # noqa: ANN001, ARG001
        # Defer the STOPPED event out of the signal handler (no network I/O here).
        loop.stop("sigint", emit=False)

    try:
        signal.signal(signal.SIGINT, _handle_sigint)
    except (ValueError, OSError, RuntimeError):
        # Not in the main thread or unsupported platform: ignore.
        pass

    try:
        report = loop.run()
    except KeyboardInterrupt:
        loop.stop("sigint")
        report = loop._build_report()

    print(json.dumps(report.__dict__, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
