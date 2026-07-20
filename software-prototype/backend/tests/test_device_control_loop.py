# -*- coding: utf-8 -*-
"""Regression tests for the sustained mobile-device control loop (Stage 3).

Fixtures (FakeDeviceClient / FailingClient / RaisingAdapter / RecordingAdapter)
inject three classes of failures:

1. command execution failure (``should_ack=False``) via ``RecordingAdapter``;
2. adapter raising an exception via ``RaisingAdapter``;
3. backend unreachable (client raises a connection error) via ``FailingClient``.

These mirror the production ``DeviceCommandClient`` / ``DeviceAdapter``
protocols so the loop runs unchanged. ``server.py`` and ``mock_device_runner.py``
are never modified.
"""

from __future__ import annotations

import json
import sys
import unittest
import urllib.error
from pathlib import Path
from unittest import mock


BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from tools.device_control_loop import (  # noqa: E402
    BackoffController,
    DeviceControlLoop,
    LoopConfig,
    LoopState,
    is_connection_error,
)
from services.device_adapters.base import DeviceExecutionResult, DeviceTransportError  # noqa: E402


def make_command(command_id: str, command_type: str = "avatar_state") -> dict:
    return {
        "command_id": command_id,
        "type": command_type,
        "payload": {"state": "speaking", "emotion": "happy", "action": "wave"},
    }


# --------------------------------------------------------------------------- #
# Fixtures
# --------------------------------------------------------------------------- #
class FakeDeviceClient:
    """In-memory ``DeviceCommandClient`` that drains acked commands from pending."""

    def __init__(self, commands: list[dict]) -> None:
        self.commands = list(commands)
        self.requested_limit: int | None = None
        self.requested_device_id: str | None = None
        self.events: list[dict[str, str]] = []
        self.ack_requests: list[dict] = []

    def get_pending(self, *, device_id: str, limit: int) -> dict:
        self.requested_limit = limit
        self.requested_device_id = device_id
        return {
            "schema_version": "device.commands.pending.v1",
            "device_id": device_id,
            "items": self.commands[:limit],
        }

    def post_event(self, *, event_type: str, detail: str) -> dict:
        self.events.append({"type": event_type, "detail": detail})
        return {"item": self.events[-1]}

    def ack_commands(self, *, command_ids: list[str], device_id: str) -> dict:
        acked = list(command_ids)
        self.ack_requests.append({"command_ids": acked, "device_id": device_id})
        acked_set = set(acked)
        # Simulate the real backend: acked commands leave the pending queue.
        self.commands = [c for c in self.commands if c.get("command_id") not in acked_set]
        return {"schema_version": "device.commands.ack.v1", "acked": acked}


class FailingClient(FakeDeviceClient):
    """``get_pending`` raises a connection error for the first ``fail_times`` calls."""

    def __init__(self, commands: list[dict], fail_times: int) -> None:
        super().__init__(commands)
        self.fail_times = fail_times
        self.attempts = 0
        self.probes = 0

    def get_pending(self, *, device_id: str, limit: int) -> dict:
        self.probes += 1
        if self.attempts < self.fail_times:
            self.attempts += 1
            raise urllib.error.URLError(f"backend unreachable (attempt {self.attempts})")
        return super().get_pending(device_id=device_id, limit=limit)


class RecordingAdapter:
    """Adapter that can be told to fail specific command IDs."""

    name = "recording"

    def __init__(self, *, fail_command_ids: set[str] | None = None) -> None:
        self.fail_command_ids = set(fail_command_ids or [])
        self.executed_commands: list[str] = []

    def capabilities(self) -> list[str]:
        return ["avatar_state", "audio_tts", "reminder_sync"]

    def execute(self, command: dict) -> DeviceExecutionResult:
        command_id = str(command.get("command_id", "")).strip()
        self.executed_commands.append(command_id)
        if command_id in self.fail_command_ids:
            return DeviceExecutionResult(
                command_id=command_id,
                success=False,
                should_ack=False,
                event_type="recording.command_failed",
                detail=f"{command_id} failed by adapter",
            )
        return DeviceExecutionResult(
            command_id=command_id,
            success=True,
            should_ack=True,
            event_type="recording.command_executed",
            detail=f"{command_id} executed by adapter",
        )


class RaisingAdapter:
    """Adapter whose ``execute`` always raises (in-cycle non-connection fault)."""

    name = "raising"

    def capabilities(self) -> list[str]:
        return ["avatar_state", "audio_tts", "reminder_sync"]

    def execute(self, command: dict) -> DeviceExecutionResult:
        raise RuntimeError("adapter blew up while executing command")


class RecoveringTransportAdapter:
    """Adapter that raises ``DeviceTransportError`` (boundary/transport drop) for
    the first ``fail_times`` calls, then executes normally.

    Mirrors a bluetooth/serial stub that momentarily loses its transport but
    recovers. The error is a *connection* error, so the loop must enter
    ``RECONNECTING`` + backoff and, once the transport recovers, resume and
    execute the command — never silently downgrade or fake a live link.
    """

    name = "recovering_transport"

    def __init__(self, *, fail_times: int = 2) -> None:
        self.fail_times = fail_times
        self.attempts = 0
        self.executed_commands: list[str] = []

    def capabilities(self) -> list[str]:
        return ["avatar_state", "audio_tts", "reminder_sync"]

    def execute(self, command: dict) -> DeviceExecutionResult:
        command_id = str(command.get("command_id", "")).strip()
        if self.attempts < self.fail_times:
            self.attempts += 1
            raise DeviceTransportError(
                f"{self.name} transport dropped during execute (attempt {self.attempts})"
            )
        self.executed_commands.append(command_id)
        return DeviceExecutionResult(
            command_id=command_id,
            success=True,
            should_ack=True,
            event_type="recovering.command_executed",
            detail=f"{command_id} executed after transport recovered",
        )


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def state_changed_events(client: FakeDeviceClient) -> list[dict]:
    out: list[dict] = []
    for event in client.events:
        if event["type"] == "loop.state_changed":
            out.append(json.loads(event["detail"]))
    return out


def no_sleep(_seconds: float) -> None:
    return None


# --------------------------------------------------------------------------- #
# Tests
# --------------------------------------------------------------------------- #
class ControlLoopTests(unittest.TestCase):
    def test_normal_loop_runs_multiple_cycles_then_stops(self) -> None:
        client = FakeDeviceClient([make_command("c1"), make_command("c2")])
        adapter = RecordingAdapter()
        config = LoopConfig(poll_interval_ms=1, max_cycles=4, limit=20)
        loop = DeviceControlLoop(client, adapter, config=config, sleep=no_sleep)
        report = loop.run()

        self.assertEqual(LoopState.STOPPED, loop.state)
        self.assertEqual("max_cycles", report.stopped_reason)
        self.assertEqual(4, report.cycles)
        # Both commands executed and acked exactly once (queue drained).
        self.assertEqual(2, report.commands_executed)
        self.assertEqual(["c1", "c2"], adapter.executed_commands)
        self.assertEqual(
            [{"command_ids": ["c1", "c2"], "device_id": "prototype-device"}],
            client.ack_requests,
        )
        # No reconnect: clean POLLING -> STOPPED.
        states = [ev["state"] for ev in state_changed_events(client)]
        self.assertEqual("POLLING", states[0])
        self.assertEqual("STOPPED", states[-1])
        self.assertNotIn("RECONNECTING", states)

    def test_backend_unreachable_enters_reconnecting_then_recovers(self) -> None:
        client = FailingClient([make_command("c1")], fail_times=2)
        adapter = RecordingAdapter()
        config = LoopConfig(poll_interval_ms=1, max_cycles=2, limit=20)
        backoff = BackoffController(base_ms=1, max_ms=4, max_attempts=10)
        loop = DeviceControlLoop(client, adapter, config=config, backoff=backoff, sleep=no_sleep)
        report = loop.run()

        events = state_changed_events(client)
        states = [ev["state"] for ev in events]
        self.assertIn("RECONNECTING", states)
        # A POLLING and STOPPED must appear *after* the first RECONNECTING.
        first_reconnect = states.index("RECONNECTING")
        self.assertIn("POLLING", states[first_reconnect + 1 :])
        self.assertIn("STOPPED", states[first_reconnect + 1 :])
        self.assertEqual("max_cycles", report.stopped_reason)
        # Backoff was reported during the reconnect phase.
        reconnect_events = [ev for ev in events if ev["state"] == "RECONNECTING"]
        self.assertTrue(any(ev["backoff_ms"] is not None for ev in reconnect_events))
        # Recovered and eventually executed the command.
        self.assertGreaterEqual(report.reconnects, 1)
        self.assertEqual(["c1"], adapter.executed_commands)

    def test_max_reconnect_attempts_stops_without_faking_connection(self) -> None:
        client = FailingClient([make_command("c1")], fail_times=1000)
        adapter = RecordingAdapter()
        config = LoopConfig(poll_interval_ms=1, limit=20)
        backoff = BackoffController(base_ms=1, max_ms=4, max_attempts=3)
        loop = DeviceControlLoop(client, adapter, config=config, backoff=backoff, sleep=no_sleep)
        report = loop.run()

        self.assertEqual(LoopState.STOPPED, loop.state)
        self.assertEqual("max_reconnect_attempts", report.stopped_reason)
        states = [ev["state"] for ev in state_changed_events(client)]
        self.assertIn("RECONNECTING", states)
        self.assertEqual("STOPPED", states[-1])
        # Never claimed to be connected: no POLLING after the first RECONNECTING.
        first_reconnect = states.index("RECONNECTING")
        self.assertNotIn("POLLING", states[first_reconnect + 1 :])
        # Command was never executed because the backend stayed unreachable.
        self.assertEqual([], adapter.executed_commands)

    def test_command_failure_recorded_and_loop_continues(self) -> None:
        client = FakeDeviceClient([make_command("c-ok"), make_command("c-bad")])
        adapter = RecordingAdapter(fail_command_ids={"c-bad"})
        config = LoopConfig(poll_interval_ms=1, max_cycles=2, limit=20)
        loop = DeviceControlLoop(client, adapter, config=config, sleep=no_sleep)
        report = loop.run()

        # The failed command must NOT be acked; the good one is.
        acked_ids = [cid for req in client.ack_requests for cid in req["command_ids"]]
        self.assertIn("c-ok", acked_ids)
        self.assertNotIn("c-bad", acked_ids)
        # The loop completed its cycles without crashing.
        self.assertEqual(2, report.cycles)
        self.assertEqual(LoopState.STOPPED, loop.state)
        # The failure was recorded as an adapter command_failed event.
        self.assertTrue(any(e["type"] == "recording.command_failed" for e in client.events))
        self.assertGreaterEqual(report.commands_failed, 1)
        # No reconnect expected (this is not a connection error).
        states = [ev["state"] for ev in state_changed_events(client)]
        self.assertNotIn("RECONNECTING", states)

    def test_adapter_exception_recorded_as_cycle_failed_and_continues(self) -> None:
        client = FakeDeviceClient([make_command("c1")])
        adapter = RaisingAdapter()
        config = LoopConfig(poll_interval_ms=1, max_cycles=3, limit=20)
        loop = DeviceControlLoop(client, adapter, config=config, sleep=no_sleep)
        report = loop.run()

        # Loop kept going for all configured cycles; it did not crash.
        self.assertEqual(3, report.cycles)
        self.assertEqual(LoopState.STOPPED, loop.state)
        self.assertTrue(any(e["type"] == "loop.cycle_failed" for e in client.events))
        # Not a connection error, so no reconnect state.
        states = [ev["state"] for ev in state_changed_events(client)]
        self.assertNotIn("RECONNECTING", states)

    def test_state_changed_event_carries_is_mock_and_adapter(self) -> None:
        client = FakeDeviceClient([make_command("c1")])
        adapter = RecordingAdapter()
        config = LoopConfig(poll_interval_ms=1, max_cycles=1, limit=20)
        loop = DeviceControlLoop(client, adapter, config=config, sleep=no_sleep)
        loop.run()

        events = state_changed_events(client)
        self.assertTrue(events)
        for ev in events:
            self.assertIn("is_mock", ev)
            self.assertIn("adapter", ev)
            self.assertIn("device_id", ev)
            self.assertIsInstance(ev["is_mock"], bool)
        self.assertEqual("POLLING", events[0]["state"])
        self.assertEqual("prototype-device", events[0]["device_id"])

    def test_backoff_math_and_connection_classification(self) -> None:
        bc = BackoffController(base_ms=1000, max_ms=30000, factor=2, max_attempts=10)
        self.assertEqual(1000, bc.current_delay_ms())
        bc.register_attempt()
        self.assertEqual(2000, bc.current_delay_ms())
        bc.register_attempt()
        self.assertEqual(4000, bc.current_delay_ms())
        for _ in range(20):
            bc.register_attempt()
        self.assertEqual(30000, bc.current_delay_ms())  # capped at max
        self.assertTrue(bc.has_exceeded())  # attempts=22 >= 10
        bc.reset()
        self.assertEqual(0, bc.attempts)
        self.assertFalse(bc.has_exceeded())

        self.assertTrue(is_connection_error(urllib.error.URLError("x")))
        self.assertTrue(is_connection_error(TimeoutError()))
        self.assertTrue(is_connection_error(OSError("x")))
        self.assertFalse(is_connection_error(RuntimeError("x")))

    # -- Stage 3 supplementary boundary cases ------------------------------- #
    def test_max_cycles_zero_runs_no_cycles_and_stops(self) -> None:
        # A run window of 0 cycles must stop immediately without polling.
        client = FakeDeviceClient([make_command("c1")])
        adapter = RecordingAdapter()
        config = LoopConfig(poll_interval_ms=1, max_cycles=0, limit=20)
        loop = DeviceControlLoop(client, adapter, config=config, sleep=no_sleep)
        report = loop.run()

        self.assertEqual(0, report.cycles)
        self.assertEqual("max_cycles", report.stopped_reason)
        self.assertEqual(LoopState.STOPPED, loop.state)
        # Nothing was ever executed or acknowledged.
        self.assertEqual([], adapter.executed_commands)
        self.assertEqual([], client.ack_requests)
        states = [ev["state"] for ev in state_changed_events(client)]
        self.assertEqual(["POLLING", "STOPPED"], states)

    def test_duration_ms_zero_stops_immediately(self) -> None:
        # A zero-duration window must stop before any poll cycle executes.
        client = FakeDeviceClient([make_command("c1")])
        adapter = RecordingAdapter()
        config = LoopConfig(poll_interval_ms=1, duration_ms=0, limit=20)
        loop = DeviceControlLoop(client, adapter, config=config, sleep=no_sleep)
        report = loop.run()

        self.assertEqual(0, report.cycles)
        self.assertEqual("duration_ms", report.stopped_reason)
        self.assertEqual(LoopState.STOPPED, loop.state)
        self.assertEqual([], adapter.executed_commands)
        states = [ev["state"] for ev in state_changed_events(client)]
        self.assertEqual(["POLLING", "STOPPED"], states)

    def test_poll_interval_is_honored_between_cycles(self) -> None:
        # The configured poll_interval_ms must drive the inter-cycle sleep.
        client = FakeDeviceClient([make_command("c1"), make_command("c2")])
        adapter = RecordingAdapter()
        config = LoopConfig(poll_interval_ms=5000, max_cycles=2, limit=20)
        slept: list[float] = []

        def spy_sleep(seconds: float) -> None:
            slept.append(seconds)

        loop = DeviceControlLoop(client, adapter, config=config, sleep=spy_sleep)
        loop.run()
        # Exactly one sleep between the two cycles (5000ms -> 5.0s).
        self.assertEqual([5.0], slept)

    def test_is_mock_reflects_adapter_status_authoritatively(self) -> None:
        # is_mock must be taken from build_device_adapter_status (selected=http
        # -> is_mock=False), never inferred or faked by the loop. We patch the
        # status source the loop actually calls so the test stays independent of
        # the host environment's os.environ.
        fake_status = {
            "schema_version": "device_adapter.status.v1",
            "adapter": {
                "selected": "http",
                "status": "not_ready",
                "is_mock": False,
                "required_config": ["AI_COMPANION_DEVICE_HTTP_BASE_URL"],
                "missing_config": ["AI_COMPANION_DEVICE_HTTP_BASE_URL"],
                "supported_adapters": ["http", "mock"],
                "message": "Real device adapter is selected but required configuration is missing.",
            },
            "blocking": [],
        }
        with mock.patch(
            "tools.device_control_loop.build_device_adapter_status",
            return_value=fake_status,
        ):
            client = FakeDeviceClient([make_command("c1")])
            adapter = RecordingAdapter()
            config = LoopConfig(poll_interval_ms=1, max_cycles=1, limit=20)
            loop = DeviceControlLoop(client, adapter, config=config, sleep=no_sleep)
            self.assertFalse(loop.is_mock)
            loop.run()

        events = state_changed_events(client)
        self.assertTrue(events)
        for ev in events:
            self.assertFalse(ev["is_mock"])

    def test_sigint_graceful_shutdown_emits_final_stopped(self) -> None:
        # Simulate the SIGINT handler: request stop with emit=False, then the
        # main loop must exit and write the final loop.state_changed(STOPPED).
        client = FakeDeviceClient([make_command("c1")])
        adapter = RecordingAdapter()
        config = LoopConfig(poll_interval_ms=1, limit=20)
        captured: dict[str, DeviceControlLoop] = {}

        def interrupting_sleep(_seconds: float) -> None:
            captured["loop"].stop("sigint", emit=False)

        loop = DeviceControlLoop(client, adapter, config=config, sleep=interrupting_sleep)
        captured["loop"] = loop
        report = loop.run()

        self.assertEqual(LoopState.STOPPED, loop.state)
        self.assertEqual("sigint", report.stopped_reason)
        events = state_changed_events(client)
        states = [ev["state"] for ev in events]
        self.assertEqual("STOPPED", states[-1])
        # The final STOPPED event was emitted (not silently dropped) with the
        # sigint reason, and no POLLING was faked after the stop.
        self.assertEqual("sigint", events[-1]["detail"])
        self.assertGreaterEqual(report.events_emitted, 2)

    def test_backoff_caps_at_max_without_overflow(self) -> None:
        # After hitting the ceiling, the delay stays exactly max_ms no matter
        # how many attempts accrue (no integer overflow, no growth).
        bc = BackoffController(base_ms=1000, max_ms=30000, factor=2, max_attempts=10)
        for _ in range(50):
            bc.register_attempt()
        self.assertGreaterEqual(bc.attempts, 50)
        self.assertEqual(30000, bc.current_delay_ms())
        # The capped value is stable across further attempts.
        for _ in range(50):
            bc.register_attempt()
        self.assertEqual(30000, bc.current_delay_ms())
        self.assertTrue(bc.has_exceeded())

    # -- Stage 3: DeviceTransportError injection (adapter/boundary drop) -- #
    def test_device_transport_error_classified_as_connection_error(self) -> None:
        # A transport/boundary drop must be treated as a connection error so the
        # loop enters RECONNECTING + backoff. A non-connection fault must not.
        self.assertTrue(is_connection_error(DeviceTransportError("transport dropped")))
        self.assertTrue(is_connection_error(urllib.error.URLError("x")))
        self.assertFalse(is_connection_error(RuntimeError("x")))

    def test_device_transport_error_enters_reconnecting_then_recovers(self) -> None:
        # An adapter that drops its transport transiently must drive RECONNECTING,
        # then — once the transport recovers — resume POLLING and execute the
        # command. The loop must never silently downgrade or fake a live link.
        client = FakeDeviceClient([make_command("c1")])
        adapter = RecoveringTransportAdapter(fail_times=2)
        config = LoopConfig(poll_interval_ms=1, max_cycles=3, limit=20)
        backoff = BackoffController(base_ms=1, max_ms=4, max_attempts=10)
        loop = DeviceControlLoop(client, adapter, config=config, backoff=backoff, sleep=no_sleep)
        report = loop.run()

        events = state_changed_events(client)
        states = [ev["state"] for ev in events]
        self.assertIn("RECONNECTING", states)
        first_reconnect = states.index("RECONNECTING")
        # A POLLING and STOPPED must appear *after* the first RECONNECTING.
        self.assertIn("POLLING", states[first_reconnect + 1 :])
        self.assertIn("STOPPED", states[first_reconnect + 1 :])
        self.assertEqual("max_cycles", report.stopped_reason)
        self.assertGreaterEqual(report.reconnects, 1)
        # After the transport recovers, the command is actually executed (not
        # merely dropped or faked as connected).
        self.assertEqual(["c1"], adapter.executed_commands)

if __name__ == "__main__":
    unittest.main()
