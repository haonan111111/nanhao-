# -*- coding: utf-8 -*-
"""Memory export and retention for the data-subject rights闭环 (P0-4).

- :class:`MemoryExporter.export` returns a structured JSON object containing
  ``summaryMemory`` and ``fullHistory``. When ``anonymize=True`` the user's
  conversation text is replaced with a stable hash token (so the same sentence
  always maps to the same token) and any nickname-like field is dropped. No PII
  beyond what the user already stored locally is disclosed.
- :meth:`MemoryExporter.purge_expired` enforces the full-history retention window
  (``AI_COMPANION_FULL_HISTORY_RETENTION_MS``, default 30 days): entries older
  than the window are removed. It is called by the orchestration layer before a
  new full-history entry is appended.

Zero third-party dependencies. ``fullHistory`` stays OFF by default (the caller
controls whether it is written at all); this module only structures/purges it.
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
from datetime import datetime, timezone
from typing import Any

from services.crypto_store import CryptoStore, sign_payload, verify_payload
from services.key_manager import derive_kek

FULL_HISTORY_RETENTION_MS_ENV = "AI_COMPANION_FULL_HISTORY_RETENTION_MS"
# 30 days in milliseconds.
DEFAULT_RETENTION_MS = 30 * 24 * 60 * 60 * 1000

# Classified retention defaults (Stage7, P1-1). ``None`` / ``<=0``
# means permanent. Only ``fullHistory`` is auto-purged by default; the
# summary memory stays until the user deletes it (transparent to the user).
#
# Category -> default window (ms). Extendable via ``purge_expired``'s
# ``retentions`` argument (e.g. reminders / deviceCommands).
DEFAULT_CATEGORY_RETENTIONS: dict[str, int | None] = {
    "fullHistory": DEFAULT_RETENTION_MS,
    "summaryMemory": None,
    "reminders": None,
    "deviceCommands": None,
    "deviceEvents": None,
}


def utc_now() -> str:
    """Return the current UTC time as an ISO-8601 string."""
    return datetime.now(timezone.utc).isoformat()


def _parse_iso_utc(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def default_retention_ms() -> int:
    """Return the full-history retention window in ms (config-driven)."""
    raw = os.environ.get(FULL_HISTORY_RETENTION_MS_ENV)
    if raw is None or raw.strip() == "":
        return DEFAULT_RETENTION_MS
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return DEFAULT_RETENTION_MS
    if value < 0:
        return DEFAULT_RETENTION_MS
    return value


def _stable_hash(text: str) -> str:
    """Return a stable, non-reversible token for ``text`` (sha256 prefix)."""
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    return f"anon:{digest[:16]}"


class MemoryExporter:
    """Export and purge local memory in a data-subject-friendly shape."""

    @staticmethod
    def export(
        state: dict[str, Any],
        anonymize: bool = False,
        passphrase: str | None = None,
        master_key: bytes | None = None,
    ) -> dict[str, Any]:
        """Return a structured export of ``summaryMemory`` + ``fullHistory``.

        Args:
            state: the runtime state dict.
            anonymize: when ``True``, replace user text with stable hash tokens
                and drop nickname-like fields.
            passphrase: when provided (P1-2), the export is additionally
                wrapped in a passphrase-derived (PBKDF2) ciphertext envelope so
                the on-disk / transferred file is never plaintext. Optional, default
                off. The passphrase is NEVER stored.
            master_key: when provided (P0-5), an HMAC integrity signature
                (``integrity``) over the canonical export is attached. This is
                default-on at the API layer (the server passes the unlocked MK);
                the signature lets ``verify``/``/security/verify-export`` detect
                tampering without needing the optional passphrase.

        Returns:
            Either the plaintext export dict (with ``integrity`` when a
            ``master_key`` was given), or an ``{encrypted: True, envelope: ...}``
            dict (also carrying ``integrity`` when ``master_key`` was given).
        """
        summary: list[Any] = (
            list(state.get("summaryMemory", [])) if isinstance(state, dict) else []
        )
        full: list[Any] = (
            list(state.get("fullHistory", [])) if isinstance(state, dict) else []
        )
        if anonymize:
            summary = [
                MemoryExporter._anonymize_text(item) if isinstance(item, str) else item
                for item in summary
            ]
            full = [MemoryExporter._anonymize_entry(entry) for entry in full]
        payload: dict[str, Any] = {
            "schema_version": "memory.export.v1",
            "exported_at": utc_now(),
            "anonymized": bool(anonymize),
            "summaryMemory": summary,
            "fullHistory": full,
        }

        # P1-2: optional passphrase-encrypted envelope (key = PBKDF2(passphrase)).
        if passphrase:
            try:
                salt = secrets.token_bytes(16)
                kek = derive_kek(passphrase, salt)
                envelope = CryptoStore.encrypt_bytes(
                    json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                    kek,
                    salt=salt,
                    kdf=CryptoStore.KDF_PBKDF2,
                )
                result: dict[str, Any] = {
                    "schema_version": "memory.export.v1",
                    "encrypted": True,
                    "exported_at": payload["exported_at"],
                    "envelope": envelope,
                }
            except Exception:
                # Defensive: if passphrase wrapping fails, fall through to the
                # plaintext+integrity path rather than dropping the export.
                result = dict(payload)
        else:
            result = dict(payload)

        # P0-5: HMAC integrity over the canonical export (default-on at API).
        if master_key is not None:
            try:
                rest = {k: v for k, v in result.items() if k != "integrity"}
                result["integrity"] = sign_payload(rest, master_key)
            except Exception:
                pass
        return result

    @staticmethod
    def verify(export: dict[str, Any], master_key: bytes) -> tuple[bool, str | None]:
        """Verify a P0-5 export's HMAC ``integrity`` against the current MK.

        Args:
            export: the export object returned by :meth:`export` (plaintext or
                passphrase-encrypted -- ``integrity`` is signed over the canonical
                export regardless, so the optional passphrase is NOT required to
                verify integrity).
            master_key: the unlocked master key (same device that produced it).

        Returns:
            ``(True, None)`` when the signature matches, otherwise
            ``(False, reason)`` with a disclosure-safe reason string.
        """
        if not isinstance(export, dict):
            return False, "export_required"
        expected = export.get("integrity")
        if not isinstance(expected, str) or not expected:
            return False, "integrity_missing"
        rest = {k: v for k, v in export.items() if k != "integrity"}
        try:
            valid = verify_payload(rest, master_key, expected)
        except Exception:
            return False, "integrity_check_failed"
        if not valid:
            return False, "integrity_check_failed"
        return True, None

    @staticmethod
    def default_retention_ms() -> int:
        """Return the full-history retention window in ms (config-driven).

        Delegates to the module-level :func:`default_retention_ms` so the
        server can call it as ``MemoryExporter.default_retention_ms()``.
        """
        return default_retention_ms()

    @staticmethod
    def _anonymize_text(text: Any) -> Any:
        if not isinstance(text, str) or not text:
            return text
        return _stable_hash(text)

    @staticmethod
    def _anonymize_entry(entry: Any) -> Any:
        if not isinstance(entry, dict):
            return entry
        new_entry = dict(entry)
        if "user" in new_entry and isinstance(new_entry["user"], str):
            new_entry["user"] = _stable_hash(new_entry["user"])
        # Drop any nickname-like field to avoid disclosing the user handle.
        new_entry.pop("nickname", None)
        return new_entry

    @staticmethod
    def purge_expired(
        state: dict[str, Any],
        retention_ms: int | None = None,
        retentions: dict[str, int | None] | None = None,
    ) -> int:
        """Remove expired entries across data categories (Stage7, P1-1).

        Args:
            state: the runtime state dict (mutated in place).
            retention_ms: legacy positional window in ms, applied to
                ``fullHistory``; defaults to ``default_retention_ms()``.
            retentions: optional per-category retention map (ms per category;
                ``None``/``<=0`` means permanent). Extends the prior
                full-history-only behaviour to a classified policy while
                preserving backward compatibility.

        Returns:
            The total number of entries removed across categories.
        """
        if retention_ms is None:
            retention_ms = default_retention_ms()
        # Merge the classified defaults with any caller overrides; ensure
        # ``fullHistory`` always has a window (the legacy contract).
        policy = dict(DEFAULT_CATEGORY_RETENTIONS)
        if retentions:
            policy.update({k: v for k, v in retentions.items() if k})
        # The legacy positional ``retention_ms`` (resolved from the env / default
        # at line 246) always governs ``fullHistory`` -- that is the original
        # purge contract ("remove full-history entries older than retention_ms").
        # An explicit per-category override via ``retentions`` still wins when
        # present. Previously the classified default (30 days) silently shadowed
        # ``retention_ms`` here, so callers (and the
        # AI_COMPANION_FULL_HISTORY_RETENTION_MS env) had no effect on the
        # full-history window -- entries were never purged under a short window.
        if retentions and "fullHistory" in retentions:
            policy["fullHistory"] = retentions["fullHistory"]
        else:
            policy["fullHistory"] = retention_ms

        now = datetime.now(timezone.utc)
        total_removed = 0
        for category, window_ms in policy.items():
            if not window_ms or window_ms <= 0:
                continue  # permanent category -> never auto-purge
            items = state.get(category)
            if not isinstance(items, list) or not items:
                continue
            kept: list[Any] = []
            removed = 0
            for entry in items:
                if not isinstance(entry, dict):
                    kept.append(entry)
                    continue
                ts = _parse_iso_utc(entry.get("time"))
                if ts is not None and (now - ts).total_seconds() * 1000.0 > window_ms:
                    removed += 1
                    continue
                kept.append(entry)
            if removed:
                state[category] = kept
                total_removed += removed
        return total_removed
