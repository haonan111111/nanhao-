# -*- coding: utf-8 -*-
"""Tests for the hardware adapter boundary."""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch


BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from services.device_adapters.factory import DeviceAdapterConfigError, get_device_adapter  # noqa: E402
from services.device_adapters.mock import MockDeviceAdapter  # noqa: E402


class DeviceAdapterTests(unittest.TestCase):
    def test_mock_adapter_reports_command_capabilities(self) -> None:
        adapter = MockDeviceAdapter()

        self.assertEqual("mock_device", adapter.name)
        self.assertEqual(["audio_tts", "avatar_state", "reminder_sync"], adapter.capabilities())

    def test_mock_adapter_executes_supported_command(self) -> None:
        adapter = MockDeviceAdapter()

        result = adapter.execute(
            {
                "command_id": "cmd-1",
                "type": "avatar_state",
                "payload": {"state": "speaking", "emotion": "happy", "action": "wave"},
            }
        )

        self.assertTrue(result.success)
        self.assertTrue(result.should_ack)
        self.assertEqual("cmd-1", result.command_id)
        self.assertEqual("mock_device.command_executed", result.event_type)
        self.assertIn("avatar_state", result.detail)

    def test_mock_adapter_does_not_ack_unsupported_command(self) -> None:
        adapter = MockDeviceAdapter()

        result = adapter.execute({"command_id": "cmd-2", "type": "unknown", "payload": {}})

        self.assertFalse(result.success)
        self.assertFalse(result.should_ack)
        self.assertEqual("cmd-2", result.command_id)
        self.assertEqual("mock_device.command_failed", result.event_type)
        self.assertIn("unsupported command type", result.detail)

    def test_factory_defaults_to_mock_adapter(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            adapter = get_device_adapter()

        self.assertIsInstance(adapter, MockDeviceAdapter)

    def test_factory_rejects_unsupported_adapter_name(self) -> None:
        with patch.dict(os.environ, {"AI_COMPANION_DEVICE_ADAPTER": "serial"}, clear=True):
            with self.assertRaises(DeviceAdapterConfigError) as error:
                get_device_adapter()

        self.assertIn("unsupported device adapter: serial", str(error.exception))
        self.assertEqual(["mock"], error.exception.supported_adapters)


if __name__ == "__main__":
    unittest.main()
