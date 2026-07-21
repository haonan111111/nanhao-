# -*- coding: utf-8 -*-
"""Explicit, hard-error exceptions for the sellable policy & risk boundary.

These exceptions are raised by the orchestration layer when a request crosses a
policy/risk boundary that must NOT be silently downgraded:

- :class:`ClinicalBoundaryViolation` -- the generated reply escapes the clinical
  boundary (diagnosis / treatment / medication / self-harm). Mapped to HTTP 422
  by the HTTP server. Never returns a "disguised success" reply.
- :class:`AgeConsentRequired` -- a sensitive persona (e.g. ``intimate``) is
  requested without a valid adult opt-in consent record. Mapped to HTTP 403.
"""

from __future__ import annotations


# --- Stage 7 (sellable) data-security errors (P0-1 / P0-4) -------- #
class DecryptionError(ValueError):
    """Raised when at-rest decryption or integrity verification fails.

    Subclasses :class:`ValueError`. The HTTP server maps it to HTTP
    500 (``data_unavailable``). It MUST never be swallowed into a
    silent plaintext fallback -- a tampered or wrong-key ciphertext
    is treated as unrecoverable, never as "success".
    """

    def __init__(self, reason: str | None = None) -> None:
        self.reason = reason or "decryption_failed"
        super().__init__(self.reason)


class KeyLockedError(DecryptionError):
    """Raised when the master key is required but unavailable (passphrase).

    Mapped specifically to HTTP 423 (``key_locked``) so the client
    can prompt for the passphrase. Never auto-recovered.
    """

    def __init__(self, reason: str | None = None) -> None:
        self.reason = reason or "locked"
        super().__init__(self.reason)


class ClinicalBoundaryViolation(ValueError):
    """Raised when a generated reply crosses the clinical/medical boundary.

    Subclasses :class:`ValueError` so callers that only expect value errors still
    catch it, while the HTTP server maps it to HTTP 422 specifically.

    Attributes:
        kind: category of the violation, e.g. ``diagnosis_treatment`` or
            ``self_harm_crisis``.
        reason: human-readable reason suitable for disclosure (no PII).
    """

    def __init__(self, *, kind: str, reason: str) -> None:
        super().__init__(reason)
        self.kind = kind
        self.reason = reason


class AgeConsentRequired(ValueError):
    """Raised when a sensitive persona lacks a valid adult opt-in consent.

    Subclasses :class:`ValueError`. The HTTP server maps it to HTTP 403.

    Attributes:
        scope: the consent scope that was required and missing, e.g.
            ``adult_opt_in``.
        message: human-readable, disclosure-safe message.
    """

    def __init__(self, *, scope: str, message: str | None = None) -> None:
        self.scope = scope
        self.message = message or f"age/consent required for scope: {scope}"
        super().__init__(self.message)


# --- Stage 4 AI service errors (P0-3 / P0-4 / P0-6) ---------------- #
class RateLimitExceededError(ValueError):
    """Raised when a provider/session token bucket is exhausted.

    Subclasses :class:`ValueError`. The HTTP server maps it to HTTP ``429`` with
    a ``Retry-After`` header. Never silently admits the request.

    Attributes:
        kind: the provider kind that was rate limited, e.g. ``llm`` / ``asr``.
        remaining: tokens left in the bucket after the failed acquire (int).
        reset_at: ISO-8601 UTC time at which at least one token is available.
    """

    def __init__(self, *, kind: str, remaining: int, reset_at: str | None) -> None:
        self.kind = kind
        self.remaining = remaining
        self.reset_at = reset_at or ""
        self.message = f"rate limit exceeded for {kind}"
        super().__init__(self.message)


class BudgetExceededError(ValueError):
    """Raised when a token budget (session or daily) is exhausted.

    Subclasses :class:`ValueError`. The HTTP server maps it to HTTP ``429``
    (same family as ``rate_limited``, distinguished by the ``error`` field).
    Never silently continues spending.

    Attributes:
        budget_kind: which budget was exceeded, e.g. ``session`` / ``daily``.
    """

    def __init__(self, *, budget_kind: str, message: str | None = None) -> None:
        self.budget_kind = budget_kind
        self.message = message or f"token budget exceeded: {budget_kind}"
        super().__init__(self.message)


class ContentSafetyViolationError(ValueError):
    """Raised when input/output moderation (mock heuristic) is violated.

    Subclasses :class:`ValueError`. The HTTP server maps it to HTTP ``400``
    (NOT ``422`` -- ``422`` stays reserved for ``clinical_boundary_violation``).
    The two are distinguished by the ``error`` field.

    Attributes:
        kind: violation category, e.g. ``self_harm`` / ``violence`` / ``pii_leak``.
        reason: disclosure-safe reason (no PII).
    """

    def __init__(self, *, kind: str, reason: str | None = None) -> None:
        self.kind = kind
        self.reason = reason or f"content safety violation: {kind}"
        super().__init__(self.reason)


class CircuitOpenError(ValueError):
    """Raised when a provider's circuit breaker is open (sustained failures).

    Subclasses :class:`ValueError`. The HTTP server maps it to HTTP ``503``. The
    caller should not spin-retry while the breaker is open.

    Attributes:
        kind: the provider kind whose circuit is open, e.g. ``llm`` / ``asr``.
    """

    def __init__(self, *, kind: str, message: str | None = None) -> None:
        self.kind = kind
        self.message = message or f"circuit open for {kind}"
        super().__init__(self.message)


# --- Stage 3 device-communication errors (P0-2 / P0-4) ------------- #
class DeviceNotPairedError(ValueError):
    """Raised when a command or command-class event targets an unpaired device.

    The HTTP server maps it to ``403 device_not_paired``. An unpaired
    device is never silently trusted or executed against.
    """

    def __init__(self, *, device_id: str, message: str | None = None) -> None:
        self.device_id = device_id
        self.message = message or f"device is not paired: {device_id}"
        super().__init__(self.message)


class PairingError(ValueError):
    """Raised when a pairing token is missing, mismatched, or expired.

    The HTTP server maps it to ``400 pairing_token_invalid``. The device is
    never marked as paired on a failed confirmation.
    """

    def __init__(self, *, message: str, reason: str | None = None) -> None:
        self.message = message
        self.reason = reason
        super().__init__(message)


class FirmwareDescriptorError(ValueError):
    """Raised when a firmware descriptor is missing or structurally invalid.

    The HTTP server maps it to ``400 firmware_descriptor_invalid``. The
    upgrade is never silently skipped.
    """

    def __init__(self, *, message: str, reason: str | None = None) -> None:
        self.message = message
        self.reason = reason
        super().__init__(message)


class FirmwareApplyError(ValueError):
    """Raised when a staged -> applied firmware transition fails.

    The HTTP server maps it to ``409 firmware_apply_failed`` (kept out of the
    clinical-only ``422`` family). The device is never reported as successfully
    upgraded when the apply step failed.
    """

    def __init__(self, *, message: str, reason: str | None = None) -> None:
        self.message = message
        self.reason = reason
        super().__init__(message)
