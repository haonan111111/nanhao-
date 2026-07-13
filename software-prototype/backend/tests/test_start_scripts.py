# -*- coding: utf-8 -*-
"""Tests for Windows prototype startup scripts."""

from __future__ import annotations

import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


class StartScriptTests(unittest.TestCase):
    def test_sample_acceptance_guide_documents_traceable_safe_workflow(self) -> None:
        guide = ROOT / "docs" / "MVP_SAMPLE_ACCEPTANCE.md"

        self.assertTrue(guide.exists(), "MVP_SAMPLE_ACCEPTANCE.md should exist")
        content = guide.read_text(encoding="utf-8")

        self.assertIn("TestOperator", content)
        self.assertIn("needs_review", content)
        self.assertIn("sample_run_status", content)
        self.assertIn("\u4e0d\u4ee3\u8868\u6574\u673a\u91c7\u8d2d\u9a8c\u6536\u901a\u8fc7", content)
        self.assertIn("\u4e0d\u5f97\u5728\u53c2\u6570\u3001\u5907\u6ce8\u3001\u62a5\u544a\u6216\u622a\u56fe\u4e2d\u5199\u5165", content)
        self.assertIn("\u81ea\u52a8\u573a\u666f\u6216\u8f6f\u4ef6\u94fe\u8def\u5931\u8d25", content)
        self.assertIn("\u5b8c\u6574\u3001\u8bed\u4e49\u6709\u6548\u3001\u672a\u6807\u8bb0\u7684 `mvp.sample_test_record.v1`", content)
        self.assertIn("\u4eba\u5de5\u6807\u8bb0\u95ee\u9898\uff0c\u6216\u8bb0\u5f55\u7f3a\u5931\u3001\u4e0d\u5b8c\u6574\u3001\u683c\u5f0f\u6216\u8bed\u4e49\u65e0\u6548", content)

    def test_readiness_script_defines_product_grade_startup_checks(self) -> None:
        script = ROOT / "scripts" / "Check-Readiness.ps1"

        self.assertTrue(script.exists(), "Check-Readiness.ps1 should exist")
        content = script.read_text(encoding="utf-8")

        self.assertIn("ExpectedServerVersionPrefix", content)
        self.assertIn("Python 3.12", content)
        self.assertIn("pymanager", content)
        self.assertIn("/diagnostics", content)
        self.assertIn("diagnostics.v1", content)
        self.assertIn("server_version", content)
        self.assertIn("netstat -ano", content)
        self.assertIn("Port 8787 is already responding", content)
        self.assertIn("Do not continue with a fallback runtime", content)

    def test_powershell_start_script_runs_server_health_and_smoke(self) -> None:
        script = ROOT / "scripts" / "Start-Prototype.ps1"

        self.assertTrue(script.exists(), "Start-Prototype.ps1 should exist")
        content = script.read_text(encoding="utf-8")

        self.assertIn("backend\\server.py", content)
        self.assertIn("backend\\tools\\e2e_smoke.py", content)
        self.assertIn("http://127.0.0.1:8787", content)
        self.assertIn("/health", content)
        self.assertIn("/diagnostics", content)
        self.assertIn("pymanager", content)
        self.assertIn("Wait-PrototypeReady", content)
        self.assertIn("Start-Process", content)
        self.assertIn("OpenBrowser", content)

    def test_start_script_runs_readiness_before_smoke(self) -> None:
        script = ROOT / "scripts" / "Start-Prototype.ps1"
        content = script.read_text(encoding="utf-8")

        self.assertIn("Check-Readiness.ps1", content)
        readiness_index = content.index("Check-Readiness.ps1")
        smoke_index = content.index("e2e_smoke.py")

        self.assertLess(readiness_index, smoke_index)

    def test_cmd_wrapper_invokes_powershell_start_script(self) -> None:
        wrapper = ROOT / "Start-Prototype.cmd"

        self.assertTrue(wrapper.exists(), "Start-Prototype.cmd should exist")
        content = wrapper.read_text(encoding="utf-8")

        self.assertIn("powershell.exe", content)
        self.assertIn("ExecutionPolicy Bypass", content)
        self.assertIn("scripts\\Start-Prototype.ps1", content)
        self.assertIn("-OpenBrowser", content)

    def test_mvp_demo_start_script_runs_startup_then_demo_check(self) -> None:
        script = ROOT / "scripts" / "Start-MvpDemo.ps1"

        self.assertTrue(script.exists(), "Start-MvpDemo.ps1 should exist")
        content = script.read_text(encoding="utf-8")

        self.assertIn("Start-Prototype.ps1", content)
        self.assertIn("Run-MvpDemo.ps1", content)
        self.assertIn("-NoSmoke", content)
        self.assertIn("MVP demo is ready", content)
        self.assertIn("ReportFile", content)
        self.assertIn("runtime-data", content)
        self.assertIn("MVP demo report", content)
        self.assertIn("SupplierName", content)
        self.assertIn("HardwareSampleId", content)
        self.assertIn("FirmwareVersion", content)
        self.assertIn("HardwareNotes", content)
        self.assertIn("TestBatchId", content)
        for field in (
            "TestOperator",
            "TestLocation",
            "TestPurpose",
            "TestNotes",
            "ReviewStatus",
            "ReviewNotes",
        ):
            self.assertIn(field, content)
        self.assertIn("Start-Process", content)

        start_index = content.index("Start-Prototype.ps1")
        demo_index = content.index("Run-MvpDemo.ps1")
        open_index = content.index("Start-Process")

        self.assertLess(start_index, demo_index)
        self.assertLess(demo_index, open_index)

    def test_mvp_demo_cmd_wrapper_invokes_demo_start_script(self) -> None:
        wrapper = ROOT / "Start-MvpDemo.cmd"

        self.assertTrue(wrapper.exists(), "Start-MvpDemo.cmd should exist")
        content = wrapper.read_text(encoding="utf-8")

        self.assertIn("powershell.exe", content)
        self.assertIn("ExecutionPolicy Bypass", content)
        self.assertIn("scripts\\Start-MvpDemo.ps1", content)
        self.assertIn("-OpenBrowser", content)

    def test_mvp_sample_script_generates_traceable_report_path(self) -> None:
        script = ROOT / "scripts" / "Run-MvpSample.ps1"

        self.assertTrue(script.exists(), "Run-MvpSample.ps1 should exist")
        content = script.read_text(encoding="utf-8")

        self.assertIn("Start-MvpDemo.ps1", content)
        self.assertIn("runtime-data\\mvp-reports", content)
        self.assertIn("Get-Date -Format \"yyyyMMdd-HHmmss\"", content)
        self.assertIn("ConvertTo-ReportPart", content)
        self.assertIn("SupplierName is required", content)
        self.assertIn("HardwareSampleId is required", content)
        self.assertIn("-ReportFile", content)
        self.assertIn("-SupplierName", content)
        self.assertIn("-HardwareSampleId", content)
        self.assertIn("-FirmwareVersion", content)
        self.assertIn("-HardwareNotes", content)
        self.assertIn("-TestBatchId", content)
        for field in (
            "TestOperator",
            "TestLocation",
            "TestPurpose",
            "TestNotes",
            "ReviewStatus",
            "ReviewNotes",
        ):
            self.assertIn(field, content)
        self.assertIn("MVP sample report", content)
        self.assertIn("Compare-MvpReports.ps1", content)
        self.assertIn("UpdateComparison", content)
        self.assertIn("ComparisonFile", content)
        self.assertIn("mvp-report-comparison.csv", content)
        self.assertIn("-OutputFile", content)
        self.assertIn("MVP comparison report", content)
        self.assertNotIn("@arguments", content)

    def run_sample_script(self, *arguments: str) -> subprocess.CompletedProcess[str]:
        script = ROOT / "scripts" / "Run-MvpSample.ps1"
        return subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(script),
                *arguments,
            ],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )

    def test_mvp_sample_requires_test_operator_before_startup(self) -> None:
        completed = self.run_sample_script(
            "-SupplierName", "Vendor A", "-HardwareSampleId", "sample-001"
        )

        self.assertNotEqual(0, completed.returncode)
        self.assertIn("TestOperator is required", completed.stderr)

    def test_mvp_sample_requires_notes_for_conditional_fields(self) -> None:
        review = self.run_sample_script(
            "-SupplierName", "Vendor A",
            "-HardwareSampleId", "sample-001",
            "-TestOperator", "QA One",
            "-ReviewStatus", "needs_review",
        )
        purpose = self.run_sample_script(
            "-SupplierName", "Vendor A",
            "-HardwareSampleId", "sample-001",
            "-TestOperator", "QA One",
            "-TestPurpose", "other",
        )

        self.assertNotEqual(0, review.returncode)
        self.assertIn("ReviewNotes is required", review.stderr)
        self.assertNotEqual(0, purpose.returncode)
        self.assertIn("TestNotes is required", purpose.stderr)


if __name__ == "__main__":
    unittest.main()
