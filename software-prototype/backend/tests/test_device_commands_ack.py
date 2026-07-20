# -*- coding: utf-8 -*-
"""Tests for Stage 3 command acknowledgement / nack / ack-timeout (P0-3)."""

from __future__ import annotations

import json
import os
import sys
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from server import PrototypeHandler  # noqa: E402
from services.device_pairing import DeviceTrustLedger  # noqa: E402


AVATAR_PAYLOAD = {"state": "speaking", "emotion": "friendly", "action": "idle_talk"}


class DeviceCommandAckApiTests(unittest.TestCase):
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
        self.request_json("/device/commands", method="DELETE")

    def tearDown(self) -> None:
        DeviceTrustLedger.clear_default()
        self.request_json("/device/commands", method="DELETE")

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

    def pair(self):
        status, data = self.request_json(
            "/device/pair", method="POST", payload={"device_id": "prototype-device"}
        )
        self.assertEqual(200, status)
        token = data["pairing_token"]
        status, data = self.request_json(
            "/device/pair/confirm",
            method="POST",
            payload={"device_id": "prototype-device", "token": token},
        )
        self.assertEqual(200, status)

    def test_nack_removes_command_and_records_event(self) -> None:
        self.pair()
        status, created = self.request_json(
            "/device/commands",
            method="POST",
            payload={"command_id": "nack-1", "type": "avatar_state", "payload": AVATAR_PAYLOAD},
        )
        self.assertEqual(200, status)
        command_id = created["item"]["command_id"]

        status, nacked = self.request_json(
            "/device/commands/nack",
            method="POST",
            payload={"command_ids": [command_id], "device_id": "prototype-device"},
        )
        self.assertEqual(200, status)
        self.assertEqual("device.commands.nack.v1", nacked["schema_version"])
        self.assertEqual(
            [command_id], [c["command_id"] for c in nacked["nacked"]]
        )

        status, pending = self.request_json("/device/commands/pending")
        self.assertEqual(200, status)
        self.assertNotIn(command_id, [c["command_id"] for c in pending["items"]])

        status, diag = self.request_json("/diagnostics")
        last = diag["device_events"]["last_event"]
        self.assertIsNotNone(last)
        self.assertEqual("command.nack", last["kind"])

    def test_ack_removes_command(self) -> None:
        self.pair()
        status, created = self.request_json(
            "/device/commands",
            method="POST",
            payload={"command_id": "ack-1", "type": "avatar_state", "payload": AVATAR_PAYLOAD},
        )
        self.assertEqual(200, status)
        command_id = created["item"]["command_id"]
        status, pending = self.request_json("/device/commands/pending")
        self.assertIn(command_id, [c["command_id"] for c in pending["items"]])
        status, acked = self.request_json(
            "/device/commands/ack",
            method="POST",
            payload={"command_ids": [command_id], "device_id": "prototype-device"},
        )
        self.assertEqual(200, status)
        status, pending = self.request_json("/device/commands/pending")
        self.assertNotIn(command_id, [c["command_id"] for c in pending["items"]])

    def test_expired_command_is_dropped_and_recorded(self) -> None:
        self.pair()
        status, created = self.request_json(
            "/device/commands",
            method="POST",
            payload={"command_id": "exp-1", "ttl_ms": 1, "type": "avatar_state", "payload": AVATAR_PAYLOAD},
        )
        self.assertEqual(200, status)
        time.sleep(0.02)
        status, pending = self.request_json("/device/commands/pending")
        self.assertEqual(200, status)
        self.assertEqual([], pending["items"])
        self.assertEqual(
            [{"command_id": "exp-1", "reason": "expired"}],
            pending["dropped"],
        )
        status, diag = self.request_json("/diagnostics")
        last = diag["device_events"]["last_event"]
        self.assertIsNotNone(last)
        self.assertEqual("command.expired", last["kind"])

    def test_ack_timeout_drops_delivered_command(self) -> None:
        self.pair()
        with patch.dict(os.environ, {"AI_COMPANION_DEVICE_ACK_TIMEOUT_MS": "1"}):
            status, created = self.request_json(
                "/device/commands",
                method="POST",
                payload={"command_id": "to-1", "type": "avatar_state", "payload": AVATAR_PAYLOAD},
            )
            self.assertEqual(200, status)
            # First pending GET delivers the command (sets last_delivered_at).
            status, pending = self.request_json("/device/commands/pending")
            self.assertEqual(200, status)
            self.assertEqual("to-1", pending["items"][0]["command_id"])
            time.sleep(0.02)
            # Second pending GET: past the 1ms ack-timeout window -> ack_timeout.
            status, pending = self.request_json("/device/commands/pending")
            self.assertEqual(200, status)
            self.assertEqual([], pending["items"])
            self.assertEqual(
                [{"command_id": "to-1", "reason": "ack_timeout"}],
                pending["dropped"],
            )
        status, diag = self.request_json("/diagnostics")
        last = diag["device_events"]["last_event"]
        self.assertIsNotNone(last)
        self.assertEqual("command.ack_timeout", last["kind"])


if __name__ == "__main__":
    unittest.main()
