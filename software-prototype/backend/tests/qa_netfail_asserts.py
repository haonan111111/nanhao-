# -*- coding: utf-8 -*-
"""Honest-exposure assertions for the Stage 8 network-failure harness.

These pure functions encode the Decision-Rule contract for network faults
(P0-2 / P1-2):

  * ``assert_dropped_covered`` -- a command dropped by a transport/backend
    fault must appear in ``/device/commands/pending``'s ``dropped[]`` with a
    valid reason (``ack_timeout`` / ``expired`` / ``max_attempts_exceeded``);
    it must NEVER silently vanish.
  * ``assert_loop_state``       -- curated device-communication events
    (``transport_downgrade`` / ``reconnect_exhausted`` / ``command.ack_timeout``)
    derived from ``loop.state_changed`` must be present when expected.
  * ``assert_no_silent_drop``   -- ``/diagnostics`` must reflect dropped
    commands in its counts (observable, not hidden).
  * ``assert_no_secret_leak``   -- observable output (diagnostics / events)
    must not leak plaintext master-key material or the frontend envelope key.

Zero third-party dependencies (Python 3.13 stdlib only). No product source is
modified; these are standalone predicates consumed by ``qa_network_failure``.
"""

from __future__ import annotations

from typing import Iterable, Sequence

# Substrings that must NEVER appear in observable (backend) output (P1-2):
#   * "master.key"             -- the on-disk master-key file path/secret
#   * "companion.local.v1"      -- the frontend localStorage envelope key
#     (it must not be echoed into backend diagnostics/logs)
_SECRET_FORBIDDEN: tuple[str, ...] = ("master.key", "companion.local.v1")

# The only acceptable honest drop reasons (server contract).
VALID_DROP_REASONS: frozenset[str] = frozenset(
    {"ack_timeout", "expired", "max_attempts_exceeded"}
)


def assert_dropped_covered(
    cmd_ids: Sequence[str],
    pending: object,
    *,
    state_drops: object = None,
) -> bool:
    """Every ``cmd_id`` must appear in ``pending['dropped']`` with a valid reason.

    Honest-exposure contract: a command lost to a transport/backend fault is
    recorded in the ``dropped[]`` array (never silently discarded). Every entry
    in ``dropped[]`` must carry a reason from :data:`VALID_DROP_REASONS`.

    A command that was already dropped during the loop (e.g. ``ack_timeout`` or
    ``max_attempts_exceeded`` captured in ``state['deviceCommandDrops']`` before
    the final fetch) is also accepted as covered -- the contract forbids silent
    loss, not the specific drop trigger.

    Args:
        cmd_ids: Command ids that were expected to be dropped.
        pending: The parsed ``GET /device/commands/pending`` response body.
        state_drops: Optional list of drop records from ``state['deviceCommandDrops']``
            to also count as covered.

    Returns:
        True only if all ``cmd_ids`` are present in ``dropped`` (or ``state_drops``)
        and every ``dropped[]`` entry has a known reason.
    """
    if not isinstance(pending, dict):
        return False
    dropped = pending.get("dropped", [])
    if not isinstance(dropped, list):
        return False
    dropped_ids = {
        str(entry.get("command_id", ""))
        for entry in dropped
        if isinstance(entry, dict)
    }
    reasons_valid = all(
        str(entry.get("reason", "")) in VALID_DROP_REASONS
        for entry in dropped
        if isinstance(entry, dict)
    )
    if isinstance(state_drops, list):
        drop_ids = {
            str(entry.get("command_id", ""))
            for entry in state_drops
            if isinstance(entry, dict)
        }
        dropped_ids |= drop_ids
    missing = [cid for cid in cmd_ids if cid not in dropped_ids]
    return (not missing) and reasons_valid


def assert_loop_state(event_types: Iterable[str], expect: Sequence[str]) -> bool:
    """All expected curated event types must be present in the observed events.

    Args:
        event_types: Observed device-event type strings (e.g. from
            ``state['deviceEvents']``).
        expect: Curated event types that must appear (e.g.
            ``["transport_downgrade"]``).

    Returns:
        True iff every expected type is in ``event_types``.
    """
    seen = set(event_types or ())
    return all(item in seen for item in expect)


def assert_no_silent_drop(diag: object, *, expected_drops: int = 0) -> bool:
    """``/diagnostics`` must reflect dropped commands in its counts.

    The honest-exposure contract forbids a command from disappearing without a
    trace. If ``expected_drops`` commands were dropped, the diagnostics
    ``counts.device_command_drops`` must be at least that many (so the drop is
    observable), and the payload must be well-formed.

    Args:
        diag: Parsed ``GET /diagnostics`` response body.
        expected_drops: Minimum number of dropped commands expected to be
            reflected in ``counts.device_command_drops``.

    Returns:
        True iff diagnostics is well-formed and the drop count meets the floor.
    """
    if not isinstance(diag, dict):
        return False
    counts = diag.get("counts")
    if not isinstance(counts, dict):
        return False
    recorded = counts.get("device_command_drops")
    if not isinstance(recorded, int) or recorded < 0:
        return False
    return recorded >= expected_drops


def assert_no_secret_leak(text: object, *, forbidden: Sequence[str] = ()) -> bool:
    """The observable text must not leak plaintext secret markers (P1-2).

    Args:
        text: A string dump of the observable output (diagnostics JSON, device
            events, server log, ...).
        forbidden: Extra substrings that must not appear (merged with
            :data:`_SECRET_FORBIDDEN`).

    Returns:
        True iff none of the forbidden markers appear in ``text``.
    """
    if not isinstance(text, str):
        text = str(text)
    forbidden_set = _SECRET_FORBIDDEN + tuple(forbidden)
    return not any(bad in text for bad in forbidden_set)
