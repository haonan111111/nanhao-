# -*- coding: utf-8 -*-
"""Static checks for the diagnostics frontend wiring."""

from __future__ import annotations

import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


class FrontendDiagnosticsTests(unittest.TestCase):
    def test_frontend_contains_diagnostics_panel_and_fetches_endpoint(self) -> None:
        html = (ROOT / "index.html").read_text(encoding="utf-8")
        app = (ROOT / "app.js").read_text(encoding="utf-8")

        self.assertIn('id="diagnosticsList"', html)
        self.assertIn('id="diagnosticsBadge"', html)
        self.assertIn("/diagnostics", app)
        self.assertIn("syncDiagnostics", app)
        self.assertIn("renderDiagnostics", app)
        self.assertIn("device_adapter_readiness", app)
        self.assertIn("Device adapter", app)


if __name__ == "__main__":
    unittest.main()
