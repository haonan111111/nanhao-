# -*- coding: utf-8 -*-
"""One-shot mock hardware runner for pending device commands."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urlencode
from urllib.request import Request, urlopen

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.device_adapters import DeviceAdapter, get_device_adapter


class DeviceCommandClient(Protocol):
    def get_pending(self, *, device_id: str, limit: int) -> dict[str, Any]:
        """Return pending device commands."""

    def post_event(self, *, event_type: str, detail: str) -> dict[str, Any]:
        """Post a simulated device event."""

    def ack_commands(self, *, command_ids: list[str], device_id: str) -> dict[str, Any]:
        """Acknowledge successfully executed commands."""

    def nack_commands(self, *, command_ids: list[str], device_id: str) -> dict[str, Any]:
        """Report a device-side failure for commands that must not be replayed."""


class HttpDeviceCommandClient:
    def __init__(self, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")

    def _request(
        self,
        path: str,
        *,
        method: str = "GET",
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        body = None
        if payload is not None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = Request(
            f"{self.base_url}{path}",
            data=body,
            method=method,
            headers={"Content-Type": "application/json; charset=utf-8"},
        )
        with urlopen(request, timeout=10) as response:
            return json.loads(response.read().decode("utf-8"))

    def get_pending(self, *, device_id: str, limit: int) -> dict[str, Any]:
        query = urlencode({"limit": limit, "device_id": device_id})
        return self._request(f"/device/commands/pending?{query}")

    def post_event(self, *, event_type: str, detail: str) -> dict[str, Any]:
        return self._request(
            "/device/events",
            method="POST",
            payload={"type": event_type, "detail": detail},
        )

    def ack_commands(self, *, command_ids: list[str], device_id: str) -> dict[str, Any]:
        return self._request(
            "/device/commands/ack",
            method="POST",
            payload={"command_ids": command_ids, "device_id": device_id},
        )

    def nack_commands(self, *, command_ids: list[str], device_id: str) -> dict[str, Any]:
        return self._request(
            "/device/commands/nack",
            method="POST",
            payload={"command_ids": command_ids, "device_id": device_id},
        )


def run_once(
    client: DeviceCommandClient,
    *,
    device_id: str = "prototype-device",
    limit: int = 20,
    adapter: DeviceAdapter | None = None,
) -> dict[str, Any]:
    adapter = adapter or get_device_adapter()
    pending = client.get_pending(device_id=device_id, limit=limit)
    raw_items = pending.get("items", [])
    commands = raw_items if isinstance(raw_items, list) else []

    acked_command_ids: list[str] = []
    nacked_command_ids: list[str] = []
    events: list[dict[str, str]] = []
    failed = 0

    for command in commands:
        if not isinstance(command, dict):
            failed += 1
            continue
        result = adapter.execute(command)
        event_detail = f"{result.command_id} {result.detail}".strip()
        client.post_event(event_type=result.event_type, detail=event_detail)
        events.append({"type": result.event_type, "detail": result.detail, "command_id": result.command_id})
        if result.nack:
            # Explicit device-side failure: remove from pending (no replay)
            # and count as failed. The server records a ``command.nack``
            # device-communication event.
            nacked_command_ids.append(result.command_id)
            if not result.success:
                failed += 1
        elif result.should_ack:
            acked_command_ids.append(result.command_id)
        elif not result.success:
            failed += 1

    ack_response: dict[str, Any] | None = None
    if acked_command_ids:
        ack_response = client.ack_commands(command_ids=acked_command_ids, device_id=device_id)
    nack_response: dict[str, Any] | None = None
    if nacked_command_ids:
        nack_response = client.nack_commands(command_ids=nacked_command_ids, device_id=device_id)

    return {
        "device_id": device_id,
        "adapter": adapter.name,
        "polled": len(commands),
        "executed": len(acked_command_ids),
        "nacked": len(nacked_command_ids),
        "failed": failed,
        "acked_command_ids": acked_command_ids,
        "nacked_command_ids": nacked_command_ids,
        "events": events,
        "ack_response": ack_response,
        "nack_response": nack_response,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run one mock hardware command polling cycle.")
    parser.add_argument("--base-url", default="http://127.0.0.1:8787")
    parser.add_argument("--device-id", default="prototype-device")
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--adapter", default=None)
    return parser


def main() -> None:
    args = build_parser().parse_args()
    client = HttpDeviceCommandClient(args.base_url)
    adapter = get_device_adapter(args.adapter)
    result = run_once(client, device_id=args.device_id, limit=args.limit, adapter=adapter)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
