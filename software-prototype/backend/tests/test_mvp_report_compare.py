# -*- coding: utf-8 -*-
"""Tests for MVP demo report comparison output."""

from __future__ import annotations

import csv
import importlib.util
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


BACKEND_DIR = Path(__file__).resolve().parents[1]
ROOT = BACKEND_DIR.parent
SCRIPT = BACKEND_DIR / "tools" / "mvp_report_compare.py"
WRAPPER = ROOT / "scripts" / "Compare-MvpReports.ps1"


def make_report(
    *,
    ok: bool,
    supplier_name: str,
    sample_id: str,
    firmware_version: str,
    test_batch_id: str,
    status: str,
    failures: list[dict[str, str]],
    test_record: dict[str, object] | None = None,
) -> dict[str, object]:
    report: dict[str, object] = {
        "schema_version": "mvp.demo_check.v1",
        "ok": ok,
        "device_id": "prototype-device",
        "adapter": "mock_device",
        "hardware_sample": {
            "schema_version": "mvp.hardware_sample.v1",
            "adapter_type": "mock_device",
            "supplier_name": supplier_name,
            "hardware_sample_id": sample_id,
            "firmware_version": firmware_version,
            "test_batch_id": test_batch_id,
            "notes": "bench sample",
        },
        "evaluation": {
            "schema_version": "mvp.demo_evaluation.v1",
            "status": status,
            "total_scenarios": 5,
            "passed_scenarios": 5 - len(failures),
            "failed_scenarios": len(failures),
            "pass_rate": round((5 - len(failures)) / 5, 4),
            "failures": failures,
        },
        "scenarios": [
            {
                "name": "readiness_visibility",
                "ok": True,
                "server_version": "CompanionPrototype/0.6",
                "device_adapter": "mock",
                "device_adapter_status": "ready",
            }
        ],
    }
    if test_record is not None:
        report["sample_test_record"] = test_record
    return report


def valid_test_record(**overrides: object) -> dict[str, object]:
    record: dict[str, object] = {
        "schema_version": "mvp.sample_test_record.v1",
        "tested_at": "2026-07-13T10:30:00+08:00",
        "test_operator": "QA One",
        "test_location": "Bench 3",
        "test_purpose": "comparison",
        "test_notes": "side-by-side run",
        "review_status": "not_flagged",
        "review_notes": None,
    }
    record.update(overrides)
    return record


class MvpReportCompareTests(unittest.TestCase):
    def load_module(self):
        self.assertTrue(SCRIPT.exists(), "mvp_report_compare.py should exist")
        spec = importlib.util.spec_from_file_location("mvp_report_compare", SCRIPT)
        self.assertIsNotNone(spec)
        self.assertIsNotNone(spec.loader)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_cli_help_works_when_script_is_executed_by_path(self) -> None:
        completed = subprocess.run(
            [sys.executable, str(SCRIPT), "--help"],
            capture_output=True,
            encoding="utf-8",
            check=False,
        )

        self.assertEqual(0, completed.returncode)
        self.assertIn("Compare MVP demo reports.", completed.stdout)
        self.assertIn("--reports-dir", completed.stdout)
        self.assertIn("--format", completed.stdout)
        self.assertIn("--output-file", completed.stdout)

    def test_powershell_wrapper_exists(self) -> None:
        self.assertTrue(WRAPPER.exists(), "Compare-MvpReports.ps1 should exist")
        content = WRAPPER.read_text(encoding="utf-8")
        self.assertIn("backend\\tools\\mvp_report_compare.py", content)
        self.assertIn("Python 3.12", content)
        self.assertIn("Do not continue with a fallback runtime", content)
        self.assertIn("ReportsDir", content)
        self.assertIn("--reports-dir", content)
        self.assertIn("Format", content)
        self.assertIn("--format", content)
        self.assertIn("OutputFile", content)
        self.assertIn("--output-file", content)

    def test_build_comparison_flattens_supplier_and_failure_fields(self) -> None:
        compare = self.load_module()

        with tempfile.TemporaryDirectory() as temp_dir:
            temp_path = Path(temp_dir)
            pass_report = temp_path / "vendor-a.json"
            blocked_report = temp_path / "vendor-b.json"
            pass_report.write_text(
                json.dumps(
                    make_report(
                        ok=True,
                        supplier_name="Vendor A",
                        sample_id="sample-a",
                        firmware_version="fw-1",
                        test_batch_id="batch-202607",
                        status="pass",
                        failures=[],
                        test_record={
                            "schema_version": "mvp.sample_test_record.v1",
                            "tested_at": "2026-07-13T10:30:00+08:00",
                            "test_operator": "QA One",
                            "test_location": "Bench 3",
                            "test_purpose": "comparison",
                            "test_notes": "side-by-side run",
                            "review_status": "not_flagged",
                            "review_notes": None,
                        },
                    )
                ),
                encoding="utf-8",
            )
            blocked_report.write_text(
                json.dumps(
                    make_report(
                        ok=False,
                        supplier_name="Vendor B",
                        sample_id="sample-b",
                        firmware_version="fw-2",
                        test_batch_id="batch-202607",
                        status="blocked",
                        failures=[{"name": "reminder_creation", "error": "missing reminder_sync"}],
                    )
                ),
                encoding="utf-8",
            )

            comparison = compare.build_comparison([temp_path])

        self.assertEqual("mvp.report_compare.v1", comparison["schema_version"])
        self.assertEqual(2, comparison["count"])
        rows = comparison["items"]
        self.assertEqual("Vendor A", rows[0]["supplier_name"])
        self.assertEqual("sample-a", rows[0]["hardware_sample_id"])
        self.assertEqual("batch-202607", rows[0]["test_batch_id"])
        self.assertEqual("pass", rows[0]["status"])
        self.assertEqual("pass", rows[0]["sample_run_status"])
        self.assertEqual("2026-07-13T10:30:00+08:00", rows[0]["tested_at"])
        self.assertEqual("QA One", rows[0]["test_operator"])
        self.assertEqual("comparison", rows[0]["test_purpose"])
        self.assertEqual("", rows[0]["failed_scenarios"])
        self.assertEqual("Vendor B", rows[1]["supplier_name"])
        self.assertEqual("fw-2", rows[1]["firmware_version"])
        self.assertEqual("blocked", rows[1]["status"])
        self.assertEqual("blocked", rows[1]["sample_run_status"])
        self.assertEqual("reminder_creation", rows[1]["failed_scenarios"])
        self.assertEqual("missing reminder_sync", rows[1]["failure_errors"])

    def test_sample_run_status_requires_review_for_legacy_or_flagged_pass(self) -> None:
        compare = self.load_module()

        self.assertEqual("blocked", compare.sample_run_status("blocked", None))
        self.assertEqual("needs_review", compare.sample_run_status("pass", None))
        self.assertEqual(
            "needs_review",
            compare.sample_run_status(
                "pass",
                {
                    "schema_version": "mvp.sample_test_record.v1",
                    "review_status": "needs_review",
                },
            ),
        )
        self.assertEqual(
            "pass",
            compare.sample_run_status(
                "pass",
                {
                    "schema_version": "mvp.sample_test_record.v1",
                    "tested_at": "2026-07-13T10:30:00+08:00",
                    "test_operator": "QA One",
                    "test_location": "Bench 3",
                    "test_purpose": "comparison",
                    "test_notes": "side-by-side run",
                    "review_status": "not_flagged",
                    "review_notes": None,
                },
            ),
        )

    def test_sample_run_status_requires_complete_semantically_valid_record(self) -> None:
        compare = self.load_module()
        valid_record = valid_test_record()

        invalid_records = [
            {**valid_record, "tested_at": None},
            {key: value for key, value in valid_record.items() if key != "test_operator"},
            {**valid_record, "tested_at": "2026-07-13T10:30:00"},
            {**valid_record, "test_purpose": "production"},
            {**valid_record, "test_location": 3},
            {**valid_record, "test_notes": 3},
        ]

        for record in invalid_records:
            with self.subTest(record=record):
                self.assertEqual("needs_review", compare.sample_run_status("pass", record))

        for timestamp in (
            "2026-07-13X10:30:00+08:00",
            "2026-07-13 10:30:00+08:00",
        ):
            with self.subTest(timestamp=timestamp):
                self.assertEqual(
                    "needs_review",
                    compare.sample_run_status("pass", {**valid_record, "tested_at": timestamp}),
                )

        self.assertEqual("pass", compare.sample_run_status("pass", valid_record))

    def test_build_comparison_marks_malformed_test_purposes_needs_review(self) -> None:
        compare = self.load_module()

        with tempfile.TemporaryDirectory() as temp_dir:
            temp_path = Path(temp_dir)
            malformed_purposes = ([], {}, 7)
            for index, purpose in enumerate(malformed_purposes):
                report = make_report(
                    ok=True,
                    supplier_name="Vendor A",
                    sample_id=f"sample-{index}",
                    firmware_version="fw-1",
                    test_batch_id="batch-202607",
                    status="pass",
                    failures=[],
                    test_record=valid_test_record(test_purpose=purpose),
                )
                (temp_path / f"malformed-{index}.json").write_text(
                    json.dumps(report), encoding="utf-8"
                )

            comparison = compare.build_comparison([temp_path])

        self.assertEqual(3, comparison["count"])
        self.assertEqual(
            ["needs_review", "needs_review", "needs_review"],
            [item["sample_run_status"] for item in comparison["items"]],
        )

    def test_sample_run_status_table_covers_record_boundary_conditions(self) -> None:
        compare = self.load_module()
        cases = (
            ("blank operator", {"test_operator": "  "}, "needs_review"),
            ("other without notes", {"test_purpose": "other", "test_notes": None}, "needs_review"),
            ("invalid review notes type", {"review_notes": []}, "needs_review"),
            ("allowed extra field", {"captured_by": "fixture"}, "pass"),
            ("UTC Z timestamp", {"tested_at": "2026-07-13T02:30:00Z"}, "pass"),
            (
                "fractional seconds timestamp",
                {"tested_at": "2026-07-13T10:30:00.123456+08:00"},
                "pass",
            ),
        )

        for name, overrides, expected_status in cases:
            with self.subTest(name=name):
                self.assertEqual(
                    expected_status,
                    compare.sample_run_status("pass", valid_test_record(**overrides)),
                )

    def test_render_csv_outputs_reviewable_rows(self) -> None:
        compare = self.load_module()
        comparison = {
            "schema_version": "mvp.report_compare.v1",
            "count": 1,
            "items": [
                {
                    "source_file": "vendor-a.json",
                    "ok": True,
                    "status": "pass",
                    "sample_run_status": "needs_review",
                    "tested_at": "2026-07-13T10:30:00+08:00",
                    "test_operator": "QA One",
                    "test_location": "Bench 3",
                    "test_purpose": "comparison",
                    "test_notes": "side-by-side run",
                    "review_status": "needs_review",
                    "review_notes": "display flicker",
                    "pass_rate": 1.0,
                    "supplier_name": "Vendor A",
                    "hardware_sample_id": "sample-a",
                    "firmware_version": "fw-1",
                    "test_batch_id": "batch-202607",
                    "adapter_type": "mock_device",
                    "server_version": "CompanionPrototype/0.6",
                    "device_adapter_status": "ready",
                    "failed_scenarios": "",
                    "failure_errors": "",
                }
            ],
        }

        output = compare.render_comparison(comparison, "csv")
        rows = list(csv.DictReader(io.StringIO(output)))

        self.assertEqual(1, len(rows))
        self.assertEqual("Vendor A", rows[0]["supplier_name"])
        self.assertEqual("sample-a", rows[0]["hardware_sample_id"])
        self.assertEqual("batch-202607", rows[0]["test_batch_id"])
        self.assertEqual("pass", rows[0]["status"])
        self.assertEqual("needs_review", rows[0]["sample_run_status"])
        self.assertEqual("2026-07-13T10:30:00+08:00", rows[0]["tested_at"])
        self.assertEqual("QA One", rows[0]["test_operator"])
        self.assertEqual("Bench 3", rows[0]["test_location"])
        self.assertEqual("comparison", rows[0]["test_purpose"])
        self.assertEqual("side-by-side run", rows[0]["test_notes"])
        self.assertEqual("needs_review", rows[0]["review_status"])
        self.assertEqual("display flicker", rows[0]["review_notes"])


if __name__ == "__main__":
    unittest.main()
