# -*- coding: utf-8 -*-
"""Tests for Stage 3 device transports: BLE/serial stubs + disclosure."""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from services.device_adapters.base import (  # noqa: E402
    DeviceExecutionResult,
    DeviceTransportError,
)
from services.device_adapters.bluetooth import BluetoothStubAdapter  # noqa: E402
from services.device_adapters.factory import (  # noqa: E402
    DeviceAdapterConfigError,
    SUPPORTED_ADAPTERS,
    get_device_adapter,
)
from services.device_adapters.serial import SerialStubAdapter  # noqa: E402
from services.device_adapter_status import build_device_adapter_status  # noqa: E402


class BluetoothStubAdapterTests(unittest.TestCase):
    def test_name_and_capabilities(self) -> None:
        adapter = BluetoothStubAdapter()
        self.assertEqual("bluetooth_stub", adapter.name)
        self.assertEqual(["audio_tts", "avatar_state", "reminder_sync"], adapter.capabilities())

    def test_execute_valid_command_succeeds(self) -> None:
        adapter = BluetoothStubAdapter()
        result = adapter.execute(
            {
                "command_id": "bt-1",
                "type": "avatar_state",
                "payload": {"state": "speaking", "emotion": "friendly", "action": "idle_talk"},
            }
        )
        self.assertIsInstance(result, DeviceExecutionResult)
        self.assertTrue(result.success)
        self.assertTrue(result.should_ack)
        self.assertEqual("bt-1", result.command_id)
        self.assertEqual("bluetooth_stub.command_executed", result.event_type)
        self.assertIn("[bluetooth]", result.detail)

    def test_execute_unsupported_command_fails(self) -> None:
        adapter = BluetoothStubAdapter()
        result = adapter.execute({"command_id": "bt-2", "type": "shell_exec", "payload": {}})
        self.assertFalse(result.success)
        self.assertFalse(result.should_ack)
        self.assertEqual("bluetooth_stub.command_failed", result.event_type)

    def test_transport_drop_raises_device_transport_error(self) -> None:
        adapter = BluetoothStubAdapter()
        saved = dict(os.environ)
        os.environ["AI_COMPANION_DEVICE_SIMULATE_TRANSPORT_DROP"] = "true"
        try:
            with self.assertRaises(DeviceTransportError):
                adapter.execute({"command_id": "bt-3", "type": "avatar_state", "payload": {}})
        finally:
            os.environ.clear()
            os.environ.update(saved)


class SerialStubAdapterTests(unittest.TestCase):
    def test_name_and_capabilities(self) -> None:
        adapter = SerialStubAdapter()
        self.assertEqual("serial_stub", adapter.name)
        self.assertEqual(["audio_tts", "avatar_state", "reminder_sync"], adapter.capabilities())

    def test_execute_valid_command_succeeds(self) -> None:
        adapter = SerialStubAdapter()
        result = adapter.execute(
            {
                "command_id": "se-1",
                "type": "audio_tts",
                "payload": {"text": "hi", "voice": "default", "mode": "mock", "provider": "mock"},
            }
        )
        self.assertTrue(result.success)
        self.assertEqual("serial_stub.command_executed", result.event_type)
        self.assertIn("[serial]", result.detail)

    def test_transport_drop_raises_device_transport_error(self) -> None:
        adapter = SerialStubAdapter()
        saved = dict(os.environ)
        os.environ["AI_COMPANION_DEVICE_SIMULATE_TRANSPORT_DROP"] = "true"
        try:
            with self.assertRaises(DeviceTransportError):
                adapter.execute({"command_id": "se-2", "type": "avatar_state", "payload": {}})
        finally:
            os.environ.clear()
            os.environ.update(saved)


class DeviceAdapterStatusDisclosureTests(unittest.TestCase):
    def test_bluetooth_status_is_disclosed_stub(self) -> None:
        status = build_device_adapter_status({"AI_COMPANION_DEVICE_ADAPTER": "bluetooth"})
        adapter = status["adapter"]
        self.assertEqual("bluetooth", adapter["selected"])
        self.assertEqual("ready", adapter["status"])
        self.assertTrue(adapter["is_mock"])
        self.assertEqual("ble", adapter["transport"])
        self.assertIn("bluetooth", adapter["supported_adapters"])
        self.assertIn("serial", adapter["supported_adapters"])
        self.assertIn("http", adapter["supported_adapters"])
        self.assertIn("mock", adapter["supported_adapters"])
        self.assertIn("stub", adapter["message"].lower())

    def test_serial_status_is_disclosed_stub(self) -> None:
        status = build_device_adapter_status({"AI_COMPANION_DEVICE_ADAPTER": "serial"})
        adapter = status["adapter"]
        self.assertEqual("serial", adapter["selected"])
        self.assertTrue(adapter["is_mock"])
        self.assertEqual("serial", adapter["transport"])
        self.assertIn("stub", adapter["message"].lower())


class FactoryRejectsUnsupportedAdapterTests(unittest.TestCase):
    def test_factory_rejects_unknown_adapter_with_four_item_list(self) -> None:
        with self.assertRaises(DeviceAdapterConfigError) as error:
            get_device_adapter("lan")
        self.assertIn("unsupported device adapter: lan", str(error.exception))
        self.assertEqual(
            ["bluetooth", "http", "mock", "serial"],
            sorted(error.exception.supported_adapters),
        )

    def test_supported_adapters_constant_has_four_entries(self) -> None:
        self.assertEqual(
            ["bluetooth", "http", "mock", "serial"],
            sorted(SUPPORTED_ADAPTERS),
        )


if __name__ == "__main__":
    unittest.main()
