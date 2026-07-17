# -*- coding: utf-8 -*-
"""Doubao provider skeleton.

This module is intentionally conservative:
- It uses only Python's standard library.
- It does not hard-code a vendor endpoint.
- It expects OpenAI-compatible chat/completions semantics.
- It returns normalized protocol fields and lets dialogue orchestration handle
  fallback when configuration or network calls fail.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any

from ..persona import PersonaNotFoundError, PersonaRegistry
from .base import ProviderContractError, normalize_reply, validate_reply_contract


class DoubaoProviderError(RuntimeError):
    """Raised when the Doubao provider cannot produce a valid reply."""


class DoubaoProvider:
    name = "doubao"

    def __init__(self) -> None:
        self.api_base = os.environ.get("AI_COMPANION_DOUBAO_API_BASE", "").strip()
        self.api_key = os.environ.get("AI_COMPANION_DOUBAO_API_KEY", "").strip()
        self.model = os.environ.get("AI_COMPANION_DOUBAO_MODEL", "").strip()
        self.timeout = float(os.environ.get("AI_COMPANION_DOUBAO_TIMEOUT", "20"))

    def generate(
        self,
        *,
        text: str,
        nickname: str,
        persona: str,
        summary_memory: list[str],
    ) -> dict[str, Any]:
        self._validate_config()
        payload = self._build_payload(
            text=text,
            nickname=nickname,
            persona=persona,
            summary_memory=summary_memory,
        )
        response = self._post_json(self._chat_completions_url(), payload)
        content = self._extract_content(response)
        return self._parse_content(content)

    def _validate_config(self) -> None:
        missing = [
            name
            for name, value in {
                "AI_COMPANION_DOUBAO_API_BASE": self.api_base,
                "AI_COMPANION_DOUBAO_API_KEY": self.api_key,
                "AI_COMPANION_DOUBAO_MODEL": self.model,
            }.items()
            if not value
        ]
        if missing:
            raise DoubaoProviderError(f"Missing Doubao provider config: {', '.join(missing)}")

    def _chat_completions_url(self) -> str:
        base = self.api_base.rstrip("/")
        if base.endswith("/chat/completions"):
            return base
        return f"{base}/chat/completions"

    def _build_payload(
        self,
        *,
        text: str,
        nickname: str,
        persona: str,
        summary_memory: list[str],
    ) -> dict[str, Any]:
        memory = "\n".join(f"- {item}" for item in summary_memory[:8]) or "- none"
        try:
            profile = PersonaRegistry.get(persona)
        except PersonaNotFoundError as exc:
            raise DoubaoProviderError(str(exc)) from exc
        system_prompt = (
            "You are the dialogue brain for a desktop AI companion device. "
            "Reply in Simplified Chinese. Return only valid JSON with keys: "
            "text, tts_text, display_text, intent, emotion, action. "
            f"This session uses the persona '{profile.name}'. "
            f"{profile.system_prompt_fragment} "
            "Hard constraints (violations are rejected by the orchestration layer): "
            f"allowed actions = {sorted(profile.allowed_actions)}; "
            f"allowed emotions = {sorted(profile.allowed_emotions)}. "
            "Do not provide medical diagnosis or therapy claims."
        )
        user_prompt = (
            f"nickname: {nickname}\n"
            f"persona: {persona}\n"
            f"summary_memory:\n{memory}\n"
            f"user_message: {text}"
        )
        return {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0.6,
        }

    def _post_json(self, url: str, payload: dict[str, Any]) -> dict[str, Any]:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(
            url,
            data=body,
            method="POST",
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json; charset=utf-8",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                raw = response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise DoubaoProviderError(f"Doubao HTTP {exc.code}: {detail}") from exc
        except urllib.error.URLError as exc:
            raise DoubaoProviderError(f"Doubao network error: {exc.reason}") from exc

        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise DoubaoProviderError("Doubao returned non-JSON response") from exc
        if not isinstance(data, dict):
            raise DoubaoProviderError("Doubao returned unexpected response type")
        return data

    def _extract_content(self, response: dict[str, Any]) -> str:
        try:
            content = response["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise DoubaoProviderError("Doubao response missing choices[0].message.content") from exc
        if isinstance(content, list):
            content = "".join(str(part.get("text", "")) for part in content if isinstance(part, dict))
        content = str(content).strip()
        if not content:
            raise DoubaoProviderError("Doubao response content is empty")
        return content

    def _parse_content(self, content: str) -> dict[str, Any]:
        try:
            parsed = json.loads(content)
        except json.JSONDecodeError as exc:
            raise DoubaoProviderError("Doubao response content must be valid JSON") from exc
        if not isinstance(parsed, dict):
            raise DoubaoProviderError("Doubao response content must be a JSON object")
        try:
            validated = validate_reply_contract(parsed, provider_name="Doubao")
        except ProviderContractError as exc:
            raise DoubaoProviderError(str(exc)) from exc
        return normalize_reply(validated)
