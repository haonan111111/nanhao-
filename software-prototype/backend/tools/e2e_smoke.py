# -*- coding: utf-8 -*-
"""End-to-end smoke check for the prototype software loop."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Protocol

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.device_adapters import DeviceAdapter, get_device_adapter
from tools.mock_device_runner import HttpDeviceCommandClient, run_once


class SmokeCheckError(RuntimeError):
    """Raised when the end-to-end smoke check detects a broken loop."""


class SmokeClient(Protocol):
    def delete_commands(self) -> dict[str, Any]:
        """Clear pending commands before a smoke run."""

    def post_voice_message(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Create a voice-message session."""

    def get_pending(self, *, device_id: str, limit: int) -> dict[str, Any]:
        """Return pending device commands."""

    def post_event(self, *, event_type: str, detail: str) -> dict[str, Any]:
        """Post device event."""

    def ack_commands(self, *, command_ids: list[str], device_id: str) -> dict[str, Any]:
        """Acknowledge command IDs."""

    def get_events(self) -> dict[str, Any]:
        """Return device events."""


class HttpSmokeClient(HttpDeviceCommandClient):
    def delete_commands(self) -> dict[str, Any]:
        return self._request("/device/commands", method="DELETE")

    def post_voice_message(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._request("/session/voice-message", method="POST", payload=payload)

    def get_events(self) -> dict[str, Any]:
        return self._request("/device/events")


def _pending_count(payload: dict[str, Any]) -> int:
    total = payload.get("total_pending")
    if isinstance(total, int):
        return total
    count = payload.get("count")
    if isinstance(count, int):
        return count
    items = payload.get("items", [])
    return len(items) if isinstance(items, list) else 0


def run_smoke(
    client: SmokeClient,
    *,
    text: str = "hello device",
    device_id: str = "prototype-device",
    limit: int = 20,
    adapter: DeviceAdapter | None = None,
) -> dict[str, Any]:
    adapter = adapter or get_device_adapter()
    client.delete_commands()
    voice = client.post_voice_message(
        {
            "text": text,
            "language": "en-US",
            "audio_format": "mock",
            "nickname": "tester",
            "persona": "friend",
            "fullMemory": False,
        }
    )
    if voice.get("schema_version") != "session.voice_message.v1":
        raise SmokeCheckError(f"unexpected voice schema: {voice.get('schema_version')}")

    pending_before_payload = client.get_pending(device_id=device_id, limit=limit)
    pending_before = _pending_count(pending_before_payload)
    if pending_before <= 0:
        raise SmokeCheckError("no pending device commands after voice message")

    runner_result = run_once(client, device_id=device_id, limit=limit, adapter=adapter)
    if runner_result["failed"]:
        raise SmokeCheckError(f"mock device runner failed commands: {runner_result['failed']}")
    if runner_result["executed"] != pending_before:
        raise SmokeCheckError(
            f"executed command count mismatch: expected {pending_before}, got {runner_result['executed']}"
        )

    pending_after_payload = client.get_pending(device_id=device_id, limit=limit)
    pending_after = _pending_count(pending_after_payload)
    if pending_after != 0:
        raise SmokeCheckError(f"pending commands remain after ack: {pending_after}")

    events = client.get_events()
    event_items = events.get("items", [])
    event_count = len(event_items) if isinstance(event_items, list) else 0
    if event_count < runner_result["executed"]:
        raise SmokeCheckError(f"device events missing: expected at least {runner_result['executed']}, got {event_count}")

    session = voice.get("session", {})
    request_id = session.get("request_id") if isinstance(session, dict) else None
    return {
        "ok": True,
        "voice_schema": voice.get("schema_version"),
        "session_request_id": request_id,
        "pending_before": pending_before,
        "runner": runner_result,
        "pending_after": pending_after,
        "event_count": event_count,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run the prototype end-to-end smoke check.")
    parser.add_argument("--base-url", default="http://127.0.0.1:8787")
    parser.add_argument("--device-id", default="prototype-device")
    parser.add_argument("--text", default="hello device")
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--adapter", default=None)
    return parser


def main() -> None:
    args = build_parser().parse_args()
    client = HttpSmokeClient(args.base_url)
    adapter = get_device_adapter(args.adapter)
    result = run_smoke(client, text=args.text, device_id=args.device_id, limit=args.limit, adapter=adapter)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
