# -*- coding: utf-8 -*-
"""Tests for the hard-coded policy version constants."""

from __future__ import annotations

import unittest

from services.policy_version import EFFECTIVE_DATE, POLICY_VERSION, PolicyVersion


class PolicyVersionTests(unittest.TestCase):
    def test_constants_are_non_empty(self) -> None:
        self.assertTrue(isinstance(POLICY_VERSION, str) and POLICY_VERSION)
        self.assertTrue(isinstance(EFFECTIVE_DATE, str) and EFFECTIVE_DATE)

    def test_accessors_match_constants(self) -> None:
        self.assertEqual(POLICY_VERSION, PolicyVersion.current())
        self.assertEqual(EFFECTIVE_DATE, PolicyVersion.effective_date())

    def test_version_looks_like_semver(self) -> None:
        self.assertRegex(POLICY_VERSION, r"^\d+\.\d+\.\d+$")


if __name__ == "__main__":
    unittest.main()
