# -*- coding: utf-8 -*-
"""Hard-coded policy version for the sellable product.

The policy version is a zero-dependency constant used as the single source of
truth for:

- ``/policy`` disclosure (``policy_version`` / ``effective_date``);
- binding consent records so that a version upgrade invalidates old consents
  and forces re-consent (see ``services/consent_ledger.py``).

Keep this simple: no external config file, no network. Bump ``POLICY_VERSION``
when the policy text or the required consents change in a way that should force
users to re-acknowledge.
"""

from __future__ import annotations


# Semantic version of the product policy text. Bump on any policy change that
# should require re-consent (P0-6).
POLICY_VERSION = "1.0.0"

# ISO-8601 effective date of this policy version (UTC, no timezone designator
# is fine for display; it is a calendar date).
EFFECTIVE_DATE = "2026-07-20"


class PolicyVersion:
    """Single source of truth for the product policy version.

    Exposes the hard-coded constants plus accessor classmethods so callers can
    use either ``PolicyVersion.POLICY_VERSION`` / ``PolicyVersion.current()``.
    """

    POLICY_VERSION = POLICY_VERSION
    EFFECTIVE_DATE = EFFECTIVE_DATE

    @classmethod
    def current(cls) -> str:
        """Return the current policy version string."""
        return cls.POLICY_VERSION

    @classmethod
    def effective_date(cls) -> str:
        """Return the effective date of the current policy version."""
        return cls.EFFECTIVE_DATE


def current() -> str:
    """Return the current policy version string."""
    return POLICY_VERSION


def effective_date() -> str:
    """Return the effective date of the current policy version."""
    return EFFECTIVE_DATE
