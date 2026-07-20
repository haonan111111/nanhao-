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
import os
from datetime import datetime, timezone
from typing import Any

FULL_HISTORY_RETENTION_MS_ENV = "AI_COMPANION_FULL_HISTORY_RETENTION_MS"
# 30 days in milliseconds.
DEFAULT_RETENTION_MS = 30 * 24 * 60 * 60 * 1000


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
    def export(state: dict[str, Any], anonymize: bool = False) -> dict[str, Any]:
        """Return a structured export of ``summaryMemory`` + ``fullHistory``.

        Args:
            state: the runtime state dict.
            anonymize: when ``True``, replace user text with stable hash tokens
                and drop nickname-like fields.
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
        return {
            "schema_version": "memory.export.v1",
            "exported_at": utc_now(),
            "anonymized": bool(anonymize),
            "summaryMemory": summary,
            "fullHistory": full,
        }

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
    def purge_expired(state: dict[str, Any], retention_ms: int | None = None) -> int:
        """Remove full-history entries older than ``retention_ms``.

        Args:
            state: the runtime state dict (mutated in place).
            retention_ms: window in ms; defaults to ``default_retention_ms()``.

        Returns:
            The number of entries removed.
        """
        if retention_ms is None:
            retention_ms = default_retention_ms()
        full = state.get("fullHistory")
        if not isinstance(full, list) or not full:
            return 0
        now = datetime.now(timezone.utc)
        kept: list[Any] = []
        removed = 0
        for entry in full:
            if not isinstance(entry, dict):
                kept.append(entry)
                continue
            ts = _parse_iso_utc(entry.get("time"))
            if ts is not None and (now - ts).total_seconds() * 1000.0 > retention_ms:
                removed += 1
                continue
            kept.append(entry)
        if removed:
            state["fullHistory"] = kept
        return removed
