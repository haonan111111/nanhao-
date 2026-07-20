# -*- coding: utf-8 -*-
"""Tests for Stage 3 firmware upgrade path (state machine + API) (P0-4 / P1-2)."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from server import PrototypeHandler, STATE_FILE  # noqa: E402
from services.device_pairing import DeviceTrustLedger  # noqa: E402
from services.exceptions import FirmwareApplyError, FirmwareDescriptorError  # noqa: E402
from services.firmware_update import (  # noqa: E402
    FirmwareDescriptor,
    FirmwareManager,
    load_firmware_descriptor,
)

DESCRIPTOR = {
    "target_version": "1.2.0",
    "checksum": "abc123",
    "steps": ["download", "flash", "verify"],
}


class FirmwareStateMachineTests(unittest.TestCase):
    def test_descriptor_validates_required_fields(self) -> None:
        desc = FirmwareDescriptor.from_dict(dict(DESCRIPTOR))
        self.assertEqual("1.2.0", desc.target_version)
        with self.assertRaises(FirmwareDescriptorError):
            FirmwareDescriptor.from_dict({"checksum": "x", "steps": []})
        with self.assertRaises(FirmwareDescriptorError):
            FirmwareDescriptor.from_dict({"target_version": "1.0", "steps": []})

    def test_stage_then_apply_then_rollback(self) -> None:
        manager = FirmwareManager.from_state({})
        self.assertEqual("0.0.0", manager.snapshot()["current_version"])
        desc = FirmwareDescriptor.from_dict(dict(DESCRIPTOR))
        manager.stage(desc)
        self.assertEqual("staged", manager.snapshot()["stage"])
        manager.apply(desc)
        snap = manager.snapshot()
        self.assertEqual("applied", snap["stage"])
        self.assertEqual("1.2.0", snap["current_version"])
        self.assertEqual("1.2.0", snap["applied_version"])
        self.assertTrue(snap["rollback_available"])
        manager.rollback_to()
        after = manager.snapshot()
        self.assertEqual("0.0.0", after["current_version"])
        self.assertFalse(after["rollback_available"])
        self.assertEqual("idle", after["stage"])

    def test_apply_without_stage_raises(self) -> None:
        manager = FirmwareManager.from_state({})
        with self.assertRaises(FirmwareApplyError) as error:
            manager.apply(FirmwareDescriptor.from_dict(dict(DESCRIPTOR)))
        self.assertEqual("not_staged", error.exception.reason)


class FirmwareDescriptorSourceTests(unittest.TestCase):
    def test_no_source_raises(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(FirmwareDescriptorError) as error:
                load_firmware_descriptor(os.environ)
        self.assertEqual("no_source", error.exception.reason)

    def test_url_without_allow_network_raises(self) -> None:
        with patch.dict(
            os.environ,
            {"AI_COMPANION_FIRMWARE_DESCRIPTOR_URL": "http://example/fw.json"},
            clear=True,
        ):
            with self.assertRaises(FirmwareDescriptorError) as error:
                load_firmware_descriptor(os.environ)
        self.assertEqual("network_disabled", error.exception.reason)

    def test_file_source_loads(self) -> None:
        fd, name = tempfile.mkstemp(suffix=".json", prefix="fw_")
        os.write(fd, json.dumps(DESCRIPTOR).encode("utf-8"))
        os.close(fd)
        try:
            with patch.dict(
                os.environ,
                {"AI_COMPANION_FIRMWARE_DESCRIPTOR_FILE": name},
                clear=True,
            ):
                desc = load_firmware_descriptor(os.environ)
            self.assertEqual("1.2.0", desc.target_version)
        finally:
            os.unlink(name)

    def test_missing_file_source_raises(self) -> None:
        with patch.dict(
            os.environ,
            {"AI_COMPANION_FIRMWARE_DESCRIPTOR_FILE": "/no/such/file.json"},
            clear=True,
        ):
            with self.assertRaises(FirmwareDescriptorError) as error:
                load_firmware_descriptor(os.environ)
        self.assertEqual("file_missing", error.exception.reason)


class FirmwareApiTests(unittest.TestCase):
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
        self._descriptor_file = None

    def tearDown(self) -> None:
        DeviceTrustLedger.clear_default()
        if STATE_FILE.exists():
            STATE_FILE.unlink()
        if self._descriptor_file is not None and Path(self._descriptor_file).exists():
            Path(self._descriptor_file).unlink()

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

    def _write_descriptor(self, version="1.2.0"):
        fd, name = tempfile.mkstemp(suffix=".json", prefix="fw_")
        payload = {"target_version": version, "checksum": "abc123", "steps": ["x"]}
        os.write(fd, json.dumps(payload).encode("utf-8"))
        os.close(fd)
        self._descriptor_file = name
        return name

    def test_status_requires_pairing_403(self) -> None:
        status, data = self.request_json("/device/firmware/status?device_id=prototype-device")
        self.assertEqual(403, status)
        self.assertEqual("device_not_paired", data["error"])

    def test_check_requires_descriptor_source_400(self) -> None:
        self.pair()
        status, data = self.request_json(
            "/device/firmware/check",
            method="POST",
            payload={"device_id": "prototype-device"},
        )
        self.assertEqual(400, status)
        self.assertEqual("firmware_descriptor_invalid", data["error"])

    def test_full_upgrade_path(self) -> None:
        self.pair()
        desc_file = self._write_descriptor("1.2.0")
        with patch.dict(os.environ, {"AI_COMPANION_FIRMWARE_DESCRIPTOR_FILE": desc_file}):
            status, data = self.request_json(
                "/device/firmware/check",
                method="POST",
                payload={"device_id": "prototype-device"},
            )
            self.assertEqual(200, status)
            self.assertTrue(data["needs_upgrade"])
            self.assertEqual("1.2.0", data["target"])

            status, data = self.request_json(
                "/device/firmware/stage",
                method="POST",
                payload={"device_id": "prototype-device"},
            )
            self.assertEqual(200, status)
            self.assertEqual("staged", data["firmware_state"]["stage"])

            status, data = self.request_json(
                "/device/firmware/apply",
                method="POST",
                payload={"device_id": "prototype-device"},
            )
            self.assertEqual(200, status)
            self.assertEqual("applied", data["firmware_state"]["stage"])
            self.assertEqual("1.2.0", data["firmware_state"]["current_version"])
            self.assertTrue(data["firmware_state"]["rollback_available"])

            status, data = self.request_json(
                "/device/firmware/rollback",
                method="POST",
                payload={"device_id": "prototype-device"},
            )
            self.assertEqual(200, status)
            self.assertEqual("0.0.0", data["firmware_state"]["current_version"])
            self.assertFalse(data["firmware_state"]["rollback_available"])

    def test_apply_without_stage_409(self) -> None:
        self.pair()
        desc_file = self._write_descriptor("1.2.0")
        with patch.dict(os.environ, {"AI_COMPANION_FIRMWARE_DESCRIPTOR_FILE": desc_file}):
            status, data = self.request_json(
                "/device/firmware/apply",
                method="POST",
                payload={"device_id": "prototype-device"},
            )
            self.assertEqual(409, status)
            self.assertEqual("firmware_apply_failed", data["error"])


if __name__ == "__main__":
    unittest.main()
