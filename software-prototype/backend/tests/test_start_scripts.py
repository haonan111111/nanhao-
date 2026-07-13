# -*- coding: utf-8 -*-
"""Tests for Windows prototype startup scripts."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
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
        normalized_lines = {line.strip() for line in content.splitlines()}
        expected_status_rows = {
            "| `pass` | 自动场景通过且存在完整、语义有效、未标记的 `mvp.sample_test_record.v1` | 进入负责人硬件评审，不自动采购 |",
            "| `blocked` | 自动场景或软件链路失败 | 修复或复测 |",
            "| `needs_review` | 人工标记问题，或记录缺失、不完整、格式或语义无效 | 查看复核说明和证据后决定复测 |",
        }
        self.assertTrue(expected_status_rows.issubset(normalized_lines))

    def test_supplier_sample_docs_identify_formal_and_lower_level_entrypoints(self) -> None:
        for document_name in ("README.md", "SOFTWARE_TEST_PLAN.md"):
            with self.subTest(document_name=document_name):
                content = (ROOT / document_name).read_text(encoding="utf-8")
                self.assertIn("Run-MvpSample.ps1", content)
                self.assertIn("TestOperator", content)
                self.assertIn("non-formal lower-level entrypoint", content)
                self.assertIn("needs_review", content)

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

    def run_sample_with_start_stub(self, *, open_browser: bool) -> dict[str, object]:
        source = ROOT / "scripts" / "Run-MvpSample.ps1"
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_root = Path(temp_dir)
            scripts_dir = temp_root / "scripts"
            scripts_dir.mkdir()
            sample_script = scripts_dir / source.name
            sample_script.write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
            capture_file = temp_root / "captured-arguments.json"
            start_stub = scripts_dir / "Start-MvpDemo.ps1"
            start_stub.write_text(
                """param(
    [switch]$OpenBrowser,
    [string]$BaseUrl,
    [string]$ReportFile,
    [string]$SupplierName,
    [string]$HardwareSampleId,
    [string]$FirmwareVersion,
    [string]$TestBatchId,
    [string]$HardwareNotes,
    [string]$TestOperator,
    [string]$TestLocation,
    [string]$TestPurpose,
    [string]$TestNotes,
    [string]$ReviewStatus,
    [string]$ReviewNotes
)
[ordered]@{
    OpenBrowser = $OpenBrowser.IsPresent
    BaseUrl = $BaseUrl
    SupplierName = $SupplierName
    HardwareSampleId = $HardwareSampleId
    FirmwareVersion = $FirmwareVersion
    TestBatchId = $TestBatchId
    HardwareNotes = $HardwareNotes
    TestOperator = $TestOperator
    TestLocation = $TestLocation
    TestPurpose = $TestPurpose
    TestNotes = $TestNotes
    ReviewStatus = $ReviewStatus
    ReviewNotes = $ReviewNotes
} | ConvertTo-Json -Compress | Set-Content -LiteralPath $env:MVP_SAMPLE_CAPTURE_FILE -Encoding utf8
exit 0
""",
                encoding="utf-8",
            )
            environment = os.environ.copy()
            environment["MVP_SAMPLE_CAPTURE_FILE"] = str(capture_file)
            arguments = [
                "powershell.exe",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(sample_script),
                "-SupplierName",
                "Vendor A",
                "-HardwareSampleId",
                "sample-001",
                "-FirmwareVersion",
                "fw-0.3.1",
                "-TestBatchId",
                "batch-202607",
                "-HardwareNotes",
                "first bench sample",
                "-TestOperator",
                "QA One",
                "-TestLocation",
                "Bench 3",
                "-TestPurpose",
                "comparison",
                "-TestNotes",
                "side-by-side run",
                "-ReviewStatus",
                "needs_review",
                "-ReviewNotes",
                "display flicker",
                "-ReportsDir",
                str(temp_root / "reports"),
            ]
            if open_browser:
                arguments.append("-OpenBrowser")
            completed = subprocess.run(
                arguments,
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                check=False,
                env=environment,
            )
            self.assertEqual(0, completed.returncode, completed.stderr)
            return json.loads(capture_file.read_text(encoding="utf-8-sig"))

    def run_start_with_demo_stub(self) -> dict[str, object]:
        source = ROOT / "scripts" / "Start-MvpDemo.ps1"
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_root = Path(temp_dir)
            scripts_dir = temp_root / "scripts"
            scripts_dir.mkdir()
            start_script = scripts_dir / source.name
            start_script.write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
            (scripts_dir / "Start-Prototype.ps1").write_text("exit 0\n", encoding="utf-8")
            capture_file = temp_root / "captured-arguments.json"
            (scripts_dir / "Run-MvpDemo.ps1").write_text(
                """param(
    [string]$BaseUrl,
    [string]$ReportFile,
    [string]$SupplierName,
    [string]$HardwareSampleId,
    [string]$FirmwareVersion,
    [string]$HardwareNotes,
    [string]$TestBatchId,
    [string]$TestOperator,
    [string]$TestLocation,
    [string]$TestPurpose,
    [string]$TestNotes,
    [string]$ReviewStatus,
    [string]$ReviewNotes
)
[ordered]@{
    TestOperator = $TestOperator
    TestLocation = $TestLocation
    TestPurpose = $TestPurpose
    TestNotes = $TestNotes
    ReviewStatus = $ReviewStatus
    ReviewNotes = $ReviewNotes
} | ConvertTo-Json -Compress | Set-Content -LiteralPath $env:MVP_DEMO_CAPTURE_FILE -Encoding utf8
exit 0
""",
                encoding="utf-8",
            )
            environment = os.environ.copy()
            environment["MVP_DEMO_CAPTURE_FILE"] = str(capture_file)
            completed = subprocess.run(
                [
                    "powershell.exe",
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(start_script),
                    "-ReportFile",
                    str(temp_root / "mvp-demo-report.json"),
                    "-TestOperator",
                    "QA One",
                    "-TestLocation",
                    "Bench 3",
                    "-TestPurpose",
                    "comparison",
                    "-TestNotes",
                    "side-by-side run",
                    "-ReviewStatus",
                    "needs_review",
                    "-ReviewNotes",
                    "display flicker",
                ],
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                check=False,
                env=environment,
            )
            self.assertEqual(0, completed.returncode, completed.stderr)
            return json.loads(capture_file.read_text(encoding="utf-8-sig"))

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

        uppercase_review = self.run_sample_script(
            "-SupplierName", "Vendor A",
            "-HardwareSampleId", "sample-001",
            "-TestOperator", "QA One",
            "-ReviewStatus", "NEEDS_REVIEW",
        )
        self.assertNotEqual(0, uppercase_review.returncode)
        self.assertIn("ReviewNotes is required", uppercase_review.stderr)

    def test_mvp_sample_forwards_sample_context_to_start_script(self) -> None:
        for open_browser in (False, True):
            with self.subTest(open_browser=open_browser):
                captured = self.run_sample_with_start_stub(open_browser=open_browser)
                self.assertEqual(open_browser, captured["OpenBrowser"])
                self.assertEqual("Vendor A", captured["SupplierName"])
                self.assertEqual("sample-001", captured["HardwareSampleId"])
                self.assertEqual("fw-0.3.1", captured["FirmwareVersion"])
                self.assertEqual("batch-202607", captured["TestBatchId"])
                self.assertEqual("first bench sample", captured["HardwareNotes"])
                self.assertEqual("QA One", captured["TestOperator"])
                self.assertEqual("Bench 3", captured["TestLocation"])
                self.assertEqual("comparison", captured["TestPurpose"])
                self.assertEqual("side-by-side run", captured["TestNotes"])
                self.assertEqual("needs_review", captured["ReviewStatus"])
                self.assertEqual("display flicker", captured["ReviewNotes"])

    def test_mvp_demo_start_forwards_sample_context_to_demo_script(self) -> None:
        captured = self.run_start_with_demo_stub()

        self.assertEqual("QA One", captured["TestOperator"])
        self.assertEqual("Bench 3", captured["TestLocation"])
        self.assertEqual("comparison", captured["TestPurpose"])
        self.assertEqual("side-by-side run", captured["TestNotes"])
        self.assertEqual("needs_review", captured["ReviewStatus"])
        self.assertEqual("display flicker", captured["ReviewNotes"])

    def test_run_mvp_demo_normalizes_uppercase_test_purpose_before_python(self) -> None:
        script = ROOT / "scripts" / "Run-MvpDemo.ps1"
        completed = subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(script),
                "-BaseUrl",
                "http://127.0.0.1:1",
                "-TestPurpose",
                "OTHER",
                "-TestNotes",
                "manual review case",
            ],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )

        self.assertEqual(1, completed.returncode, completed.stderr)
        self.assertIn('\"test_purpose\": \"other\"', completed.stdout)
        self.assertNotIn("invalid choice", completed.stderr)

    def test_run_mvp_demo_normalizes_uppercase_review_status_before_python(self) -> None:
        script = ROOT / "scripts" / "Run-MvpDemo.ps1"
        completed = subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(script),
                "-BaseUrl",
                "http://127.0.0.1:1",
                "-ReviewStatus",
                "NEEDS_REVIEW",
                "-ReviewNotes",
                "manual review case",
            ],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )

        self.assertEqual(1, completed.returncode, completed.stderr)
        self.assertIn('\"review_status\": \"needs_review\"', completed.stdout)
        self.assertNotIn("invalid choice", completed.stderr)


if __name__ == "__main__":
    unittest.main()
