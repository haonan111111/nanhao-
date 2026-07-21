# -*- coding: utf-8 -*-
"""Append-only device trust ledger for pairing (Stage 3, P0-2).

Why a separate file instead of ``state.json``?
- The ledger must be *append-only* and tamper-evident: unpairing
  appends a ``revoked`` record, never editing history. Keeping it in its
  own file makes that guarantee easy to reason about and audit.
- Only minimal, non-PII fields are stored: ``device_id``,
  ``token_hash`` (``hashlib.sha256`` of a one-time token), ``paired_at``,
  and the ``revoked`` status. The raw pairing token is returned exactly
  once by ``POST /device/pair`` and is NEVER persisted or emitted in any
  event.

Storage: ``runtime-data/device_trust.json`` (same directory as
``state.json``), schema ``device_trust.v1``.

Zero third-party dependencies. Mirrors ``consent_ledger.py``.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from services.crypto_store import CryptoStore
from services.exceptions import DecryptionError, PairingError
from services.key_manager import KeyManager


SCHEMA_VERSION = "device_trust.v1"
DEFAULT_PAIR_TOKEN_TTL_MS = 300000

# runtime-data/device_trust.json, resolved relative to this module so it
# always matches server.DATA_DIR (software-prototype/runtime-data).
TRUST_DIR = Path(__file__).resolve().parents[2] / "runtime-data"
DEFAULT_TRUST_FILE = TRUST_DIR / "device_trust.json"


def _master_key() -> bytes:
    """Return the device master key, ensuring one exists (device mode).

    The HTTP server calls ``KeyManager.get_default().ensure()`` at startup,
    which creates/loads the device-bound key and leaves it unloced for
    device mode. The ledger/pairing modules are also exercised directly by
    unit tests that do NOT boot the server, so we ensure the key here
    too. In passphrase mode the key stays loced and ``get_key()``
    raises ``KeyLocedError`` honestly (the caller maps it to HTTP 423).
    """
    km = KeyManager.get_default()
    km.ensure()
    return km.get_key()


def hash_token(token: str) -> str:
    """Return the ``sha256`` hex digest of a one-time pairing token."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _pair_token_ttl_ms(env: dict[str, str] | None = None) -> int:
    source = os.environ if env is None else env
    raw = source.get("AI_COMPANION_DEVICE_PAIR_TOKEN_TTL_MS")
    if raw is None or str(raw).strip() == "":
        return DEFAULT_PAIR_TOKEN_TTL_MS
    try:
        value = int(str(raw).strip())
    except ValueError:
        return DEFAULT_PAIR_TOKEN_TTL_MS
    if value <= 0:
        return DEFAULT_PAIR_TOKEN_TTL_MS
    return value


@dataclass
class DeviceTrustRecord:
    """A single immutable device-trust ledger entry."""

    record_id: str
    device_id: str
    token_hash: str
    paired_at: str | None = None
    status: str = "pending"
    issued_at: str | None = None
    revoked_at: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "record_id": self.record_id,
            "device_id": self.device_id,
            "token_hash": self.token_hash,
            "paired_at": self.paired_at,
            "status": self.status,
            "issued_at": self.issued_at,
            "revoked_at": self.revoked_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "DeviceTrustRecord":
        return cls(
            record_id=str(data.get("record_id", "")),
            device_id=str(data.get("device_id", "")),
            token_hash=str(data.get("token_hash", "")),
            paired_at=data.get("paired_at"),
            status=str(data.get("status", "pending")),
            issued_at=data.get("issued_at"),
            revoked_at=data.get("revoked_at"),
        )


class DeviceTrustLedger:
    """Append-only ledger of device pairing records backed by a JSON file."""

    DEFAULT_TRUST_FILE = DEFAULT_TRUST_FILE

    def __init__(self, path: Path, records: list[DeviceTrustRecord]) -> None:
        self._path = Path(path)
        self._records = records

    @classmethod
    def load(cls, path: Path) -> "DeviceTrustLedger":
        """Load a ledger from ``path``; return an empty ledger if absent/corrupt.

        At-rest envelope (Stage7, P1-3): an encrypted envelope is
        decrypted with the master key; a HMAC mismatch raises
        ``DecryptionError`` (NEVER silently returning an empty ledger).
        Legacy plaintext JSON (pre-Stage7) is accepted as-is.
        """
        path = Path(path)
        if not path.exists():
            return cls(path, [])
        try:
            raw = path.read_text(encoding="utf-8")
        except OSError:
            return cls(path, [])
        if CryptoStore.is_envelope(raw):
            mk = _master_key()
            data = CryptoStore.decrypt(raw, mk)
        else:
            try:
                data = json.loads(raw)
            except json.JSONDecodeError:
                return cls(path, [])
        records = [
            DeviceTrustRecord.from_dict(item)
            for item in data.get("records", [])
            if isinstance(item, dict)
        ]
        return cls(path, records)

    @classmethod
    def get_default(cls) -> "DeviceTrustLedger":
        """Load the ledger from the default ``runtime-data/device_trust.json`` path."""
        return cls.load(DEFAULT_TRUST_FILE)

    @classmethod
    def clear_default(cls) -> None:
        """Test helper: remove the default trust file if present."""
        if DEFAULT_TRUST_FILE.exists():
            DEFAULT_TRUST_FILE.unlink()

    def issue_pairing(self, device_id: str, token_hash: str) -> DeviceTrustRecord:
        """Append a ``pending`` pairing record and persist the ledger.

        The caller is responsible for generating the one-time token and
        persisting only its ``sha256`` hash here (never the raw token).
        """
        device_id = str(device_id).strip() or "unknown"
        now = datetime.now(timezone.utc)
        record = DeviceTrustRecord(
            record_id=f"trust-{int(now.timestamp() * 1000)}-{len(self._records)}",
            device_id=device_id,
            token_hash=str(token_hash),
            paired_at=None,
            status="pending",
            issued_at=now.isoformat(),
            revoked_at=None,
        )
        self._records.append(record)
        self._persist()
        return record

    def confirm_pairing(self, device_id: str, token: str) -> DeviceTrustRecord:
        """Append an ``active`` record after verifying the one-time token.

        Raises :class:`PairingError` (``400 pairing_token_invalid``) when
        there is no pending record, the token does not match the pending
        record's hash, or the pending token has expired. The device is
        NEVER marked paired on a failed confirmation.
        """
        device_id = str(device_id).strip() or "unknown"
        pending = self._latest(device_id, status="pending")
        if pending is None:
            raise PairingError(
                message="no pending pairing for device",
                reason="no_pending_pairing",
            )
        if hash_token(token) != pending.token_hash:
            raise PairingError(
                message="pairing token did not match",
                reason="token_mismatch",
            )
        issued_at = _parse_dt(pending.issued_at)
        if issued_at is not None:
            elapsed_ms = (datetime.now(timezone.utc) - issued_at).total_seconds() * 1000
            if elapsed_ms > _pair_token_ttl_ms():
                raise PairingError(
                    message="pairing token expired",
                    reason="token_expired",
                )
        now = datetime.now(timezone.utc)
        record = DeviceTrustRecord(
            record_id=f"trust-{int(now.timestamp() * 1000)}-{len(self._records)}",
            device_id=device_id,
            token_hash=pending.token_hash,
            paired_at=now.isoformat(),
            status="active",
            issued_at=pending.issued_at,
            revoked_at=None,
        )
        self._records.append(record)
        self._persist()
        return record

    def unpair(self, device_id: str) -> DeviceTrustRecord:
        """Append a ``revoked`` record; history is never rewritten."""
        device_id = str(device_id).strip() or "unknown"
        now = datetime.now(timezone.utc)
        record = DeviceTrustRecord(
            record_id=f"trust-{int(now.timestamp() * 1000)}-{len(self._records)}",
            device_id=device_id,
            token_hash="",
            paired_at=None,
            status="revoked",
            issued_at=None,
            revoked_at=now.isoformat(),
        )
        self._records.append(record)
        self._persist()
        return record

    def is_device_paired(self, device_id: str) -> bool:
        """Return ``True`` iff the latest record for ``device_id`` is active."""
        device_id = str(device_id).strip() or "unknown"
        latest = self._latest(device_id)
        return latest is not None and latest.status == "active"

    def trust_summary(self) -> dict[str, Any]:
        """Return a non-secret pairing summary safe for ``/device/trust``.

        Per-device status is derived from the latest record; ``token_hash``
        is NEVER exposed.
        """
        latest_by_device: dict[str, DeviceTrustRecord] = {}
        for record in self._records:
            latest_by_device[record.device_id] = record
        paired_devices: list[dict[str, Any]] = []
        for device_id, record in latest_by_device.items():
            if record.status == "active":
                paired_devices.append(
                    {"device_id": device_id, "paired_at": record.paired_at}
                )
        return {
            "schema_version": SCHEMA_VERSION,
            "record_count": len(self._records),
            "paired_devices": paired_devices,
        }

    def _latest(
        self,
        device_id: str,
        status: str | None = None,
    ) -> DeviceTrustRecord | None:
        latest: DeviceTrustRecord | None = None
        for record in self._records:
            if record.device_id != device_id:
                continue
            if status is not None and record.status != status:
                continue
            latest = record
        return latest

    def _persist(self) -> None:
        """Persist the ledger as an encrypted at-rest envelope (Stage7, P1-3).

        One-time token / TTL logic is unchanged (Lead decision #8); only
        the on-disk format is upgraded to a ciphertext envelope sharing the
        state.json master key. ``get_key()`` raises ``KeyLockedError``
        in passphrase mode (mapped to HTTP 423).
        """
        self._path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "schema_version": SCHEMA_VERSION,
            "records": [record.to_dict() for record in self._records],
        }
        mk = _master_key()
        envelope = CryptoStore.encrypt(payload, mk)
        self._path.write_text(envelope, encoding="utf-8")


def _parse_dt(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)
