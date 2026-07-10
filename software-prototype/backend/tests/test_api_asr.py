# -*- coding: utf-8 -*-
"""API tests for speech-to-text input boundaries."""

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

from server import PrototypeHandler  # noqa: E402


class ASRApiTests(unittest.TestCase):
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

    def post_json(self, path: str, payload: dict[str, object]) -> tuple[int, dict[str, object]]:
        request = Request(
            f"{self.base_url}{path}",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json; charset=utf-8"},
            method="POST",
        )
        try:
            with urlopen(request, timeout=5) as response:
                body = response.read().decode("utf-8")
                return response.status, json.loads(body)
        except HTTPError as exc:
            body = exc.read().decode("utf-8")
            return exc.code, json.loads(body)

    def test_asr_transcribe_accepts_text_simulation(self) -> None:
        status, data = self.post_json(
            "/asr/transcribe",
            {
                "text": "宝宝我回来啦",
                "language": "zh-CN",
                "audio_format": "mock",
                "sample_rate": 16000,
            },
        )

        self.assertEqual(200, status)
        self.assertEqual("asr.transcribe.v1", data["schema_version"])
        self.assertTrue(str(data["request_id"]).startswith("asr-"))
        self.assertEqual("mock_asr", data["debug"]["source"])
        self.assertIsNone(data["debug"]["fallback_error"])

        transcript = data["transcript"]
        self.assertEqual("宝宝我回来啦", transcript["text"])
        self.assertEqual("zh-CN", transcript["language"])
        self.assertEqual(1.0, transcript["confidence"])
        self.assertEqual("mock", transcript["mode"])
        self.assertEqual("mock_asr", transcript["provider"])
        self.assertEqual("mock", transcript["audio_format"])
        self.assertEqual(16000, transcript["sample_rate"])

    def test_asr_transcribe_rejects_empty_input(self) -> None:
        status, data = self.post_json("/asr/transcribe", {"language": "zh-CN"})

        self.assertEqual(400, status)
        self.assertEqual("text or audio_base64 is required", data["error"])

    def test_voice_message_transcribes_then_generates_session_response(self) -> None:
        status, data = self.post_json(
            "/session/voice-message",
            {
                "text": "hello device",
                "language": "en-US",
                "audio_format": "mock",
                "sample_rate": 16000,
                "nickname": "tester",
                "persona": "friend",
                "fullMemory": False,
            },
        )

        self.assertEqual(200, status)
        self.assertEqual("session.voice_message.v1", data["schema_version"])
        self.assertTrue(str(data["request_id"]).startswith("voice-"))

        asr = data["asr"]
        self.assertEqual("asr.transcribe.v1", asr["schema_version"])
        self.assertEqual("hello device", asr["transcript"]["text"])
        self.assertEqual("mock_asr", asr["debug"]["source"])

        session = data["session"]
        self.assertEqual("session.message.v1", session["schema_version"])
        self.assertEqual("hello device", session["debug"]["input_text"])
        self.assertGreaterEqual(len(session["device_commands"]), 2)

    def test_voice_message_rejects_empty_input(self) -> None:
        status, data = self.post_json("/session/voice-message", {"language": "zh-CN"})

        self.assertEqual(400, status)
        self.assertEqual("text or audio_base64 is required", data["error"])


if __name__ == "__main__":
    unittest.main()
