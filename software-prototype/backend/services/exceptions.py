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
