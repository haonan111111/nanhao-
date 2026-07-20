# -*- coding: utf-8 -*-
"""Firmware upgrade path model (Stage 3, P0-4 / P1-2).

Models the full upgrade path that is executable with stub adapters and
ready for real hardware later:

    version-check -> OTA descriptor -> staged -> applied -> rollback

The descriptor source is config-driven:

- ``AI_COMPANION_FIRMWARE_DESCRIPTOR_URL`` -- remote descriptor;
  real network fetch is ONLY enabled when
  ``AI_COMPANION_FIRMWARE_ALLOW_NETWORK=true``. Otherwise a URL
  source is rejected (never silently skipped).
- ``AI_COMPANION_FIRMWARE_DESCRIPTOR_FILE`` -- local descriptor file
  (no network).

Firmware state lives in ``state["firmwareState"]``. Binary images and
signing keys are NEVER loaded or exposed here -- only version, checksum
summary, stage, and status are tracked. Apply failures are explicit
(``FirmwareApplyError`` -> HTTP 409) and leave the device in a
``rollback_available`` state.

Zero third-party dependencies (Python 3.12 stdlib only).
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.request import urlopen

from services.exceptions import FirmwareApplyError, FirmwareDescriptorError


DEFAULT_FIRMWARE_CURRENT_VERSION = "0.0.0"


@dataclass
class FirmwareDescriptor:
    """Validated firmware OTA descriptor (no binary, no secret)."""

    source: str
    target_version: str
    checksum: str
    steps: list[str]

    @classmethod
    def from_dict(cls, data: Any) -> "FirmwareDescriptor":
        if not isinstance(data, dict):
            raise FirmwareDescriptorError(
                message="descriptor must be a JSON object",
                reason="invalid_structure",
            )
        target_version = data.get("target_version")
        checksum = data.get("checksum")
        steps = data.get("steps")
        if not isinstance(target_version, str) or not target_version.strip():
            raise FirmwareDescriptorError(
                message="descriptor.target_version is required",
                reason="missing_target_version",
            )
        if not isinstance(checksum, str) or not checksum.strip():
            raise FirmwareDescriptorError(
                message="descriptor.checksum is required",
                reason="missing_checksum",
            )
        if not isinstance(steps, list):
            raise FirmwareDescriptorError(
                message="descriptor.steps must be a list",
                reason="invalid_steps",
            )
        return cls(
            source="descriptor",
            target_version=target_version.strip(),
            checksum=checksum.strip(),
            steps=list(steps),
        )


@dataclass
class FirmwareState:
    """Observable firmware state persisted in ``state["firmwareState"]``."""

    current_version: str = DEFAULT_FIRMWARE_CURRENT_VERSION
    previous_version: str | None = None
    applied_version: str | None = None
    stage: str = "idle"
    last_error: str | None = None
    rollback_available: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "current_version": self.current_version,
            "previous_version": self.previous_version,
            "applied_version": self.applied_version,
            "stage": self.stage,
            "last_error": self.last_error,
            "rollback_available": self.rollback_available,
        }

    @classmethod
    def from_dict(cls, data: Any) -> "FirmwareState":
        if not isinstance(data, dict):
            return cls()
        return cls(
            current_version=str(data.get("current_version", DEFAULT_FIRMWARE_CURRENT_VERSION)),
            previous_version=data.get("previous_version"),
            applied_version=data.get("applied_version"),
            stage=str(data.get("stage", "idle")),
            last_error=data.get("last_error"),
            rollback_available=bool(data.get("rollback_available", False)),
        )


class FirmwareManager:
    """Drives the staged -> applied -> rollback firmware state machine."""

    def __init__(self, state_obj: FirmwareState) -> None:
        self._state = state_obj

    @classmethod
    def from_state(cls, state: dict[str, Any]) -> "FirmwareManager":
        fw = state.get("firmwareState")
        if isinstance(fw, dict):
            return cls(FirmwareState.from_dict(fw))
        return cls(FirmwareState())

    def persist(self, state: dict[str, Any]) -> None:
        state["firmwareState"] = self._state.to_dict()

    def snapshot(self) -> dict[str, Any]:
        """Return the current firmware state as a serializable dict."""
        return self._state.to_dict()

    def check_version(self, descriptor: FirmwareDescriptor) -> dict[str, Any]:
        current = self._state.current_version
        target = descriptor.target_version
        return {
            "needs_upgrade": current != target,
            "current": current,
            "target": target,
            "checksum": descriptor.checksum,
        }

    def stage(self, descriptor: FirmwareDescriptor) -> FirmwareState:
        self._state.previous_version = self._state.current_version
        self._state.applied_version = None
        self._state.stage = "staged"
        self._state.last_error = None
        self._state.rollback_available = False
        return self._state

    def apply(self, descriptor: FirmwareDescriptor) -> FirmwareState:
        if self._state.stage != "staged":
            raise FirmwareApplyError(
                message="cannot apply firmware: device is not in staged state",
                reason="not_staged",
            )
        try:
            self._state.current_version = descriptor.target_version
            self._state.applied_version = descriptor.target_version
            self._state.stage = "applied"
            self._state.rollback_available = True
            self._state.last_error = None
        except Exception as exc:  # noqa: BLE001 - never disguise a failed apply
            self._state.stage = "staged"
            self._state.last_error = f"{type(exc).__name__}: {exc}"
            raise FirmwareApplyError(
                message="firmware apply failed", reason=str(exc)
            ) from exc
        return self._state

    def rollback_to(self) -> FirmwareState:
        if not self._state.rollback_available:
            self._state.last_error = "rollback requested but no rollback is available"
            return self._state
        previous = self._state.previous_version
        self._state.current_version = (
            previous if previous is not None else self._state.current_version
        )
        self._state.previous_version = None
        self._state.applied_version = None
        self._state.stage = "idle"
        self._state.rollback_available = False
        self._state.last_error = None
        return self._state


def load_firmware_descriptor(env: dict[str, str] | None = None) -> FirmwareDescriptor:
    """Load and validate a firmware descriptor from config-driven sources.

    Raises :class:`FirmwareDescriptorError` (-> HTTP 400
    ``firmware_descriptor_invalid``) when no source is configured, the
    file is missing/invalid, or a URL source is given without
    ``AI_COMPANION_FIRMWARE_ALLOW_NETWORK=true``.
    """
    source = os.environ if env is None else env
    url = (source.get("AI_COMPANION_FIRMWARE_DESCRIPTOR_URL") or "").strip()
    file_path = (source.get("AI_COMPANION_FIRMWARE_DESCRIPTOR_FILE") or "").strip()
    allow_network = (
        (source.get("AI_COMPANION_FIRMWARE_ALLOW_NETWORK", "false") or "false")
        .strip()
        .lower()
        == "true"
    )

    if url:
        if not allow_network:
            raise FirmwareDescriptorError(
                message=(
                    "firmware descriptor URL requires "
                    "AI_COMPANION_FIRMWARE_ALLOW_NETWORK=true"
                ),
                reason="network_disabled",
            )
        try:
            with urlopen(url, timeout=10) as response:
                raw = response.read().decode("utf-8")
        except Exception as exc:  # noqa: BLE001
            raise FirmwareDescriptorError(
                message=(
                    f"failed to fetch firmware descriptor: "
                    f"{type(exc).__name__}: {exc}"
                ),
                reason="fetch_failed",
            ) from exc
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise FirmwareDescriptorError(
                message=f"firmware descriptor is not valid JSON: {exc}",
                reason="invalid_json",
            ) from exc
        return FirmwareDescriptor.from_dict(data)

    if file_path:
        path = Path(file_path)
        if not path.exists():
            raise FirmwareDescriptorError(
                message=f"firmware descriptor file not found: {file_path}",
                reason="file_missing",
            )
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            raise FirmwareDescriptorError(
                message=f"failed to read firmware descriptor file: {exc}",
                reason="file_read_failed",
            ) from exc
        return FirmwareDescriptor.from_dict(data)

    raise FirmwareDescriptorError(
        message=(
            "no firmware descriptor source configured "
            "(AI_COMPANION_FIRMWARE_DESCRIPTOR_URL or "
            "AI_COMPANION_FIRMWARE_DESCRIPTOR_FILE)"
        ),
        reason="no_source",
    )
