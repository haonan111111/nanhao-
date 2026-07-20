# -*- coding: utf-8 -*-
"""Tests for the append-only consent ledger."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from services.consent_ledger import ConsentLedger, ConsentScope
from services.policy_version import PolicyVersion


class ConsentLedgerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = Path(tempfile.mkdtemp())
        self.path = self.dir / "consents.json"

    def _ledger(self) -> ConsentLedger:
        return ConsentLedger(self.path, [])

    def test_grant_then_active(self) -> None:
        ledger = self._ledger()
        ledger.grant(
            ConsentScope.ADULT_OPT_IN,
            PolicyVersion.current(),
            {"self_reported_adult": True, "acknowledged_non_medical": True},
        )
        self.assertTrue(ledger.has_active_consent(ConsentScope.ADULT_OPT_IN.value))
        self.assertTrue(ledger.has_active_consent(ConsentScope.ADULT_OPT_IN))

    def test_revoke_makes_inactive_and_is_append_only(self) -> None:
        ledger = self._ledger()
        ledger.grant(ConsentScope.ADULT_OPT_IN, PolicyVersion.current(), {})
        ledger.revoke(ConsentScope.ADULT_OPT_IN, PolicyVersion.current())

        self.assertFalse(ledger.has_active_consent(ConsentScope.ADULT_OPT_IN.value))
        # The file must contain BOTH the active and the revoked record (history
        # is never rewritten).
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(2, len(raw["records"]))
        self.assertEqual("active", raw["records"][0]["status"])
        self.assertEqual("revoked", raw["records"][1]["status"])
        self.assertIsNone(raw["records"][0]["revoked_at"])
        self.assertIsNotNone(raw["records"][1]["revoked_at"])

    def test_version_binding_invalidates_old_consents(self) -> None:
        ledger = self._ledger()
        # Grant under an old policy version.
        ledger.grant(ConsentScope.ADULT_OPT_IN, "0.9.0", {})
        self.assertFalse(ledger.has_active_consent(ConsentScope.ADULT_OPT_IN.value))
        # Re-grant under the current version.
        ledger.grant(ConsentScope.ADULT_OPT_IN, PolicyVersion.current(), {})
        self.assertTrue(ledger.has_active_consent(ConsentScope.ADULT_OPT_IN.value))

    def test_summary_is_non_pii(self) -> None:
        ledger = self._ledger()
        ledger.grant(ConsentScope.ADULT_OPT_IN, PolicyVersion.current(), {"self_reported_adult": True})
        summary = ledger.summary()
        self.assertEqual(PolicyVersion.current(), summary["policy_version"])
        self.assertIn(ConsentScope.ADULT_OPT_IN.value, summary["scopes"])
        self.assertTrue(summary["scopes"][ConsentScope.ADULT_OPT_IN.value]["active"])
        # No free-form evidence should leak into the summary.
        self.assertNotIn("evidence", summary)
        self.assertNotIn("self_reported_adult", json.dumps(summary, ensure_ascii=False))

    def test_load_from_missing_file_is_empty(self) -> None:
        ledger = ConsentLedger.load(self.dir / "does_not_exist.json")
        self.assertEqual([], ledger._records)
        self.assertFalse(ledger.has_active_consent(ConsentScope.FULL_HISTORY.value))


if __name__ == "__main__":
    unittest.main()
