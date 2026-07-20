# -*- coding: utf-8 -*-
"""Tests for Stage 3 device-communication observability (events + diagnostics)."""

from __future__ import annotations

import json
import sys
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from server import PrototypeHandler, STATE_FILE, _record_loop_state_event  # noqa: E402
from services.device_pairing import DeviceTrustLedger  # noqa: E402
from services.event_log import (  # noqa: E402
    device_event_count,
    latest_device_event,
    record_device_event,
)


class DeviceEventRingBufferTests(unittest.TestCase):
    def test_record_and_count_and_latest(self) -> None:
        state: dict = {"deviceCommEvents": []}
        record_device_event(state, "transport_downgrade", reason="link lost", device_id="d1")
        record_device_event(state, "reconnect_exhausted", reason="max", device_id="d1")
        self.assertEqual(2, device_event_count(state))
        latest = latest_device_event(state)
        assert latest is not None
        self.assertEqual("reconnect_exhausted", latest["kind"])
        self.assertNotIn("token", latest)

    def test_ring_buffer_caps_at_ten(self) -> None:
        state: dict = {"deviceCommEvents": []}
        for i in range(15):
            record_device_event(state, f"kind-{i}")
        self.assertEqual(10, device_event_count(state))
        latest = latest_device_event(state)
        assert latest is not None
        self.assertEqual("kind-14", latest["kind"])

    def test_no_token_leak_in_any_record(self) -> None:
        state: dict = {"deviceCommEvents": []}
        record_device_event(state, "command.nack", device_id="d1")
        for record in state["deviceCommEvents"]:
            self.assertNotIn("token", str(record))


class LoopStateEventDerivationTests(unittest.TestCase):
    def test_reconnecting_derives_transport_downgrade(self) -> None:
        state: dict = {"deviceCommEvents": []}
        detail = json.dumps({"state": "RECONNECTING", "detail": "link dropped"})
        _record_loop_state_event(
            state,
            {"type": "loop.state_changed", "detail": detail, "device_id": "d1"},
        )
        latest = latest_device_event(state)
        assert latest is not None
        self.assertEqual("transport_downgrade", latest["kind"])

    def test_stopped_with_max_reconnect_derives_reconnect_exhausted(self) -> None:
        state: dict = {"deviceCommEvents": []}
        detail = json.dumps({"state": "STOPPED", "detail": "max_reconnect_attempts reached"})
        _record_loop_state_event(
            state,
            {"type": "loop.state_changed", "detail": detail, "device_id": "d1"},
        )
        latest = latest_device_event(state)
        assert latest is not None
        self.assertEqual("reconnect_exhausted", latest["kind"])


class DeviceEventsDiagnosticsApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), PrototypeHandler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base_url = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.thread.join(timeout=2)
        cls.server.server_close()

    def setUp(self) -> None:
        DeviceTrustLedger.clear_default()
        if STATE_FILE.exists():
            STATE_FILE.unlink()

    def tearDown(self) -> None:
        DeviceTrustLedger.clear_default()
        if STATE_FILE.exists():
            STATE_FILE.unlink()

    def request_json(self, path, *, method="GET", payload=None):
        body = None
        if payload is not None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = Request(
            f"{self.base_url}{path}",
            data=body,
            headers={"Content-Type": "application/json; charset=utf-8"},
            method=method,
        )
        try:
            with urlopen(request, timeout=5) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    def test_diagnostics_exposes_device_events_block(self) -> None:
        status, data = self.request_json("/diagnostics")
        self.assertEqual(200, status)
        self.assertIn("device_events", data)
        self.assertIn("last_event", data["device_events"])
        self.assertIn("count", data["device_events"])
        self.assertEqual(data["device_events"]["count"], data["counts"]["device_events"])

    def test_loop_state_changed_derives_currated_event(self) -> None:
        detail = json.dumps({"state": "RECONNECTING", "detail": "link dropped"})
        status, _ = self.request_json(
            "/device/events",
            method="POST",
            payload={
                "type": "loop.state_changed",
                "device_id": "prototype-device",
                "detail": detail,
            },
        )
        self.assertEqual(200, status)
        status, diag = self.request_json("/diagnostics")
        last = diag["device_events"]["last_event"]
        self.assertIsNotNone(last)
        self.assertEqual("transport_downgrade", last["kind"])
        self.assertEqual(1, diag["device_events"]["count"])


if __name__ == "__main__":
    unittest.main()
