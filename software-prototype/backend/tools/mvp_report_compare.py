# -*- coding: utf-8 -*-
"""Compare MVP demo reports across hardware samples."""

from __future__ import annotations

import argparse
import csv
import io
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_REPORTS_DIR = ROOT / "runtime-data"
CSV_COLUMNS = [
    "source_file",
    "ok",
    "status",
    "sample_run_status",
    "tested_at",
    "test_operator",
    "test_location",
    "test_purpose",
    "test_notes",
    "review_status",
    "review_notes",
    "pass_rate",
    "total_scenarios",
    "passed_scenarios",
    "failed_scenarios_count",
    "supplier_name",
    "hardware_sample_id",
    "firmware_version",
    "test_batch_id",
    "hardware_notes",
    "adapter",
    "adapter_type",
    "device_id",
    "server_version",
    "device_adapter",
    "device_adapter_status",
    "failed_scenarios",
    "failure_errors",
]


class ReportCompareError(RuntimeError):
    """Raised when report comparison input is unusable."""


def _text(value: Any) -> str:
    return "" if value is None else str(value)


def _read_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    if not isinstance(payload, dict):
        raise ReportCompareError(f"report is not a JSON object: {path}")
    return payload


def _report_paths(paths: list[str | Path]) -> list[Path]:
    discovered: list[Path] = []
    for raw_path in paths:
        path = Path(raw_path)
        if path.is_dir():
            discovered.extend(sorted(candidate for candidate in path.glob("*.json") if candidate.is_file()))
        elif path.is_file():
            discovered.append(path)
        else:
            raise ReportCompareError(f"report path does not exist: {path}")
    return sorted(discovered, key=lambda item: str(item).lower())


def _readiness_scenario(report: dict[str, Any]) -> dict[str, Any]:
    scenarios = report.get("scenarios", [])
    if not isinstance(scenarios, list):
        return {}
    for scenario in scenarios:
        if isinstance(scenario, dict) and scenario.get("name") == "readiness_visibility":
            return scenario
    return {}


def _non_empty_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _timezone_aware_iso_timestamp(value: Any) -> bool:
    if not _non_empty_text(value):
        return False
    if re.fullmatch(
        r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})",
        value,
    ) is None:
        return False
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    return parsed.utcoffset() is not None


def sample_run_status(report_status: str, test_record: Any) -> str:
    if report_status != "pass":
        return "blocked"
    if not isinstance(test_record, dict):
        return "needs_review"
    required_fields = {
        "schema_version",
        "tested_at",
        "test_operator",
        "test_location",
        "test_purpose",
        "test_notes",
        "review_status",
        "review_notes",
    }
    if not required_fields.issubset(test_record):
        return "needs_review"
    if test_record.get("schema_version") != "mvp.sample_test_record.v1":
        return "needs_review"
    if not _timezone_aware_iso_timestamp(test_record.get("tested_at")):
        return "needs_review"
    if not _non_empty_text(test_record.get("test_operator")):
        return "needs_review"
    if test_record.get("test_location") is not None and not _non_empty_text(test_record.get("test_location")):
        return "needs_review"
    test_purpose = test_record.get("test_purpose")
    if not isinstance(test_purpose, str) or test_purpose not in {
        "supplier_sample",
        "regression",
        "comparison",
        "other",
    }:
        return "needs_review"
    if test_record.get("test_notes") is not None and not _non_empty_text(test_record.get("test_notes")):
        return "needs_review"
    if test_purpose == "other" and not _non_empty_text(test_record.get("test_notes")):
        return "needs_review"
    if test_record.get("review_status") != "not_flagged":
        return "needs_review"
    if test_record.get("review_notes") is not None and not _non_empty_text(test_record.get("review_notes")):
        return "needs_review"
    return "pass"


def flatten_report(path: Path, report: dict[str, Any]) -> dict[str, Any]:
    hardware = report.get("hardware_sample", {})
    evaluation = report.get("evaluation", {})
    raw_test_record = report.get("sample_test_record")
    test_record = raw_test_record if isinstance(raw_test_record, dict) else {}
    readiness = _readiness_scenario(report)
    if not isinstance(hardware, dict):
        hardware = {}
    if not isinstance(evaluation, dict):
        evaluation = {}

    failures = evaluation.get("failures", [])
    if not isinstance(failures, list):
        failures = []
    failure_names = [
        _text(failure.get("name"))
        for failure in failures
        if isinstance(failure, dict) and failure.get("name")
    ]
    failure_errors = [
        _text(failure.get("error"))
        for failure in failures
        if isinstance(failure, dict) and failure.get("error")
    ]

    return {
        "source_file": path.name,
        "ok": report.get("ok") is True,
        "status": _text(evaluation.get("status")),
        "sample_run_status": sample_run_status(_text(evaluation.get("status")), raw_test_record),
        "tested_at": _text(test_record.get("tested_at")),
        "test_operator": _text(test_record.get("test_operator")),
        "test_location": _text(test_record.get("test_location")),
        "test_purpose": _text(test_record.get("test_purpose")),
        "test_notes": _text(test_record.get("test_notes")),
        "review_status": _text(test_record.get("review_status")),
        "review_notes": _text(test_record.get("review_notes")),
        "pass_rate": evaluation.get("pass_rate", ""),
        "total_scenarios": evaluation.get("total_scenarios", ""),
        "passed_scenarios": evaluation.get("passed_scenarios", ""),
        "failed_scenarios_count": evaluation.get("failed_scenarios", ""),
        "supplier_name": _text(hardware.get("supplier_name")),
        "hardware_sample_id": _text(hardware.get("hardware_sample_id")),
        "firmware_version": _text(hardware.get("firmware_version")),
        "test_batch_id": _text(hardware.get("test_batch_id")),
        "hardware_notes": _text(hardware.get("notes")),
        "adapter": _text(report.get("adapter")),
        "adapter_type": _text(hardware.get("adapter_type")),
        "device_id": _text(report.get("device_id")),
        "server_version": _text(readiness.get("server_version")),
        "device_adapter": _text(readiness.get("device_adapter")),
        "device_adapter_status": _text(readiness.get("device_adapter_status")),
        "failed_scenarios": "; ".join(failure_names),
        "failure_errors": "; ".join(failure_errors),
    }


def build_comparison(paths: list[str | Path]) -> dict[str, Any]:
    report_paths = _report_paths(paths)
    if not report_paths:
        raise ReportCompareError("no JSON reports found")
    items = [flatten_report(path, _read_json(path)) for path in report_paths]
    return {
        "schema_version": "mvp.report_compare.v1",
        "count": len(items),
        "items": items,
    }


def render_comparison(comparison: dict[str, Any], output_format: str) -> str:
    items = comparison.get("items", [])
    if output_format == "json":
        return json.dumps(comparison, ensure_ascii=False, indent=2) + "\n"
    if output_format == "jsonl":
        return "".join(json.dumps(item, ensure_ascii=False) + "\n" for item in items if isinstance(item, dict))
    if output_format == "csv":
        buffer = io.StringIO()
        writer = csv.DictWriter(buffer, fieldnames=CSV_COLUMNS, extrasaction="ignore", lineterminator="\n")
        writer.writeheader()
        for item in items:
            if isinstance(item, dict):
                writer.writerow(item)
        return buffer.getvalue()
    raise ReportCompareError(f"unsupported output format: {output_format}")


def write_output(content: str, output_file: str | Path) -> Path:
    output_path = Path(output_file)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(content, encoding="utf-8")
    return output_path


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Compare MVP demo reports.")
    parser.add_argument("reports", nargs="*", help="MVP demo report files or directories.")
    parser.add_argument("--reports-dir", action="append", default=[], help="Directory containing MVP demo JSON reports.")
    parser.add_argument("--format", choices=["csv", "json", "jsonl"], default="csv")
    parser.add_argument("--output-file", default="")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    paths = [*args.reports_dir, *args.reports] or [DEFAULT_REPORTS_DIR]
    try:
        comparison = build_comparison(paths)
        content = render_comparison(comparison, args.format)
    except (OSError, json.JSONDecodeError, ReportCompareError) as exc:
        print(
            json.dumps(
                {
                    "schema_version": "mvp.report_compare.error.v1",
                    "ok": False,
                    "error": f"{type(exc).__name__}: {exc}",
                },
                ensure_ascii=False,
                indent=2,
            ),
            file=sys.stderr,
        )
        return 2

    if args.output_file:
        write_output(content, args.output_file)
    print(content, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
