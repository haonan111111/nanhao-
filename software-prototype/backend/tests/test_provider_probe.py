# -*- coding: utf-8 -*-
"""Tests for the LLM provider connectivity probe."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


BACKEND_DIR = Path(__file__).resolve().parents[1]
ROOT = BACKEND_DIR.parent
PROBE_MODULE = BACKEND_DIR / "tools" / "provider_probe.py"
PROBE_SCRIPT = ROOT / "scripts" / "Probe-Provider.ps1"


class FakeOpenAICompatibleHandler(BaseHTTPRequestHandler):
    response_status = 200
    response_body: dict[str, object] | str = {
        "choices": [
            {
                "message": {
                    "content": json.dumps(
                        {
                            "text": "probe ok",
                            "tts_text": "probe ok",
                            "display_text": "probe ok",
                            "intent": "probe",
                            "emotion": "neutral",
                            "action": "confirm",
                        }
                    )
                }
            }
        ]
    }
    captured_authorization = ""
    captured_payload: dict[str, object] = {}

    def log_message(self, format: str, *args: object) -> None:
        return

    def do_POST(self) -> None:
        content_length = int(self.headers.get("Content-Length", "0"))
        raw_body = self.rfile.read(content_length).decode("utf-8")
        type(self).captured_authorization = self.headers.get("Authorization", "")
        type(self).captured_payload = json.loads(raw_body)

        body = type(self).response_body
        if isinstance(body, str):
            raw_response = body
        else:
            raw_response = json.dumps(body)
        self.send_response(type(self).response_status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.end_headers()
        self.wfile.write(raw_response.encode("utf-8"))


class ProviderProbeTests(unittest.TestCase):
    def load_probe_module(self):
        self.assertTrue(PROBE_MODULE.exists(), "provider_probe.py should exist")
        spec = importlib.util.spec_from_file_location("provider_probe", PROBE_MODULE)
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
        self.assertTrue(PROBE_SCRIPT.exists(), "Probe-Provider.ps1 should exist")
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
        provider_probe = self.load_probe_module()

        exit_code, result = provider_probe.run_probe(
            allow_network=False,
            probe_text="hello probe",
            env={},
        )

        self.assertEqual(0, exit_code)
        self.assertEqual("provider.probe.v1", result["schema_version"])
        self.assertEqual("ready", result["status"])
        self.assertEqual("mock", result["provider"]["selected"])
        self.assertFalse(result["network_attempted"])
        self.assertIn("text", result["reply_fields"])

    def test_env_file_loader_accepts_utf8_bom_on_first_key(self) -> None:
        provider_probe = self.load_probe_module()
        with tempfile.TemporaryDirectory() as temp_dir:
            env_file = Path(temp_dir) / ".env"
            env_file.write_text(
                "AI_COMPANION_LLM_PROVIDER=doubao\nAI_COMPANION_DOUBAO_MODEL=probe-model\n",
                encoding="utf-8-sig",
            )

            values = provider_probe.load_env_file(env_file)

        self.assertEqual("doubao", values["AI_COMPANION_LLM_PROVIDER"])
        self.assertEqual("probe-model", values["AI_COMPANION_DOUBAO_MODEL"])

    def test_real_provider_requires_explicit_network_permission(self) -> None:
        provider_probe = self.load_probe_module()

        exit_code, result = provider_probe.run_probe(
            allow_network=False,
            probe_text="hello probe",
            env={
                "AI_COMPANION_LLM_PROVIDER": "doubao",
                "AI_COMPANION_DOUBAO_API_BASE": "http://127.0.0.1:9/v1",
                "AI_COMPANION_DOUBAO_API_KEY": "secret-value",
                "AI_COMPANION_DOUBAO_MODEL": "probe-model",
            },
        )

        self.assertEqual(3, exit_code)
        self.assertEqual("network_not_allowed", result["status"])
        self.assertFalse(result["network_attempted"])
        self.assertNotIn("secret-value", json.dumps(result, ensure_ascii=False))

    def test_missing_real_provider_config_blocks_without_network(self) -> None:
        provider_probe = self.load_probe_module()

        exit_code, result = provider_probe.run_probe(
            allow_network=True,
            probe_text="hello probe",
            env={
                "AI_COMPANION_LLM_PROVIDER": "doubao",
                "AI_COMPANION_DOUBAO_API_KEY": "secret-value",
            },
        )

        self.assertEqual(2, exit_code)
        self.assertEqual("blocked", result["status"])
        self.assertFalse(result["network_attempted"])
        self.assertIn("AI_COMPANION_DOUBAO_API_BASE", result["provider"]["missing_config"])
        self.assertIn("AI_COMPANION_DOUBAO_MODEL", result["provider"]["missing_config"])
        self.assertNotIn("secret-value", json.dumps(result, ensure_ascii=False))

    def test_allowed_network_probe_uses_openai_compatible_endpoint_without_leaking_secret(self) -> None:
        provider_probe = self.load_probe_module()
        FakeOpenAICompatibleHandler.response_status = 200
        FakeOpenAICompatibleHandler.response_body = {
            "choices": [
                {
                    "message": {
                        "content": json.dumps(
                            {
                                "text": "probe ok",
                                "tts_text": "probe ok",
                                "display_text": "probe ok",
                                "intent": "probe",
                                "emotion": "neutral",
                                "action": "confirm",
                            }
                        )
                    }
                }
            ]
        }
        server = ThreadingHTTPServer(("127.0.0.1", 0), FakeOpenAICompatibleHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            exit_code, result = provider_probe.run_probe(
                allow_network=True,
                probe_text="hello probe",
                env={
                    "AI_COMPANION_LLM_PROVIDER": "doubao",
                    "AI_COMPANION_DOUBAO_API_BASE": f"http://127.0.0.1:{server.server_port}/v1",
                    "AI_COMPANION_DOUBAO_API_KEY": "secret-value",
                    "AI_COMPANION_DOUBAO_MODEL": "probe-model",
                },
            )
        finally:
            server.shutdown()
            thread.join(timeout=2)
            server.server_close()

        self.assertEqual(0, exit_code)
        self.assertEqual("ready", result["status"])
        self.assertTrue(result["network_attempted"])
        self.assertEqual("Bearer secret-value", FakeOpenAICompatibleHandler.captured_authorization)
        self.assertEqual("probe-model", FakeOpenAICompatibleHandler.captured_payload["model"])
        self.assertNotIn("secret-value", json.dumps(result, ensure_ascii=False))

    def test_failed_network_probe_sanitizes_secret_from_error_output(self) -> None:
        provider_probe = self.load_probe_module()
        FakeOpenAICompatibleHandler.response_status = 401
        FakeOpenAICompatibleHandler.response_body = "bad secret-value"
        server = ThreadingHTTPServer(("127.0.0.1", 0), FakeOpenAICompatibleHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            exit_code, result = provider_probe.run_probe(
                allow_network=True,
                probe_text="hello probe",
                env={
                    "AI_COMPANION_LLM_PROVIDER": "doubao",
                    "AI_COMPANION_DOUBAO_API_BASE": f"http://127.0.0.1:{server.server_port}/v1",
                    "AI_COMPANION_DOUBAO_API_KEY": "secret-value",
                    "AI_COMPANION_DOUBAO_MODEL": "probe-model",
                },
            )
        finally:
            server.shutdown()
            thread.join(timeout=2)
            server.server_close()

        self.assertEqual(4, exit_code)
        self.assertEqual("failed", result["status"])
        self.assertTrue(result["network_attempted"])
        self.assertNotIn("secret-value", json.dumps(result, ensure_ascii=False))
        self.assertIn("[redacted]", result["error"]["message"])

    def test_real_provider_probe_rejects_non_json_model_content(self) -> None:
        provider_probe = self.load_probe_module()
        FakeOpenAICompatibleHandler.response_status = 200
        FakeOpenAICompatibleHandler.response_body = {
            "choices": [
                {
                    "message": {
                        "content": "plain text is not an accepted real-provider contract"
                    }
                }
            ]
        }
        server = ThreadingHTTPServer(("127.0.0.1", 0), FakeOpenAICompatibleHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            exit_code, result = provider_probe.run_probe(
                allow_network=True,
                probe_text="hello probe",
                env={
                    "AI_COMPANION_LLM_PROVIDER": "doubao",
                    "AI_COMPANION_DOUBAO_API_BASE": f"http://127.0.0.1:{server.server_port}/v1",
                    "AI_COMPANION_DOUBAO_API_KEY": "secret-value",
                    "AI_COMPANION_DOUBAO_MODEL": "probe-model",
                },
            )
        finally:
            server.shutdown()
            thread.join(timeout=2)
            server.server_close()

        self.assertEqual(4, exit_code)
        self.assertEqual("failed", result["status"])
        self.assertTrue(result["network_attempted"])
        self.assertIn("valid JSON", result["error"]["message"])
        self.assertNotIn("plain text is not an accepted real-provider contract", result.get("reply_preview", ""))

    def test_real_provider_probe_rejects_missing_required_reply_fields(self) -> None:
        provider_probe = self.load_probe_module()
        FakeOpenAICompatibleHandler.response_status = 200
        FakeOpenAICompatibleHandler.response_body = {
            "choices": [
                {
                    "message": {
                        "content": json.dumps({"text": "missing fields"})
                    }
                }
            ]
        }
        server = ThreadingHTTPServer(("127.0.0.1", 0), FakeOpenAICompatibleHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            exit_code, result = provider_probe.run_probe(
                allow_network=True,
                probe_text="hello probe",
                env={
                    "AI_COMPANION_LLM_PROVIDER": "doubao",
                    "AI_COMPANION_DOUBAO_API_BASE": f"http://127.0.0.1:{server.server_port}/v1",
                    "AI_COMPANION_DOUBAO_API_KEY": "secret-value",
                    "AI_COMPANION_DOUBAO_MODEL": "probe-model",
                },
            )
        finally:
            server.shutdown()
            thread.join(timeout=2)
            server.server_close()

        self.assertEqual(4, exit_code)
        self.assertEqual("failed", result["status"])
        self.assertIn("missing required reply fields", result["error"]["message"])
        self.assertIn("tts_text", result["error"]["message"])
        self.assertNotIn("secret-value", json.dumps(result, ensure_ascii=False))

    def test_real_provider_probe_rejects_empty_or_non_string_reply_fields(self) -> None:
        provider_probe = self.load_probe_module()
        FakeOpenAICompatibleHandler.response_status = 200
        FakeOpenAICompatibleHandler.response_body = {
            "choices": [
                {
                    "message": {
                        "content": json.dumps(
                            {
                                "text": "",
                                "tts_text": "probe ok",
                                "display_text": "probe ok",
                                "intent": "probe",
                                "emotion": "neutral",
                                "action": 123,
                            }
                        )
                    }
                }
            ]
        }
        server = ThreadingHTTPServer(("127.0.0.1", 0), FakeOpenAICompatibleHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            exit_code, result = provider_probe.run_probe(
                allow_network=True,
                probe_text="hello probe",
                env={
                    "AI_COMPANION_LLM_PROVIDER": "doubao",
                    "AI_COMPANION_DOUBAO_API_BASE": f"http://127.0.0.1:{server.server_port}/v1",
                    "AI_COMPANION_DOUBAO_API_KEY": "secret-value",
                    "AI_COMPANION_DOUBAO_MODEL": "probe-model",
                },
            )
        finally:
            server.shutdown()
            thread.join(timeout=2)
            server.server_close()

        self.assertEqual(4, exit_code)
        self.assertEqual("failed", result["status"])
        self.assertIn("invalid required reply fields", result["error"]["message"])
        self.assertIn("text", result["error"]["message"])
        self.assertIn("action", result["error"]["message"])
        self.assertNotIn("secret-value", json.dumps(result, ensure_ascii=False))

    def test_probe_provider_script_passes_default_mock_config(self) -> None:
        completed = self.run_probe_script()

        self.assertEqual(0, completed.returncode, completed.stdout)
        self.assertIn('"schema_version": "provider.probe.v1"', completed.stdout)
        self.assertIn('"selected": "mock"', completed.stdout)
        self.assertIn('"network_attempted": false', completed.stdout)


if __name__ == "__main__":
    unittest.main()
