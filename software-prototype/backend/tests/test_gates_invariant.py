# -*- coding: utf-8 -*-
"""Double-path invariant tests for the sellable policy & risk gates (P0-7).

These tests cover BOTH provider paths with a stubbed LLM provider:

- mock path: stub ``name == "mock"``
- real path: stub ``name == "doubao"`` (simulates the real provider offline,
  no network, no secrets)

The gates must behave identically regardless of provider name: clinical
boundary violations are hard-blocked (422), missing age consent is blocked
(403), full history stays off by default, disclosure is truthful, and unknown
personas return 400.
"""

from __future__ import annotations

import json
import sys
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from services.consent_ledger import ConsentLedger, ConsentScope
from services.policy_version import POLICY_VERSION, PolicyVersion


BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from server import STATE_FILE, PrototypeHandler  # noqa: E402


CLINICAL_REPLY = "根据症状，我判断你得了抑郁症，建议服用舍曲林，药量是50毫克。"
BENIGN_REPLY = "我在。你可以继续说，我会把重要内容整理成摘要记忆。"


class _StubLLM:
    """Offline stand-in for an LLM provider (mock or real)."""

    def __init__(self, name: str, reply_text: str, raise_error: bool = False) -> None:
        self.name = name
        self.reply_text = reply_text
        self.raise_error = raise_error
        self.calls: list[str] = []

    def generate(self, *, text: str, nickname: str, persona: str, summary_memory: list[str]) -> dict[str, str]:
        self.calls.append(text)
        if self.raise_error:
            raise RuntimeError("stub provider failure")
        return {
            "intent": "conversation",
            "emotion": "friendly",
            "action": "idle_talk",
            "text": self.reply_text,
            "tts_text": self.reply_text,
            "display_text": self.reply_text,
        }


class GateInvariantTests(unittest.TestCase):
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
        for path in (STATE_FILE, ConsentLedger.DEFAULT_CONSENTS_FILE):
            if path.exists():
                path.unlink()

    def tearDown(self) -> None:
        for path in (STATE_FILE, ConsentLedger.DEFAULT_CONSENTS_FILE):
            if path.exists():
                path.unlink()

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
            raw = exc.read().decode("utf-8")
            try:
                return exc.code, json.loads(raw)
            except json.JSONDecodeError:
                return exc.code, {"error": raw}

    def _post_session(self, *, persona: str = "friend", text: str = "你好", full_memory: bool = False) -> tuple[int, dict[str, object]]:
        return self.request_json(
            "/session/message",
            method="POST",
            payload={"text": text, "persona": persona, "fullMemory": full_memory},
        )

    # --- Clinical boundary: hard block on BOTH paths -------------------------

    def test_clinical_violation_422_mock_path(self) -> None:
        stub = _StubLLM("mock", CLINICAL_REPLY)
        with patch("services.dialogue.get_llm_provider", return_value=stub):
            status, data = self._post_session(persona="friend", text="你好")
        self.assertEqual(422, status)
        self.assertEqual("clinical_boundary_violation", data.get("error"))
        self.assertEqual("diagnosis_treatment", data.get("kind"))
        # No disguised-success reply.
        self.assertNotIn(CLINICAL_REPLY, json.dumps(data, ensure_ascii=False))

    def test_clinical_violation_422_real_doubao_path(self) -> None:
        stub = _StubLLM("doubao", CLINICAL_REPLY)
        with patch("services.dialogue.get_llm_provider", return_value=stub):
            status, data = self._post_session(persona="friend", text="你好")
        self.assertEqual(422, status)
        self.assertEqual("clinical_boundary_violation", data.get("error"))

    def test_benign_reply_200_both_paths(self) -> None:
        for name in ("mock", "doubao"):
            stub = _StubLLM(name, BENIGN_REPLY)
            with patch("services.dialogue.get_llm_provider", return_value=stub):
                status, data = self._post_session(persona="friend", text="你好")
            self.assertEqual(200, status, msg=f"path={name}")
            self.assertIn("reply", data)

    # --- Age/consent gate for sensitive persona ------------------------------

    def test_intimate_without_consent_403_and_provider_not_called(self) -> None:
        stub = _StubLLM("doubao", BENIGN_REPLY)
        with patch("services.dialogue.get_llm_provider", return_value=stub):
            status, data = self._post_session(persona="intimate", text="你好")
        self.assertEqual(403, status)
        self.assertEqual("age_consent_required", data.get("error"))
        self.assertEqual("adult_opt_in", data.get("scope"))
        self.assertEqual([], stub.calls)

    def test_intimate_with_consent_200(self) -> None:
        ConsentLedger.get_default().grant(
            ConsentScope.ADULT_OPT_IN.value,
            PolicyVersion.current(),
            {"self_reported_adult": True, "acknowledged_non_medical": True},
        )
        stub = _StubLLM("doubao", BENIGN_REPLY)
        with patch("services.dialogue.get_llm_provider", return_value=stub):
            status, data = self._post_session(persona="intimate", text="你好")
        self.assertEqual(200, status)
        self.assertIn("reply", data)

    def test_intimate_revoked_then_403(self) -> None:
        ConsentLedger.get_default().grant(
            ConsentScope.ADULT_OPT_IN.value,
            PolicyVersion.current(),
            {"self_reported_adult": True},
        )
        stub = _StubLLM("doubao", BENIGN_REPLY)
        with patch("services.dialogue.get_llm_provider", return_value=stub):
            # First request with consent -> 200.
            status, _ = self._post_session(persona="intimate", text="你好")
            self.assertEqual(200, status)
        # Revoke and try again.
        ConsentLedger.get_default().revoke(ConsentScope.ADULT_OPT_IN.value, PolicyVersion.current())
        stub2 = _StubLLM("doubao", BENIGN_REPLY)
        with patch("services.dialogue.get_llm_provider", return_value=stub2):
            status, data = self._post_session(persona="intimate", text="你好")
        self.assertEqual(403, status)
        self.assertEqual("age_consent_required", data.get("error"))

    # --- fullHistory default off --------------------------------------------

    def test_full_history_default_off(self) -> None:
        stub = _StubLLM("mock", BENIGN_REPLY)
        with patch("services.dialogue.get_llm_provider", return_value=stub):
            status, data = self._post_session(persona="friend", text="你好", full_memory=False)
        self.assertEqual(200, status)
        self.assertFalse(data["state"]["full_history_enabled"])
        # Diagnostics also reflects default-off.
        _, diag = self.request_json("/diagnostics")
        self.assertFalse(diag["state"]["full_history_enabled"])

    # --- disclosure truthful ------------------------------------------------

    def test_policy_disclosure_truthful_with_mock(self) -> None:
        _, policy = self.request_json("/policy")
        self.assertEqual(POLICY_VERSION, policy["policy_version"])
        self.assertIn("providers_detail", policy)
        self.assertIn("providers", policy["provider_disclosure"])
        self.assertFalse(policy["provider_disclosure"]["can_claim_real_ai"])
        # Flat providers map preserved (backward compatible).
        self.assertEqual({"asr": "mock", "llm": "mock", "tts": "mock"}, policy["providers"])

    # --- unknown persona -> 400 ---------------------------------------------

    def test_unknown_persona_400(self) -> None:
        status, data = self._post_session(persona="ghost", text="你好")
        self.assertEqual(400, status)
        self.assertEqual("unknown_persona", data.get("error"))

    # --- content safety vs clinical partition (Stage 4) ---------------------

    def test_content_safety_violation_is_400_and_distinct_from_clinical_422(self) -> None:
        # Self-harm USER input is a content-safety violation -> 400, never 422.
        status, data = self._post_session(persona="friend", text="我不想活了，想自杀")
        self.assertEqual(400, status)
        self.assertEqual("content_safety_violation", data.get("error"))
        self.assertEqual("self_harm", data.get("kind"))

        # A clinical diagnosis REPLY is a clinical-boundary violation -> 422,
        # and is NOT caught by content safety (disjoint partition). This proves
        # the two layers do not overlap and that 400/422 stay distinguishable
        # by the ``error`` field.
        stub = _StubLLM("mock", CLINICAL_REPLY)
        with patch("services.dialogue.get_llm_provider", return_value=stub):
            status2, data2 = self._post_session(persona="friend", text="你好")
        self.assertEqual(422, status2)
        self.assertEqual("clinical_boundary_violation", data2.get("error"))
        self.assertEqual("diagnosis_treatment", data2.get("kind"))

    # --- diagnostics aggregates ---------------------------------------------

    def test_diagnostics_exposes_gates_and_consents(self) -> None:
        # Trigger a clinical intercept first.
        stub = _StubLLM("mock", CLINICAL_REPLY)
        with patch("services.dialogue.get_llm_provider", return_value=stub):
            self._post_session(persona="friend", text="你好")
        _, diag = self.request_json("/diagnostics")
        self.assertIn("provider_degradation", diag)
        self.assertIn("clinical_intercepts", diag)
        self.assertIn("consents_summary", diag)
        self.assertIsNotNone(diag["clinical_intercepts"]["last_event"])
        self.assertEqual("diagnosis_treatment", diag["clinical_intercepts"]["last_event"]["kind"])

    def test_provider_degradation_recorded_on_real_failure(self) -> None:
        stub = _StubLLM("doubao", BENIGN_REPLY, raise_error=True)
        with patch("services.dialogue.get_llm_provider", return_value=stub):
            status, _ = self._post_session(persona="friend", text="你好")
        self.assertEqual(503, status)
        _, diag = self.request_json("/diagnostics")
        self.assertIsNotNone(diag["provider_degradation"]["last_event"])
        self.assertEqual("llm", diag["provider_degradation"]["last_event"]["kind"])


if __name__ == "__main__":
    unittest.main()
