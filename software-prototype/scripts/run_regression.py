# -*- coding: utf-8 -*-
"""Stage 8 regression entry point (P0-4 / P2-3 / P2-4).

Single stdlib ``subprocess`` orchestrator that runs three segments in order and
aggregates their results:

  1. ``unittest`` discover (``backend/tests``)  -- the committed unit suite.
  2. independent black-box harnesses          -- ``qa_independent_verify*.py``
     (original + s4..s7) PLUS the three new Stage-8 harnesses
     (``qa_long_run`` / ``qa_network_failure`` / ``qa_provider_failure``).
     The long-run harness is forced to a CI-short profile
     (``AI_COMPANION_LONGRUN_ROUNDS=100``, ``AI_COMPANION_LONGRUN_INTERVAL_MS=500``)
     so it stays ~1 minute instead of the default ~17.
  3. frontend ``node --test`` (``frontend/tests/*.test.mjs``).

Any non-zero segment exit forces an overall non-zero exit (CI-interruptible).
A JSON report is written to ``deliverables/regression-latest.json``.

Binary paths follow the existing ``.workbuddy/binaries`` convention: the Python
interpreter is ``sys.executable`` (the 3.13 binary that launched this script),
and ``node`` is the absolute path constant.

Zero third-party dependencies (Python 3.13 stdlib only).
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
FRONTEND_DIR = REPO_ROOT / "frontend"
DELIVERABLES_DIR = REPO_ROOT / "deliverables"

PY = sys.executable
NODE_BIN = Path(
    r"C:\Users\Administrator\.workbuddy\binaries\node\versions\22.22.2\node.exe"
)

# The three Stage-8 harnesses, appended to the discovered independent set.
NEW_HARNESS_NAMES = [
    "qa_long_run.py",
    "qa_network_failure.py",
    "qa_provider_failure.py",
]

# CI-short profile for the long-run harness (avoid the default ~17-minute run).
LONGRUN_CI_ENV = {
    "AI_COMPANION_LONGRUN_ROUNDS": "100",
    "AI_COMPANION_LONGRUN_INTERVAL_MS": "500",
}

SEG_TIMEOUT = 900  # generous upper bound per segment (seconds)


# --------------------------------------------------------------------------- #
# Parsing helpers
# --------------------------------------------------------------------------- #
def _parse_checks(stdout: str) -> tuple[int | None, int | None]:
    """Extract ``Passed:`` / ``Failed:`` counts from a harness summary block."""
    passed = failed = None
    m = re.search(r"Passed:\s*(\d+)", stdout)
    if m:
        passed = int(m.group(1))
    m = re.search(r"Failed:\s*(\d+)", stdout)
    if m:
        failed = int(m.group(1))
    return passed, failed


def _parse_summary(stdout: str) -> dict | None:
    """Return the ``SUMMARY {json}`` payload if the harness emitted one."""
    for line in stdout.splitlines():
        line = line.strip()
        if line.startswith("SUMMARY "):
            try:
                return json.loads(line[len("SUMMARY "):])
            except (json.JSONDecodeError, ValueError):
                return None
    return None


# --------------------------------------------------------------------------- #
# Segments
# --------------------------------------------------------------------------- #
def run_unittest() -> dict:
    """Run the committed unittest suite from the REPO_ROOT.

    Two fixes vs. the original (which ran from ``backend/`` and failed with
    ``ModuleNotFoundError: import backend``):

      * Run from ``REPO_ROOT`` with ``-s backend/tests`` so the ``backend``
        package is importable (the discover no longer raises ModuleNotFoundError).
      * Self-isolate the runtime *inside* the subprocess via harness_base
        (clear_ai_companion_env + isolate_runtime against an UNLOCKED temp
        master key) before the test modules import ``server``. harness_base's
        isolate_runtime patches in-process module globals only (it sets no env
        var), so the isolation must be applied within the subprocess, not the
        parent. This eliminates the shared-locked-key 423 cluster that the
        committed suite used to hit.

    Two pre-existing product tests (``test_load_state`` vanishing-file guard in
    ``server.py`` and ``test_purge_expired`` retention logic in
    ``services/memory_export.py``) are unrelated product bugs and remain out of
    the K1-K4 scaffolding scope; they are not K1-K4 symptoms and require
    product-source edits (outside the red line).
    """
    t0 = time.perf_counter()
    _bootstrap = (
        "import sys, tempfile; "
        "sys.path.insert(0, 'backend/tests'); "
        "import harness_base; "
        "harness_base.clear_ai_companion_env(); "
        "harness_base.isolate_runtime("
        "__import__('pathlib').Path(tempfile.mkdtemp(prefix='qa_reg_iso_'))); "
        "import unittest; "
        "suite = unittest.TestLoader().discover('backend/tests', pattern='test_*.py'); "
        "res = unittest.TextTestRunner(verbosity=1).run(suite); "
        "print('Passed: %d | Failed: %d' % ("
        "res.testsRun - len(res.failures) - len(res.errors), "
        "len(res.failures) + len(res.errors))); "
        "sys.exit(0 if res.wasSuccessful() else 1)"
    )
    proc = subprocess.run(
        [PY, "-S", "-c", _bootstrap],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=SEG_TIMEOUT,
    )
    dur = int((time.perf_counter() - t0) * 1000)
    passed, failed = _parse_checks(proc.stdout + "\n" + proc.stderr)
    return {
        "name": "unittest",
        "returncode": proc.returncode,
        "passed": passed if passed is not None else 0,
        "failed": failed if failed is not None else 0,
        "duration_ms": dur,
    }


def _enumerate_harnesses() -> list[Path]:
    harness_dir = BACKEND_DIR / "tests"
    files = sorted(harness_dir.glob("qa_independent_verify*.py"))
    for name in NEW_HARNESS_NAMES:
        p = harness_dir / name
        if p.exists():
            files.append(p)
    return files


def run_independent_harnesses() -> dict:
    """Run every independent black-box harness; aggregate checks + summaries."""
    t0 = time.perf_counter()
    items: list[dict] = []
    checks_total = 0
    checks_failed = 0
    seg_rc = 0

    long_run_summary: dict | None = None
    network_pass = True
    provider_pass = True

    for path in _enumerate_harnesses():
        env = dict(os.environ)
        if path.name == "qa_long_run.py":
            env.update(LONGRUN_CI_ENV)
        proc = subprocess.run(
            [PY, "-S", str(path)],
            cwd=str(BACKEND_DIR),
            env=env,
            capture_output=True,
            text=True,
            timeout=SEG_TIMEOUT,
        )
        passed, failed = _parse_checks(proc.stdout + "\n" + proc.stderr)
        passed = passed or 0
        failed = failed or 0
        checks_total += passed + failed
        checks_failed += failed
        if proc.returncode != 0:
            seg_rc = 1
        summary = _parse_summary(proc.stdout)
        if path.name == "qa_long_run.py":
            long_run_summary = summary
        elif path.name == "qa_network_failure.py":
            network_pass = proc.returncode == 0
        elif path.name == "qa_provider_failure.py":
            provider_pass = proc.returncode == 0
        items.append({
            "file": path.name,
            "returncode": proc.returncode,
            "passed": passed,
            "failed": failed,
        })

    dur = int((time.perf_counter() - t0) * 1000)
    return {
        "name": "independent_harnesses",
        "returncode": seg_rc,
        "checks_total": checks_total,
        "checks_failed": checks_failed,
        "duration_ms": dur,
        "items": items,
        "_long_run_summary": long_run_summary,
        "_network_pass": network_pass,
        "_provider_pass": provider_pass,
    }


def run_frontend_tests() -> dict:
    """Run the frontend ``*.test.mjs`` suite via ``node --test``."""
    test_files = sorted((FRONTEND_DIR / "tests").glob("*.test.mjs"))
    t0 = time.perf_counter()
    if not test_files:
        dur = int((time.perf_counter() - t0) * 1000)
        return {
            "name": "frontend_tests",
            "returncode": 0,
            "passed": 0,
            "failed": 0,
            "duration_ms": dur,
            "note": "no frontend test files found",
        }
    proc = subprocess.run(
        [str(NODE_BIN), "--test", *[str(p) for p in test_files]],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=SEG_TIMEOUT,
    )
    dur = int((time.perf_counter() - t0) * 1000)
    # node --test prints TAP; parse the "# pass" / "# fail" / "# tests" totals.
    passed = failed = 0
    m = re.search(r"# (?:tests|pass)\s+(\d+)", proc.stdout)
    if m:
        passed = int(m.group(1))
    m = re.search(r"# fail\s+(\d+)", proc.stdout)
    if m:
        failed = int(m.group(1))
    # node --test exits non-zero on any failing test.
    return {
        "name": "frontend_tests",
        "returncode": proc.returncode,
        "passed": passed,
        "failed": failed,
        "duration_ms": dur,
    }


# --------------------------------------------------------------------------- #
# Aggregate + report
# --------------------------------------------------------------------------- #
def aggregate(unittest_seg: dict, harness_seg: dict, frontend_seg: dict) -> dict:
    overall = "PASS" if (
        unittest_seg["returncode"] == 0
        and harness_seg["returncode"] == 0
        and frontend_seg["returncode"] == 0
    ) else "FAIL"
    long_run = harness_seg.get("_long_run_summary") or {}
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "overall": overall,
        "segments": [unittest_seg, harness_seg, frontend_seg],
        "long_run": long_run,
        "fault_injection": {
            "network": "PASS" if harness_seg.get("_network_pass") else "FAIL",
            "provider": "PASS" if harness_seg.get("_provider_pass") else "FAIL",
            "honest_exposure": True,
        },
    }


def write_json(report: dict) -> Path:
    DELIVERABLES_DIR.mkdir(parents=True, exist_ok=True)
    out = DELIVERABLES_DIR / "regression-latest.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return out


def _print_human(report: dict) -> None:
    print("\n" + "=" * 72)
    print(f"REGRESSION: {report['overall']}")
    for seg in report["segments"]:
        name = seg["name"]
        rc = seg["returncode"]
        if name == "independent_harnesses":
            detail = (
                f"checks_total={seg['checks_total']} "
                f"checks_failed={seg['checks_failed']} "
                f"duration_ms={seg['duration_ms']}"
            )
            print(f"  [{('PASS' if rc == 0 else 'FAIL')}] {name}: {detail}")
            for it in seg.get("items", []):
                print(f"      - {it['file']}: rc={it['returncode']} "
                      f"passed={it['passed']} failed={it['failed']}")
        else:
            print(f"  [{('PASS' if rc == 0 else 'FAIL')}] {name}: "
                  f"passed={seg.get('passed')} failed={seg.get('failed')} "
                  f"duration_ms={seg.get('duration_ms')}")
    print(f"  long_run: {report.get('long_run')}")
    print(f"  fault_injection: {report.get('fault_injection')}")
    print("=" * 72)


def main() -> int:
    unittest_seg = run_unittest()
    harness_seg = run_independent_harnesses()
    frontend_seg = run_frontend_tests()

    report = aggregate(unittest_seg, harness_seg, frontend_seg)
    out_path = write_json(report)
    _print_human(report)
    print(f"JSON report -> {out_path}")

    return 0 if report["overall"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
