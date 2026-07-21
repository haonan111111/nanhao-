# -*- coding: utf-8 -*-
"""Append-only consent ledger for age/consent gating.

Why a separate file instead of ``state.json``?
- The ledger must be *append-only* and tamper-evident: withdrawing consent
  appends a ``revoked`` record, never editing history. Keeping it in its own
  file makes that guarantee easy to reason about and audit.
- It binds every grant to the policy version in effect at grant time, so a
  policy upgrade automatically invalidates old consents (P0-6 AC2) and forces
  re-consent.

Storage: ``runtime-data/consents.json`` (same directory as ``state.json``),
schema ``consents.v1``.

Zero third-party dependencies. No PII is stored: the evidence block holds only
boolean self-reported acknowledgements, never a birth date or name.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any

from services.crypto_store import CryptoStore
from services.exceptions import DecryptionError
from services.key_manager import KeyManager
from services.policy_version import PolicyVersion


SCHEMA_VERSION = "consents.v1"

# runtime-data/consents.json, resolved relative to this module so it always
# matches server.DATA_DIR (software-prototype/runtime-data).
CONSENTS_DIR = Path(__file__).resolve().parents[2] / "runtime-data"
DEFAULT_CONSENTS_FILE = CONSENTS_DIR / "consents.json"


def _master_key() -> bytes:
    """Return the device master key, ensuring one exists (device mode).

    See :func:`device_pairing._master_key` for the rationale: the
    server ensures the key at startup, but the ledger is also exercised
    directly by unit tests, so we ensure it here. Passphrase mode
    stays loced and ``get_key()`` raises ``KeyLocedError`` honestly.
    """
    km = KeyManager.get_default()
    km.ensure()
    return km.get_key()


class ConsentScope(str, Enum):
    """Consent scopes tracked by the ledger."""

    ADULT_OPT_IN = "adult_opt_in"
    FULL_HISTORY = "full_history"
    POLICY_AGREEMENT = "policy_agreement"


@dataclass
class ConsentRecord:
    """A single immutable consent ledger entry."""

    record_id: str
    timestamp: str
    scope: str
    policy_version: str
    status: str
    revoked_at: str | None = None
    evidence: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "record_id": self.record_id,
            "timestamp": self.timestamp,
            "scope": self.scope,
            "policy_version": self.policy_version,
            "status": self.status,
            "revoked_at": self.revoked_at,
            "evidence": self.evidence,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ConsentRecord":
        return cls(
            record_id=str(data.get("record_id", "")),
            timestamp=str(data.get("timestamp", "")),
            scope=str(data.get("scope", "")),
            policy_version=str(data.get("policy_version", "")),
            status=str(data.get("status", "active")),
            revoked_at=data.get("revoked_at"),
            evidence=data.get("evidence") if isinstance(data.get("evidence"), dict) else {},
        )


class ConsentLedger:
    """Append-only ledger of consent records backed by a JSON file."""

    # Exposed as a class attribute for convenience (tests / tooling).
    DEFAULT_CONSENTS_FILE = DEFAULT_CONSENTS_FILE

    def __init__(self, path: Path, records: list[ConsentRecord]) -> None:
        self._path = Path(path)
        self._records = records

    @classmethod
    def load(cls, path: Path) -> "ConsentLedger":
        """Load a ledger from ``path``; return an empty ledger if absent.

        At-rest envelope (Stage7, P1-3): if the file is an encrypted
        envelope, decrypt it with the master key; a HMAC mismatch
        raises ``DecryptionError`` (NEVER silently returning an empty
        ledger -- tampering must surface). Legacy plaintext JSON
        (pre-Stage7) is accepted as-is.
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
            ConsentRecord.from_dict(item)
            for item in data.get("records", [])
            if isinstance(item, dict)
        ]
        return cls(path, records)

    @classmethod
    def get_default(cls) -> "ConsentLedger":
        """Load the ledger from the default ``runtime-data/consents.json`` path."""
        return cls.load(DEFAULT_CONSENTS_FILE)

    @staticmethod
    def _normalize_scope(scope: Any) -> str:
        if isinstance(scope, ConsentScope):
            return scope.value
        value = str(scope).strip()
        # Tolerate a ConsentScope member name passed as a plain string.
        try:
            return ConsentScope(value).value
        except ValueError:
            return value

    def grant(
        self,
        scope: Any,
        policy_version: str,
        evidence: dict[str, Any] | None = None,
    ) -> ConsentRecord:
        """Append an ``active`` consent record and persist the ledger."""
        scope = self._normalize_scope(scope)
        now = datetime.now(timezone.utc)
        record = ConsentRecord(
            record_id=f"consent-{int(now.timestamp() * 1000)}-{len(self._records)}",
            timestamp=now.isoformat(),
            scope=scope,
            policy_version=str(policy_version),
            status="active",
            revoked_at=None,
            evidence=dict(evidence) if evidence else {},
        )
        self._records.append(record)
        self._persist()
        return record

    def revoke(self, scope: Any, policy_version: str) -> ConsentRecord:
        """Append a ``revoked`` record; history is never rewritten."""
        scope = self._normalize_scope(scope)
        now = datetime.now(timezone.utc)
        record = ConsentRecord(
            record_id=f"consent-{int(now.timestamp() * 1000)}-{len(self._records)}",
            timestamp=now.isoformat(),
            scope=scope,
            policy_version=str(policy_version),
            status="revoked",
            revoked_at=now.isoformat(),
            evidence={},
        )
        self._records.append(record)
        self._persist()
        return record

    def has_active_consent(self, scope: Any) -> bool:
        """Return ``True`` iff the latest record for ``scope`` is an active
        consent bound to the *current* policy version."""
        scope = self._normalize_scope(scope)
        current_version = PolicyVersion.current()
        latest: ConsentRecord | None = None
        for record in self._records:
            if record.scope == scope:
                latest = record
        if latest is None:
            return False
        return latest.status == "active" and latest.policy_version == current_version

    def summary(self) -> dict[str, Any]:
        """Return a non-PII summary of consent state (safe for /diagnostics)."""
        current_version = PolicyVersion.current()
        scopes: dict[str, Any] = {}
        for scope in ConsentScope:
            scopes[scope.value] = {
                "granted": any(r.scope == scope.value for r in self._records),
                "active": self.has_active_consent(scope.value),
                "policy_version": current_version,
            }
        return {
            "policy_version": current_version,
            "record_count": len(self._records),
            "scopes": scopes,
        }

    def _persist(self) -> None:
        """Persist the ledger as an encrypted at-rest envelope (Stage7, P1-3).

        Same MK as ``state.json``. ``get_key()`` raises ``KeyLockedError``
        in passphrase mode (mapped to HTTP 423 by the server wrapper); we
        let it propagate rather than silently writing plaintext.
        """
        self._path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "schema_version": SCHEMA_VERSION,
            "records": [record.to_dict() for record in self._records],
        }
        mk = _master_key()
        envelope = CryptoStore.encrypt(payload, mk)
        self._path.write_text(envelope, encoding="utf-8")


def _clear_default_file_for_tests() -> None:
    """Test helper: remove the default consents file if present."""
    if DEFAULT_CONSENTS_FILE.exists():
        DEFAULT_CONSENTS_FILE.unlink()
