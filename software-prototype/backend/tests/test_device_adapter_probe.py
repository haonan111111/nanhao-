# -*- coding: utf-8 -*-
"""Tests for the device adapter probe tool."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


BACKEND_DIR = Path(__file__).resolve().parents[1]
ROOT = BACKEND_DIR.parent
PROBE_MODULE = BACKEND_DIR / "tools" / "device_adapter_probe.py"
PROBE_SCRIPT = ROOT / "scripts" / "Probe-DeviceAdapter.ps1"


class FakeDeviceEndpointHandler(BaseHTTPRequestHandler):
    response_status = 200
    response_body: dict[str, object] | str = {"ok": True, "detail": "executed"}
    captured_authorization = ""
    captured_payload: dict[str, object] = {}

    def log_message(self, format: str, *args: object) -> None:
        return

    def do_POST(self) -> None:
        content_length = int(self.headers.get("Content-Length", "0") or "0")
        raw_body = self.rfile.read(content_length).decode("utf-8")
        type(self).captured_authorization = self.headers.get("Authorization", "")
        type(self).captured_payload = json.loads(raw_body)

        body = type(self).response_body
        raw_response = body if isinstance(body, str) else json.dumps(body)
        self.send_response(type(self).response_status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.end_headers()
        self.wfile.write(raw_response.encode("utf-8"))


class DeviceAdapterProbeTests(unittest.TestCase):
    def load_probe_module(self):
        self.assertTrue(PROBE_MODULE.exists(), "device_adapter_probe.py should exist")
        spec = importlib.util.spec_from_file_location("device_adapter_probe", PROBE_MODULE)
        self.assertIsNotNone(spec)
        self.assertIsNotNone(spec.loader)
        module = importlib.util.module_from_spec(spec)
        sys.path.insert(0, str(BACKEND_DIR))
        try:
            spec.loader.exec_module(module)
        finally:
            sys.path.remove(str(BACKEND_DIR))
        return module

    def run_probe_script(self) -> subprocess.CompletedProcess[str]:
        self.assertTrue(PROBE_SCRIPT.exists(), "Probe-DeviceAdapter.ps1 should exist")
        return subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(PROBE_SCRIPT),
                "-EnvFile",
                str(ROOT / ".env.example"),
            ],
            cwd=ROOT,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=30,
            check=False,
        )

    def test_mock_probe_returns_ready_without_network(self) -> None:
        probe = self.load_probe_module()

        exit_code, result = probe.run_probe(allow_network=False, env={})

        self.assertEqual(0, exit_code)
        self.assertEqual("device_adapter.probe.v1", result["schema_version"])
        self.assertEqual("ready", result["status"])
        self.assertEqual("mock", result["adapter"]["selected"])
        self.assertEqual("mock_device", result["adapter"]["name"])
        self.assertFalse(result["network_attempted"])
        self.assertTrue(result["execution"]["success"])
        self.assertTrue(result["execution"]["should_ack"])

    def test_http_probe_requires_explicit_network_permission(self) -> None:
        probe = self.load_probe_module()

        exit_code, result = probe.run_probe(
            allow_network=False,
            env={
                "AI_COMPANION_DEVICE_ADAPTER": "http",
                "AI_COMPANION_DEVICE_HTTP_BASE_URL": "http://127.0.0.1:9",
                "AI_COMPANION_DEVICE_HTTP_TOKEN": "secret-token",
            },
        )

        self.assertEqual(3, exit_code)
        self.assertEqual("network_not_allowed", result["status"])
        self.assertFalse(result["network_attempted"])
        self.assertNotIn("secret-token", json.dumps(result, ensure_ascii=False))

    def test_http_probe_reports_missing_config_without_network(self) -> None:
        probe = self.load_probe_module()

        exit_code, result = probe.run_probe(
            allow_network=True,
            env={"AI_COMPANION_DEVICE_ADAPTER": "http"},
        )

        self.assertEqual(2, exit_code)
        self.assertEqual("blocked", result["status"])
        self.assertFalse(result["network_attempted"])
        self.assertIn("AI_COMPANION_DEVICE_HTTP_BASE_URL", result["adapter"]["missing_config"])

    def test_allowed_http_probe_executes_supplier_endpoint_without_leaking_token(self) -> None:
        probe = self.load_probe_module()
        FakeDeviceEndpointHandler.response_status = 200
        FakeDeviceEndpointHandler.response_body = {"ok": True, "detail": "probe executed"}
        server = ThreadingHTTPServer(("127.0.0.1", 0), FakeDeviceEndpointHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            exit_code, result = probe.run_probe(
                allow_network=True,
                env={
                    "AI_COMPANION_DEVICE_ADAPTER": "http",
                    "AI_COMPANION_DEVICE_HTTP_BASE_URL": f"http://127.0.0.1:{server.server_port}",
                    "AI_COMPANION_DEVICE_HTTP_TOKEN": "secret-token",
                    "AI_COMPANION_DEVICE_HTTP_TIMEOUT": "2",
                },
            )
        finally:
            server.shutdown()
            thread.join(timeout=2)
            server.server_close()

        self.assertEqual(0, exit_code)
        self.assertEqual("ready", result["status"])
        self.assertTrue(result["network_attempted"])
        self.assertEqual("http", result["adapter"]["selected"])
        self.assertEqual("http_device", result["adapter"]["name"])
        self.assertEqual("probe executed", result["execution"]["detail"])
        self.assertEqual("Bearer secret-token", FakeDeviceEndpointHandler.captured_authorization)
        self.assertEqual("device-adapter-probe", FakeDeviceEndpointHandler.captured_payload["command_id"])
        self.assertEqual("avatar_state", FakeDeviceEndpointHandler.captured_payload["type"])
        self.assertNotIn("secret-token", json.dumps(result, ensure_ascii=False))

    def test_http_probe_reports_supplier_failure_without_ack(self) -> None:
        probe = self.load_probe_module()
        FakeDeviceEndpointHandler.response_status = 200
        FakeDeviceEndpointHandler.response_body = {"ok": False, "detail": "device busy"}
        server = ThreadingHTTPServer(("127.0.0.1", 0), FakeDeviceEndpointHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            exit_code, result = probe.run_probe(
                allow_network=True,
                env={
                    "AI_COMPANION_DEVICE_ADAPTER": "http",
                    "AI_COMPANION_DEVICE_HTTP_BASE_URL": f"http://127.0.0.1:{server.server_port}",
                },
            )
        finally:
            server.shutdown()
            thread.join(timeout=2)
            server.server_close()

        self.assertEqual(4, exit_code)
        self.assertEqual("failed", result["status"])
        self.assertTrue(result["network_attempted"])
        self.assertFalse(result["execution"]["success"])
        self.assertFalse(result["execution"]["should_ack"])
        self.assertIn("device busy", result["execution"]["detail"])

    def test_probe_device_adapter_script_passes_default_mock_config(self) -> None:
        completed = self.run_probe_script()

        self.assertEqual(0, completed.returncode, completed.stdout)
        self.assertIn('"schema_version": "device_adapter.probe.v1"', completed.stdout)
        self.assertIn('"selected": "mock"', completed.stdout)
        self.assertIn('"network_attempted": false', completed.stdout)


if __name__ == "__main__":
    unittest.main()
