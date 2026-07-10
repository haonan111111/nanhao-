# -*- coding: utf-8 -*-
"""Static checks for the product policy frontend wiring."""

from __future__ import annotations

import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


class FrontendPolicyTests(unittest.TestCase):
    def test_frontend_contains_policy_panel_and_fetches_endpoint(self) -> None:
        html = (ROOT / "index.html").read_text(encoding="utf-8")
        app = (ROOT / "app.js").read_text(encoding="utf-8")

        self.assertIn('id="policyList"', html)
        self.assertIn('id="policyBadge"', html)
        self.assertIn("/policy", app)
        self.assertIn("syncPolicy", app)
        self.assertIn("renderPolicy", app)
        self.assertIn("psychological_diagnosis", app)
        self.assertIn("full_history_default_enabled", app)


if __name__ == "__main__":
    unittest.main()
