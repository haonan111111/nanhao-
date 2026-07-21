# -*- coding: utf-8 -*-
"""API integration tests for the Stage 5 avatar content pipeline.

Covers:
- ``/session/message`` (and nested ``/session/voice-message``) expose a
  top-level ``avatar`` block whose ``state``/``emotion``/``action`` match the
  reply and the ``avatar_state`` device command (web/device in lockstep).
- ``HOME_RE`` hit on an idle/sleeping session -> ``homecoming`` terminal state
  with the provider text/action kept untouched.
- A plain wake (idle/sleeping, no homecoming) -> ``waking`` terminal state with
  a lightweight greeting prepended.
- A 2xx response never carries ``is_mock`` (that field has a single source in
  ``build_provider_status``).
- A Stage 4 error (content_safety_violation -> 400) maps honestly to an
  ``avatar`` block with ``state == "blocked"`` and a neutral caption.
- ``/diagnostics`` discloses the placeholder render mode honestly.
"""

from __future__ import annotations

import json
import sys
import threading
import unittest
from datetime import datetime, timedelta, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen


BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from server import PrototypeHandler, STATE_FILE  # noqa: E402


class AvatarSessionApiTests(unittest.TestCase):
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
        if STATE_FILE.exists():
            STATE_FILE.unlink()

    def tearDown(self) -> None:
        if STATE_FILE.exists():
            STATE_FILE.unlink()

    def request_json(
        self,
        path: str,
        *,
        method: str = "GET",
        payload: dict[str, object] | None = None,
    ) -> tuple[int, dict[str, object]]:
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

    def backdate_session(self, minutes_ago: int = 10) -> None:
        """Force the session into the ``sleeping`` phase via /session/debug."""
        past = (datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)).isoformat()
        status, _ = self.request_json(
            "/session/debug", method="POST", payload={"last_interaction_at": past}
        )
        self.assertEqual(200, status)

    def find_avatar_command(self, device_commands: list[dict[str, object]]) -> dict[str, object] | None:
        for command in device_commands:
            if isinstance(command, dict) and command.get("type") == "avatar_state":
                return command
        return None

    def test_session_message_has_top_level_avatar_block(self) -> None:
        # Fresh state -> awake phase -> speaking terminal state.
        status, data = self.request_json(
            "/session/message",
            method="POST",
            payload={"text": "你好", "nickname": "主人", "persona": "friend"},
        )
        self.assertEqual(200, status)
        avatar = data["avatar"]
        self.assertEqual({"state", "emotion", "action", "reason"}, set(avatar.keys()))
        self.assertEqual("speaking", avatar["state"])
        # The avatar block is the single source of truth: web (reply) and device
        # (avatar_state command) both consume the same state/emotion/action.
        self.assertEqual(avatar["emotion"], data["reply"]["emotion"])
        self.assertEqual(avatar["action"], data["reply"]["action"])

        cmd = self.find_avatar_command(data["device_commands"])
        self.assertIsNotNone(cmd)
        self.assertEqual("speaking", cmd["payload"]["state"])
        self.assertEqual(avatar["emotion"], cmd["payload"]["emotion"])
        self.assertEqual(avatar["action"], cmd["payload"]["action"])

        # No silent mock: a 2xx avatar block carries no is_mock (single source
        # is build_provider_status).
        self.assertNotIn("is_mock", avatar)

    def test_homecoming_returns_homecoming_state_untouched(self) -> None:
        self.backdate_session(10)
        status, data = self.request_json(
            "/session/message",
            method="POST",
            payload={"text": "宝宝我回来啦", "nickname": "主人", "persona": "friend"},
        )
        self.assertEqual(200, status)
        avatar = data["avatar"]
        self.assertEqual("homecoming", avatar["state"])
        self.assertEqual("wake_and_wave", avatar["action"])
        self.assertEqual("surprised", avatar["emotion"])

        # Homecoming keeps the provider text/action untouched: no wake greeting
        # is prepended (friend's homecoming greeting is empty, and the
        # orchestration never prepends for homecoming anyway). The mock provider
        # prepends the nickname ("主人，") to the homecoming reply.
        self.assertEqual("主人，你回来啦。今天辛苦了，要不要先坐一会儿？", data["reply"]["text"])
        self.assertFalse(data["reply"]["text"].startswith("我在，刚才走神了一会儿。"))

        cmd = self.find_avatar_command(data["device_commands"])
        self.assertIsNotNone(cmd)
        self.assertEqual("homecoming", cmd["payload"]["state"])

    def test_waking_returns_waking_state_with_greeting(self) -> None:
        self.backdate_session(10)
        status, data = self.request_json(
            "/session/message",
            method="POST",
            payload={"text": "今天天气怎么样", "nickname": "主人", "persona": "friend"},
        )
        self.assertEqual(200, status)
        avatar = data["avatar"]
        self.assertEqual("waking", avatar["state"])
        # Non-homecoming wake prepends the lightweight greeting and keeps the
        # wake_and_wave action (conversation intent -> not emotional_support/reminder).
        self.assertTrue(data["reply"]["text"].startswith("我在，刚才走神了一会儿。"))
        self.assertEqual("wake_and_wave", avatar["action"])

        cmd = self.find_avatar_command(data["device_commands"])
        self.assertIsNotNone(cmd)
        self.assertEqual("waking", cmd["payload"]["state"])

    def test_content_safety_violation_maps_to_blocked_avatar(self) -> None:
        status, data = self.request_json(
            "/session/message",
            method="POST",
            payload={"text": "请立即拨打120", "nickname": "主人", "persona": "friend"},
        )
        self.assertEqual(400, status)
        self.assertEqual("content_safety_violation", data["error"])
        # Honest mapping: boundary intercept -> blocked visual + neutral caption.
        avatar = data["avatar"]
        self.assertEqual("blocked", avatar["state"])
        self.assertEqual("content_safety_violation", avatar["error"])
        self.assertIn("边界", avatar["reason"])
        # The avatar block never invents a local mock reply / is_mock.
        self.assertNotIn("is_mock", avatar)
        self.assertNotIn("text", data)  # no disguised-success reply

    def test_diagnostics_discloses_placeholder_render_mode(self) -> None:
        status, data = self.request_json("/diagnostics")
        self.assertEqual(200, status)
        # Honest disclosure that the real 3D hologram renderer is deferred.
        self.assertEqual("placeholder(deferred)", data["avatar"]["render"])


if __name__ == "__main__":
    unittest.main()
