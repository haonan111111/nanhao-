# -*- coding: utf-8 -*-
"""Ring-buffered event log persisted into the runtime ``state`` dictionary.

Two event streams are recorded here so that ``/diagnostics`` can disclose the
most recent incident without introducing a new storage file:

- ``clinicalIntercepts`` -- every time the orchestration layer hard-blocks a
  reply for crossing the clinical boundary (HTTP 422).
- ``providerDegradation`` -- every time a configured real provider fails and the
  system surfaces a 503 (never a silent mock success).

Both are capped ring buffers (most-recent ``MAX_EVENTS`` kept). The records live
inside ``state`` and are persisted by the server's ``save_state`` exactly like
any other runtime state, so no extra file or thread is needed.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

MAX_EVENTS = 10


def utc_now() -> str:
    """Return the current UTC time as an ISO-8601 string."""
    return datetime.now(timezone.utc).isoformat()


def _ensure_list(state: dict[str, Any], key: str) -> None:
    """Make sure ``state[key]`` exists and is a list (in place)."""
    if key not in state or not isinstance(state.get(key), list):
        state[key] = []


def record_clinical_intercept(
    state: dict[str, Any],
    kind: str,
    persona: str,
    reason: str | None = None,
) -> dict[str, Any]:
    """Append a clinical-intercept event and return the appended record.

    Args:
        state: the runtime state dict (mutated in place).
        kind: violation category, e.g. ``diagnosis_treatment``.
        persona: the persona that was active when intercepted.
        reason: optional disclosure-safe reason.
    """
    _ensure_list(state, "clinicalIntercepts")
    record = {
        "time": utc_now(),
        "kind": kind,
        "persona": persona,
        "reason": reason,
    }
    state["clinicalIntercepts"].append(record)
    state["clinicalIntercepts"] = state["clinicalIntercepts"][-MAX_EVENTS:]
    return record


def record_provider_degradation(
    state: dict[str, Any],
    kind: str,
    fallback_error: str | None,
) -> dict[str, Any]:
    """Append a provider-degradation event and return the appended record.

    Args:
        state: the runtime state dict (mutated in place).
        kind: provider kind that degraded, e.g. ``asr`` / ``llm`` / ``tts``.
        fallback_error: disclosure-safe description of the failure (no secrets).
    """
    _ensure_list(state, "providerDegradation")
    record = {
        "time": utc_now(),
        "kind": kind,
        "fallback_error": fallback_error,
    }
    state["providerDegradation"].append(record)
    state["providerDegradation"] = state["providerDegradation"][-MAX_EVENTS:]
    return record


def latest_clinical(state: dict[str, Any]) -> dict[str, Any] | None:
    """Return the most recent clinical-intercept event, or ``None``."""
    events = state.get("clinicalIntercepts")
    if isinstance(events, list) and events:
        return events[-1]
    return None


def latest_degradation(state: dict[str, Any]) -> dict[str, Any] | None:
    """Return the most recent provider-degradation event, or ``None``."""
    events = state.get("providerDegradation")
    if isinstance(events, list) and events:
        return events[-1]
    return None


def clinical_count(state: dict[str, Any]) -> int:
    """Return the number of retained clinical-intercept events."""
    events = state.get("clinicalIntercepts")
    return len(events) if isinstance(events, list) else 0


def degradation_count(state: dict[str, Any]) -> int:
    """Return the number of retained provider-degradation events."""
    events = state.get("providerDegradation")
    return len(events) if isinstance(events, list) else 0
