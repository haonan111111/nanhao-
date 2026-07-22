# -*- coding: utf-8 -*-
"""Tests for the append-only consent ledger."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

# Make the backend package importable. When this module is loaded via unittest
# discovery from the tests/ start directory, `services` is NOT on the path, so
# the bare `from services...` import raises ModuleNotFoundError: No module named
# 'services'. Insert the backend dir (this mirrors the other test modules, e.g.
# test_device_pairing.py) -- no product source is touched.
BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

# Ensure the tests dir is importable so we can reuse the canonical Stage-8
# harness isolation helper (harness_base.isolate_runtime). The consent ledger
# encrypts its records with the master key; in the shared environment that key
# is passphrase-locked, so _master_key() raises KeyLockedError. Redirecting the
# KeyManager to a fresh, device-only (UNLOCKED) temp key via isolate_runtime is
# the same isolation pattern the Stage-8 harnesses use -- no product source is
# touched, and the ledger's own data files stay on their per-test temp paths.
TESTS_DIR = Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

from services.consent_ledger import ConsentLedger, ConsentScope  # noqa: E402
from services.policy_version import PolicyVersion  # noqa: E402
from harness_base import isolate_runtime  # noqa: E402

# Isolate the master key at a fresh, device-only (UNLOCKED) temp location.
# consent_ledger._master_key() calls KeyManager.get_default().ensure(), which
# generates an unlocked key here -- never touching the shared
# runtime-data/master.key. This is the root-cause fix behind the consent-ledger
# tests (the same shared-locked-key issue that caused the K1 423 cluster).
isolate_runtime(Path(tempfile.mkdtemp(prefix="qa_consent_")))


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
        # The on-disk file is an encrypted at-rest envelope (Stage7 P1-3), so we
        # verify the append-only history by re-loading it -- which decrypts --
        # rather than reading the raw ciphertext. The file (and the reloaded
        # ledger) must contain BOTH the active and the revoked record: history
        # is never rewritten.
        reloaded = ConsentLedger.load(self.path)
        records = reloaded._records
        self.assertEqual(2, len(records))
        self.assertEqual("active", records[0].status)
        self.assertEqual("revoked", records[1].status)
        self.assertIsNone(records[0].revoked_at)
        self.assertIsNotNone(records[1].revoked_at)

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
