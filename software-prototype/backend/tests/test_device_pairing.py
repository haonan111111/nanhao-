# -*- coding: utf-8 -*-
"""Tests for Stage 3 device pairing + trust ledger (P0-2)."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

# Ensure the tests dir is importable so we can reuse the canonical Stage-8
# harness isolation helpers (harness_base.isolate_runtime /
# clear_ai_companion_env, qa_fault_inject.reset_singletons_and_state) to harden
# the device-pairing API tests against the flaky 403/423 (shared key / shared
# pairing-state leakage).
TESTS_DIR = Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

from server import PrototypeHandler  # noqa: E402
from harness_base import clear_ai_companion_env, isolate_runtime  # noqa: E402
from qa_fault_inject import reset_singletons_and_state  # noqa: E402
from services.device_pairing import (  # noqa: E402
    DeviceTrustLedger,
    DeviceTrustRecord,
    hash_token,
)
from services.exceptions import PairingError  # noqa: E402


def _tmp_ledger_path() -> Path:
    fd, name = tempfile.mkstemp(suffix=".json", prefix="trust_")
    os.close(fd)
    os.unlink(name)
    return Path(name)


class DeviceTrustLedgerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.path = _tmp_ledger_path()

    def tearDown(self) -> None:
        if self.path.exists():
            self.path.unlink()

    def test_issue_then_confirm_marks_device_paired(self) -> None:
        ledger = DeviceTrustLedger.load(self.path)
        self.assertFalse(ledger.is_device_paired("dev-1"))
        token = "one-time-token"
        ledger.issue_pairing("dev-1", hash_token(token))
        self.assertFalse(ledger.is_device_paired("dev-1"))
        record = ledger.confirm_pairing("dev-1", token)
        self.assertEqual("active", record.status)
        self.assertTrue(ledger.is_device_paired("dev-1"))

    def test_confirm_with_wrong_token_raises(self) -> None:
        ledger = DeviceTrustLedger.load(self.path)
        ledger.issue_pairing("dev-1", hash_token("correct"))
        with self.assertRaises(PairingError) as error:
            ledger.confirm_pairing("dev-1", "wrong")
        self.assertEqual("token_mismatch", error.exception.reason)
        self.assertFalse(ledger.is_device_paired("dev-1"))

    def test_confirm_without_pending_raises(self) -> None:
        ledger = DeviceTrustLedger.load(self.path)
        with self.assertRaises(PairingError) as error:
            ledger.confirm_pairing("dev-1", "any")
        self.assertEqual("no_pending_pairing", error.exception.reason)

    def test_confirm_expired_token_raises(self) -> None:
        ledger = DeviceTrustLedger.load(self.path)
        token = "slow-token"
        ledger.issue_pairing("dev-1", hash_token(token))
        saved = dict(os.environ)
        os.environ["AI_COMPANION_DEVICE_PAIR_TOKEN_TTL_MS"] = "1"
        try:
            time.sleep(0.01)
            with self.assertRaises(PairingError) as error:
                ledger.confirm_pairing("dev-1", token)
            self.assertEqual("token_expired", error.exception.reason)
        finally:
            os.environ.clear()
            os.environ.update(saved)

    def test_unpair_revokes_and_is_not_paired(self) -> None:
        ledger = DeviceTrustLedger.load(self.path)
        token = "tok"
        ledger.issue_pairing("dev-1", hash_token(token))
        ledger.confirm_pairing("dev-1", token)
        self.assertTrue(ledger.is_device_paired("dev-1"))
        ledger.unpair("dev-1")
        self.assertFalse(ledger.is_device_paired("dev-1"))

    def test_trust_summary_never_exposes_token(self) -> None:
        ledger = DeviceTrustLedger.load(self.path)
        token = "secret"
        ledger.issue_pairing("dev-1", hash_token(token))
        ledger.confirm_pairing("dev-1", token)
        summary = ledger.trust_summary()
        self.assertEqual("device_trust.v1", summary["schema_version"])
        # issue_pairing appends a `pending` record; confirm_pairing appends
        # an `active` record (append-only ledger) -> 2 total records.
        self.assertEqual(2, summary["record_count"])
        self.assertEqual(
            ["dev-1"], [d["device_id"] for d in summary["paired_devices"]]
        )
        self.assertNotIn("token_hash", summary)

    def test_ledger_persists_across_loads(self) -> None:
        ledger = DeviceTrustLedger.load(self.path)
        token = "persist"
        ledger.issue_pairing("dev-1", hash_token(token))
        ledger.confirm_pairing("dev-1", token)
        reloaded = DeviceTrustLedger.load(self.path)
        self.assertTrue(reloaded.is_device_paired("dev-1"))
        latest = reloaded._latest("dev-1")
        assert latest is not None
        self.assertEqual(hash_token(token), latest.token_hash)


class DevicePairingApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        # Isolate the runtime (state / device-trust / MASTER KEY) so the shared
        # server never depends on the locked shared runtime-data/master.key that
        # caused the flaky 423 key_locked, and never shares pairing state with
        # other test modules (the root cause of the intermittent 403/423). A
        # fresh temp key is device-only (unlocked) -- deterministically avoiding
        # the 423 -- while the temp trust ledger prevents cross-test pairing
        # state leakage that flipped the 403 gate.
        cls._runtime_tmp = Path(tempfile.mkdtemp(prefix="qa_pairing_"))
        isolate_runtime(cls._runtime_tmp)
        clear_ai_companion_env()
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
        reset_singletons_and_state()
        # Ensure each test starts from a truly empty pairing state: the
        # in-memory singleton is cleared above, but the server re-reads the
        # on-disk trust ledger on the next request, so wipe the isolated file
        # too (defensive against leftover records from a prior test that would
        # otherwise make an unpaired device look paired and flip the 403 gate).
        trust_file = DeviceTrustLedger.DEFAULT_TRUST_FILE
        if trust_file and trust_file.exists():
            try:
                trust_file.unlink()
            except OSError:
                pass

    def tearDown(self) -> None:
        DeviceTrustLedger.clear_default()
        reset_singletons_and_state()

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

    def pair(self, device_id="prototype-device"):
        status, data = self.request_json(
            "/device/pair", method="POST", payload={"device_id": device_id}
        )
        self.assertEqual(200, status)
        token = data["pairing_token"]
        status, data = self.request_json(
            "/device/pair/confirm",
            method="POST",
            payload={"device_id": device_id, "token": token},
        )
        self.assertEqual(200, status)
        self.assertTrue(data["paired"])

    def test_command_requires_pairing_returns_403(self) -> None:
        status, data = self.request_json(
            "/device/commands",
            method="POST",
            payload={
                "type": "avatar_state",
                "payload": {"state": "speaking", "emotion": "friendly", "action": "idle_talk"},
            },
        )
        self.assertEqual(403, status)
        self.assertEqual("device_not_paired", data["error"])

    def test_pair_then_command_succeeds(self) -> None:
        self.pair()
        status, data = self.request_json(
            "/device/commands",
            method="POST",
            payload={
                "type": "avatar_state",
                "payload": {"state": "speaking", "emotion": "friendly", "action": "idle_talk"},
            },
        )
        self.assertEqual(200, status)
        self.assertIn("command_id", data["item"])

    def test_pair_confirm_bad_token_400(self) -> None:
        self.request_json("/device/pair", method="POST", payload={"device_id": "dev-x"})
        status, data = self.request_json(
            "/device/pair/confirm",
            method="POST",
            payload={"device_id": "dev-x", "token": "wrong"},
        )
        self.assertEqual(400, status)
        self.assertEqual("pairing_token_invalid", data["error"])

    def test_trust_endpoint_returns_summary(self) -> None:
        self.pair("dev-y")
        status, data = self.request_json("/device/trust")
        self.assertEqual(200, status)
        self.assertEqual("device_trust.v1", data["schema_version"])
        self.assertIn("dev-y", [d["device_id"] for d in data["paired_devices"]])


if __name__ == "__main__":
    unittest.main()
