# -*- coding: utf-8 -*-
"""HTTP device adapter skeleton for supplier hardware integration."""

from __future__ import annotations

import json
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin
from urllib.request import Request, urlopen

from services.device_adapters.base import DeviceExecutionResult
from services.device_commands import default_device_capabilities


DEFAULT_COMMAND_PATH = "/commands/execute"


class HttpDeviceAdapter:
    name = "http_device"

    def __init__(
        self,
        *,
        base_url: str,
        command_path: str = DEFAULT_COMMAND_PATH,
        token: str | None = None,
        timeout_seconds: float = 5,
    ) -> None:
        self.base_url = base_url.rstrip("/") + "/"
        self.command_path = command_path.strip() or DEFAULT_COMMAND_PATH
        self.token = token.strip() if isinstance(token, str) and token.strip() else None
        self.timeout_seconds = timeout_seconds

    def capabilities(self) -> list[str]:
        return default_device_capabilities()

    def execute(self, command: dict[str, Any]) -> DeviceExecutionResult:
        command_id = str(command.get("command_id", "")).strip()
        try:
            response = self._post_command(command)
        except Exception as exc:
            return self._failure(command_id, self._redact(str(exc)))

        ok = response.get("ok")
        detail = str(response.get("detail", "")).strip()
        if ok is True:
            return DeviceExecutionResult(
                command_id=command_id,
                success=True,
                should_ack=bool(command_id),
                event_type=f"{self.name}.command_executed",
                detail=detail or "vendor confirmed command execution",
            )
        return self._failure(command_id, detail or "vendor did not confirm command execution")

    def _post_command(self, command: dict[str, Any]) -> dict[str, Any]:
        payload = {
            "command_id": command.get("command_id"),
            "request_id": command.get("request_id"),
            "device_id": command.get("device_id"),
            "type": command.get("type"),
            "payload": command.get("payload", {}),
        }
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = Request(
            urljoin(self.base_url, self.command_path.lstrip("/")),
            data=body,
            method="POST",
            headers={"Content-Type": "application/json; charset=utf-8"},
        )
        if self.token:
            request.add_header("Authorization", f"Bearer {self.token}")

        try:
            with urlopen(request, timeout=self.timeout_seconds) as response:
                raw = response.read().decode("utf-8")
        except HTTPError as exc:
            try:
                raw_error = exc.read().decode("utf-8")
            except Exception:
                raw_error = str(exc)
            raise RuntimeError(f"HTTP {exc.code}: {raw_error}") from exc
        except URLError as exc:
            raise RuntimeError(str(exc.reason)) from exc

        if not raw.strip():
            return {}
        parsed = json.loads(raw)
        if not isinstance(parsed, dict):
            raise RuntimeError("vendor response must be a JSON object")
        return parsed

    def _failure(self, command_id: str, detail: str) -> DeviceExecutionResult:
        return DeviceExecutionResult(
            command_id=command_id,
            success=False,
            should_ack=False,
            event_type=f"{self.name}.command_failed",
            detail=detail or "command execution failed",
        )

    def _redact(self, text: str) -> str:
        if self.token:
            return text.replace(self.token, "[REDACTED]")
        return text
