# -*- coding: utf-8 -*-
"""Static checks for provider readiness frontend wiring."""

from __future__ import annotations

import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


class FrontendProviderStatusTests(unittest.TestCase):
    def test_frontend_contains_provider_status_panel_and_fetches_endpoint(self) -> None:
        html = (ROOT / "index.html").read_text(encoding="utf-8")
        app = (ROOT / "app.js").read_text(encoding="utf-8")

        self.assertIn('id="providerStatusList"', html)
        self.assertIn('id="providerStatusBadge"', html)
        self.assertIn("/providers/status", app)
        self.assertIn("syncProviderStatus", app)
        self.assertIn("renderProviderStatus", app)
        self.assertIn("can_claim_real_ai", app)
        self.assertIn("missing_config", app)


if __name__ == "__main__":
    unittest.main()
