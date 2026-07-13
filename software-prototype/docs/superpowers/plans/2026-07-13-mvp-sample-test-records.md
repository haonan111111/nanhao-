# MVP Sample Test Records Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add traceable sample-test context, human review flags, backward-compatible comparison status, and an executable supplier-sample acceptance guide without changing the existing automatic MVP pass/fail result.

**Architecture:** Keep physical sample identity in the existing `hardware_sample` object and add a separate top-level `sample_test_record` object for test context. PowerShell entrypoints collect and validate operator input, Python generates the timestamp and report object, and the comparison tool flattens both objects while deriving a non-procurement `sample_run_status`.

**Tech Stack:** Python 3.12 standard library, `unittest`, PowerShell 5.1-compatible scripts, JSON, CSV, Markdown, Git.

## Global Constraints

- Do not change the five existing MVP scenarios or `evaluation.status` semantics.
- `needs_review` must not change JSON top-level `ok` or the automatic script exit code.
- Do not treat `sample_run_status=pass` as a procurement acceptance decision.
- Do not invent numeric optical, latency, thermal, noise, or endurance thresholds before hardware selection and measurement.
- Preserve old `mvp.demo_check.v1` and `mvp.hardware_sample.v1` reports; add `mvp.sample_test_record.v1` as a separate object.
- Old passing reports without `sample_test_record` must be classified as `needs_review`; old blocked reports remain `blocked`.
- Optional text is trimmed; blank values become JSON `null` and empty CSV cells.
- Do not add dependencies or write secrets, Wi-Fi credentials, Tokens, or complete user conversations to reports or documentation.
- Use `pymanager exec -3.12` for Python verification; do not fall back to a different runtime.

---

### Task 1: Structured Sample Test Record in JSON

**Files:**
- Modify: `software-prototype/backend/tools/mvp_demo_check.py:12`
- Modify: `software-prototype/backend/tools/mvp_demo_check.py:404`
- Modify: `software-prototype/backend/tools/mvp_demo_check.py:417`
- Modify: `software-prototype/backend/tools/mvp_demo_check.py:461`
- Test: `software-prototype/backend/tests/test_mvp_demo_check.py`

**Interfaces:**
- Consumes: optional `test_metadata: dict[str, Any]` from CLI or direct `run_demo()` callers.
- Produces: `build_sample_test_record(metadata: dict[str, Any] | None = None, *, tested_at: str | None = None) -> dict[str, Any]`.
- Produces: report key `sample_test_record` with schema `mvp.sample_test_record.v1`.
- Produces CLI flags: `--test-operator`, `--test-location`, `--test-purpose`, `--test-notes`, `--review-status`, `--review-notes`.

- [ ] **Step 1: Write failing CLI and record-model tests**

Add `from datetime import datetime` to `test_mvp_demo_check.py`. Extend `test_cli_help_works_when_script_is_executed_by_path` with:

```python
self.assertIn("--test-operator", completed.stdout)
self.assertIn("--test-location", completed.stdout)
self.assertIn("--test-purpose", completed.stdout)
self.assertIn("--test-notes", completed.stdout)
self.assertIn("--review-status", completed.stdout)
self.assertIn("--review-notes", completed.stdout)
```

Add these tests to `MvpDemoCheckTests`:

```python
def test_run_demo_records_normalized_sample_test_context(self) -> None:
    demo = self.load_module()

    result = demo.run_demo(
        FakeMvpDemoClient(),
        adapter=DemoAdapter(),
        device_id="prototype-device",
        limit=20,
        test_metadata={
            "test_operator": "  QA One  ",
            "test_location": " Bench 3 ",
            "test_purpose": " comparison ",
            "test_notes": " side-by-side run ",
            "review_status": " needs_review ",
            "review_notes": " display flicker at startup ",
        },
    )

    self.assertTrue(result["ok"])
    self.assertEqual("pass", result["evaluation"]["status"])
    record = result["sample_test_record"]
    self.assertEqual("mvp.sample_test_record.v1", record["schema_version"])
    self.assertEqual("QA One", record["test_operator"])
    self.assertEqual("Bench 3", record["test_location"])
    self.assertEqual("comparison", record["test_purpose"])
    self.assertEqual("side-by-side run", record["test_notes"])
    self.assertEqual("needs_review", record["review_status"])
    self.assertEqual("display flicker at startup", record["review_notes"])
    parsed = datetime.fromisoformat(record["tested_at"])
    self.assertIsNotNone(parsed.utcoffset())

def test_sample_test_record_defaults_and_validation(self) -> None:
    demo = self.load_module()

    record = demo.build_sample_test_record({}, tested_at="2026-07-13T10:30:00+08:00")
    self.assertEqual(
        {
            "schema_version": "mvp.sample_test_record.v1",
            "tested_at": "2026-07-13T10:30:00+08:00",
            "test_operator": None,
            "test_location": None,
            "test_purpose": "supplier_sample",
            "test_notes": None,
            "review_status": "not_flagged",
            "review_notes": None,
        },
        record,
    )

    with self.assertRaisesRegex(ValueError, "unsupported test purpose"):
        demo.build_sample_test_record({"test_purpose": "purchase_decision"})
    with self.assertRaisesRegex(ValueError, "review_notes is required"):
        demo.build_sample_test_record({"review_status": "needs_review"})
    with self.assertRaisesRegex(ValueError, "test_notes is required"):
        demo.build_sample_test_record({"test_purpose": "other"})
```

- [ ] **Step 2: Run the focused test and confirm the red state**

Run:

```powershell
pymanager exec -3.12 -m unittest software-prototype.backend.tests.test_mvp_demo_check
```

Expected: FAIL because the new CLI flags, `build_sample_test_record`, `test_metadata` parameter, and report object do not exist.

- [ ] **Step 3: Implement the sample-test record builder**

Add the import and constants near the top of `mvp_demo_check.py`:

```python
from datetime import datetime

TEST_PURPOSES = ("supplier_sample", "regression", "comparison", "other")
REVIEW_STATUSES = ("not_flagged", "needs_review")
```

Add this function immediately after `build_hardware_sample`:

```python
def build_sample_test_record(
    metadata: dict[str, Any] | None = None,
    *,
    tested_at: str | None = None,
) -> dict[str, Any]:
    metadata = metadata or {}
    test_purpose = _optional_text(metadata.get("test_purpose")) or "supplier_sample"
    review_status = _optional_text(metadata.get("review_status")) or "not_flagged"
    test_notes = _optional_text(metadata.get("test_notes"))
    review_notes = _optional_text(metadata.get("review_notes"))

    if test_purpose not in TEST_PURPOSES:
        raise ValueError(f"unsupported test purpose: {test_purpose}")
    if review_status not in REVIEW_STATUSES:
        raise ValueError(f"unsupported review status: {review_status}")
    if test_purpose == "other" and test_notes is None:
        raise ValueError("test_notes is required when test_purpose is other")
    if review_status == "needs_review" and review_notes is None:
        raise ValueError("review_notes is required when review_status is needs_review")

    return {
        "schema_version": "mvp.sample_test_record.v1",
        "tested_at": _optional_text(tested_at)
        or datetime.now().astimezone().isoformat(timespec="seconds"),
        "test_operator": _optional_text(metadata.get("test_operator")),
        "test_location": _optional_text(metadata.get("test_location")),
        "test_purpose": test_purpose,
        "test_notes": test_notes,
        "review_status": review_status,
        "review_notes": review_notes,
    }
```

- [ ] **Step 4: Attach the record to successful and error reports**

Extend `run_demo` with `test_metadata` and build the record before running scenarios:

```python
def run_demo(
    client: MvpDemoClient,
    *,
    adapter: DeviceAdapter | None = None,
    device_id: str = "prototype-device",
    limit: int = 20,
    sample_metadata: dict[str, Any] | None = None,
    test_metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    adapter = adapter or get_device_adapter()
    sample_test_record = build_sample_test_record(test_metadata)
```

Add the object beside `hardware_sample` in the existing return dictionary:

```python
"hardware_sample": build_hardware_sample(adapter.name, sample_metadata),
"sample_test_record": sample_test_record,
"evaluation": evaluation,
```

Extend `build_parser()` with:

```python
parser.add_argument("--test-operator", default="")
parser.add_argument("--test-location", default="")
parser.add_argument("--test-purpose", choices=TEST_PURPOSES, default="supplier_sample")
parser.add_argument("--test-notes", default="")
parser.add_argument("--review-status", choices=REVIEW_STATUSES, default="not_flagged")
parser.add_argument("--review-notes", default="")
```

In `main()`, construct and validate the metadata before contacting the backend:

```python
parser = build_parser()
args = parser.parse_args(argv)
client = HttpMvpDemoClient(args.base_url)
adapter = get_device_adapter(args.adapter)
test_metadata = {
    "test_operator": args.test_operator,
    "test_location": args.test_location,
    "test_purpose": args.test_purpose,
    "test_notes": args.test_notes,
    "review_status": args.review_status,
    "review_notes": args.review_notes,
}
try:
    build_sample_test_record(test_metadata)
except ValueError as exc:
    parser.error(str(exc))
```

Pass `test_metadata=test_metadata` into `run_demo()`. Add the same object to the network-error report without altering `ok` or the return-code rule:

```python
"hardware_sample": build_hardware_sample(adapter.name, sample_metadata),
"sample_test_record": build_sample_test_record(test_metadata),
"error": f"{type(exc).__name__}: {exc}",
```

- [ ] **Step 5: Run focused tests and commit**

Run:

```powershell
pymanager exec -3.12 -m unittest software-prototype.backend.tests.test_mvp_demo_check
pymanager exec -3.12 -m compileall -q software-prototype\backend\tools\mvp_demo_check.py
```

Expected: all `test_mvp_demo_check` tests pass and compileall exits 0.

Commit:

```powershell
& 'C:\Program Files\Git\cmd\git.exe' add software-prototype/backend/tools/mvp_demo_check.py software-prototype/backend/tests/test_mvp_demo_check.py
& 'C:\Program Files\Git\cmd\git.exe' commit -m "feat: record mvp sample test context"
```

---

### Task 2: PowerShell Input Contract and Validation

**Files:**
- Modify: `software-prototype/scripts/Run-MvpDemo.ps1:1`
- Modify: `software-prototype/scripts/Start-MvpDemo.ps1:1`
- Modify: `software-prototype/scripts/Run-MvpSample.ps1:1`
- Modify: `software-prototype/backend/tests/test_mvp_demo_check.py`
- Test: `software-prototype/backend/tests/test_start_scripts.py`

**Interfaces:**
- Consumes: Task 1 CLI flags and `Run-MvpSample.ps1` operator input.
- Produces PowerShell parameters: `TestOperator`, `TestLocation`, `TestPurpose`, `TestNotes`, `ReviewStatus`, `ReviewNotes`.
- Enforces: `TestOperator` required for formal sample runs; `other` requires `TestNotes`; `needs_review` requires `ReviewNotes`.

- [ ] **Step 1: Write failing wrapper and early-validation tests**

Add `import subprocess` to `test_start_scripts.py`. Extend the existing script-content tests with these exact assertions:

```python
for field in (
    "TestOperator",
    "TestLocation",
    "TestPurpose",
    "TestNotes",
    "ReviewStatus",
    "ReviewNotes",
):
    self.assertIn(field, content)
```

Extend `test_powershell_wrapper_exists` in `test_mvp_demo_check.py` with:

```python
self.assertIn("--test-operator", content)
self.assertIn("--test-location", content)
self.assertIn("--test-purpose", content)
self.assertIn("--test-notes", content)
self.assertIn("--review-status", content)
self.assertIn("--review-notes", content)
```

Add these tests to `StartScriptTests`:

```python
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
```

- [ ] **Step 2: Run focused tests and confirm the red state**

Run:

```powershell
pymanager exec -3.12 -m unittest software-prototype.backend.tests.test_mvp_demo_check software-prototype.backend.tests.test_start_scripts
```

Expected: FAIL because the PowerShell parameters, forwarding flags, and early validations are absent.

- [ ] **Step 3: Add the parameter contract to all three scripts**

Replace the `Run-MvpDemo.ps1` parameter block with:

```powershell
param(
    [string]$BaseUrl = "http://127.0.0.1:8787",
    [string]$DeviceId = "prototype-device",
    [int]$Limit = 20,
    [string]$Adapter = "",
    [string]$ReportFile = "",
    [string]$SupplierName = "",
    [string]$HardwareSampleId = "",
    [string]$FirmwareVersion = "",
    [string]$HardwareNotes = "",
    [string]$TestBatchId = "",
    [string]$TestOperator = "",
    [string]$TestLocation = "",
    [ValidateSet("supplier_sample", "regression", "comparison", "other")]
    [string]$TestPurpose = "supplier_sample",
    [string]$TestNotes = "",
    [ValidateSet("not_flagged", "needs_review")]
    [string]$ReviewStatus = "not_flagged",
    [string]$ReviewNotes = ""
)
```

Replace the `Start-MvpDemo.ps1` parameter block with:

```powershell
param(
    [switch]$OpenBrowser,
    [string]$BaseUrl = "http://127.0.0.1:8787",
    [string]$ReportFile = "",
    [string]$SupplierName = "",
    [string]$HardwareSampleId = "",
    [string]$FirmwareVersion = "",
    [string]$HardwareNotes = "",
    [string]$TestBatchId = "",
    [string]$TestOperator = "",
    [string]$TestLocation = "",
    [ValidateSet("supplier_sample", "regression", "comparison", "other")]
    [string]$TestPurpose = "supplier_sample",
    [string]$TestNotes = "",
    [ValidateSet("not_flagged", "needs_review")]
    [string]$ReviewStatus = "not_flagged",
    [string]$ReviewNotes = ""
)
```

Replace the `Run-MvpSample.ps1` parameter block with:

```powershell
param(
    [string]$SupplierName = "",
    [string]$HardwareSampleId = "",
    [string]$FirmwareVersion = "",
    [string]$TestBatchId = "",
    [string]$HardwareNotes = "",
    [string]$TestOperator = "",
    [string]$TestLocation = "",
    [ValidateSet("supplier_sample", "regression", "comparison", "other")]
    [string]$TestPurpose = "supplier_sample",
    [string]$TestNotes = "",
    [ValidateSet("not_flagged", "needs_review")]
    [string]$ReviewStatus = "not_flagged",
    [string]$ReviewNotes = "",
    [string]$ReportsDir = "",
    [string]$ComparisonFile = "",
    [string]$BaseUrl = "http://127.0.0.1:8787",
    [switch]$OpenBrowser,
    [switch]$UpdateComparison
)
```

- [ ] **Step 4: Forward fields from PowerShell to Python**

In `Run-MvpDemo.ps1`, append these arguments after the existing batch metadata logic:

```powershell
if (-not [string]::IsNullOrWhiteSpace($TestOperator)) {
    $arguments += "--test-operator"
    $arguments += $TestOperator
}
if (-not [string]::IsNullOrWhiteSpace($TestLocation)) {
    $arguments += "--test-location"
    $arguments += $TestLocation
}
$arguments += "--test-purpose"
$arguments += $TestPurpose
if (-not [string]::IsNullOrWhiteSpace($TestNotes)) {
    $arguments += "--test-notes"
    $arguments += $TestNotes
}
$arguments += "--review-status"
$arguments += $ReviewStatus
if (-not [string]::IsNullOrWhiteSpace($ReviewNotes)) {
    $arguments += "--review-notes"
    $arguments += $ReviewNotes
}
```

In `Start-MvpDemo.ps1`, extend the existing `Run-MvpDemo.ps1` call:

```powershell
-TestBatchId $TestBatchId `
-TestOperator $TestOperator `
-TestLocation $TestLocation `
-TestPurpose $TestPurpose `
-TestNotes $TestNotes `
-ReviewStatus $ReviewStatus `
-ReviewNotes $ReviewNotes
```

In both `Start-MvpDemo.ps1` calls inside `Run-MvpSample.ps1`, forward the same six fields with the same names.

- [ ] **Step 5: Add formal sample-run validation before directory creation or startup**

Place these checks in `Run-MvpSample.ps1` after the existing supplier/sample checks and before any `New-Item` or startup call:

```powershell
if ([string]::IsNullOrWhiteSpace($TestOperator)) {
    Fail-MvpSample "TestOperator is required for traceable sample reports."
}

if ($TestPurpose -eq "other" -and [string]::IsNullOrWhiteSpace($TestNotes)) {
    Fail-MvpSample "TestNotes is required when TestPurpose is other."
}

if ($ReviewStatus -eq "needs_review" -and [string]::IsNullOrWhiteSpace($ReviewNotes)) {
    Fail-MvpSample "ReviewNotes is required when ReviewStatus is needs_review."
}
```

- [ ] **Step 6: Run focused tests and commit**

Run:

```powershell
pymanager exec -3.12 -m unittest software-prototype.backend.tests.test_mvp_demo_check software-prototype.backend.tests.test_start_scripts
```

Expected: both modules pass, including subprocess checks that fail before backend startup.

Commit:

```powershell
& 'C:\Program Files\Git\cmd\git.exe' add software-prototype/scripts/Run-MvpDemo.ps1 software-prototype/scripts/Start-MvpDemo.ps1 software-prototype/scripts/Run-MvpSample.ps1 software-prototype/backend/tests/test_mvp_demo_check.py software-prototype/backend/tests/test_start_scripts.py
& 'C:\Program Files\Git\cmd\git.exe' commit -m "feat: validate mvp sample test input"
```

---

### Task 3: Backward-Compatible CSV Classification

**Files:**
- Modify: `software-prototype/backend/tools/mvp_report_compare.py:17`
- Modify: `software-prototype/backend/tools/mvp_report_compare.py:80`
- Test: `software-prototype/backend/tests/test_mvp_report_compare.py`

**Interfaces:**
- Consumes: optional top-level `sample_test_record` from Task 1 and existing `evaluation.status`.
- Produces: CSV fields `sample_run_status`, `tested_at`, `test_operator`, `test_location`, `test_purpose`, `test_notes`, `review_status`, `review_notes`.
- Produces: `sample_run_status(report_status: str, test_record: Any) -> str` so malformed legacy input is handled conservatively.

- [ ] **Step 1: Write failing new-record and legacy-record tests**

Extend `make_report` with an optional record and only add it when present:

```python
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
```

For the passing report in `test_build_comparison_flattens_supplier_and_failure_fields`, supply:

```python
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
```

Add assertions:

```python
self.assertEqual("pass", rows[0]["sample_run_status"])
self.assertEqual("2026-07-13T10:30:00+08:00", rows[0]["tested_at"])
self.assertEqual("QA One", rows[0]["test_operator"])
self.assertEqual("comparison", rows[0]["test_purpose"])
self.assertEqual("blocked", rows[1]["sample_run_status"])
```

Add a legacy and review-status test:

```python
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
    valid_record = {
        "schema_version": "mvp.sample_test_record.v1",
        "tested_at": "2026-07-13T10:30:00+08:00",
        "test_operator": "QA One",
        "test_location": "Bench 3",
        "test_purpose": "comparison",
        "test_notes": "side-by-side run",
        "review_status": "not_flagged",
        "review_notes": None,
    }
    self.assertEqual("pass", compare.sample_run_status("pass", valid_record))

    for invalid_record in (
        {**valid_record, "tested_at": None},
        {key: value for key, value in valid_record.items() if key != "test_operator"},
        {**valid_record, "tested_at": "2026-07-13T10:30:00"},
        {**valid_record, "test_purpose": "production"},
        {**valid_record, "test_location": 3},
        {**valid_record, "test_notes": 3},
    ):
        self.assertEqual("needs_review", compare.sample_run_status("pass", invalid_record))
```

Add these fields to the item in `test_render_csv_outputs_reviewable_rows`:

```python
"sample_run_status": "needs_review",
"tested_at": "2026-07-13T10:30:00+08:00",
"test_operator": "QA One",
"test_location": "Bench 3",
"test_purpose": "comparison",
"test_notes": "side-by-side run",
"review_status": "needs_review",
"review_notes": "display flicker",
```

Add these assertions after parsing the CSV:

```python
self.assertEqual("needs_review", rows[0]["sample_run_status"])
self.assertEqual("2026-07-13T10:30:00+08:00", rows[0]["tested_at"])
self.assertEqual("QA One", rows[0]["test_operator"])
self.assertEqual("Bench 3", rows[0]["test_location"])
self.assertEqual("comparison", rows[0]["test_purpose"])
self.assertEqual("side-by-side run", rows[0]["test_notes"])
self.assertEqual("needs_review", rows[0]["review_status"])
self.assertEqual("display flicker", rows[0]["review_notes"])
```

- [ ] **Step 2: Run focused comparison tests and confirm the red state**

Run:

```powershell
pymanager exec -3.12 -m unittest software-prototype.backend.tests.test_mvp_report_compare
```

Expected: FAIL because the status helper and new flattened columns do not exist.

- [ ] **Step 3: Add safe status derivation and CSV columns**

Insert these columns after `status` in `CSV_COLUMNS`:

```python
"sample_run_status",
"tested_at",
"test_operator",
"test_location",
"test_purpose",
"test_notes",
"review_status",
"review_notes",
```

Add strict record validation before `flatten_report`. The helper must retain this behavior:

```python
def sample_run_status(report_status: str, test_record: Any) -> str:
    if report_status != "pass":
        return "blocked"
    # A pass requires a complete, semantically valid Task 1 record.
    if not complete_valid_sample_test_record(test_record):
        return "needs_review"
    return "pass"
```

`complete_valid_sample_test_record` must reject any non-dictionary record; require the exact schema, `tested_at` matching exactly `YYYY-MM-DDTHH:MM:SS` with optional `.1` to `.6` fractional digits followed by `Z` or `±HH:MM`, then standard-library parsing and timezone awareness, a non-empty string `test_operator`, nullable-or-non-empty-string `test_location`, one of `supplier_sample`/`regression`/`comparison`/`other` for `test_purpose`, nullable-or-non-empty-string `test_notes` with non-empty notes for `other`, exact `review_status=not_flagged`, and nullable-or-non-empty-string `review_notes`. Missing fields, wrong types, invalid or naive timestamps, unknown values, and failed conditional rules return `needs_review`; extra fields are ignored.

- [ ] **Step 4: Flatten the record without mutating source reports**

At the start of `flatten_report`, read the record separately from hardware identity:

```python
raw_test_record = report.get("sample_test_record")
test_record = raw_test_record if isinstance(raw_test_record, dict) else {}
```

Add these fields to the returned row immediately after existing `status`:

```python
"sample_run_status": sample_run_status(_text(evaluation.get("status")), raw_test_record),
"tested_at": _text(test_record.get("tested_at")),
"test_operator": _text(test_record.get("test_operator")),
"test_location": _text(test_record.get("test_location")),
"test_purpose": _text(test_record.get("test_purpose")),
"test_notes": _text(test_record.get("test_notes")),
"review_status": _text(test_record.get("review_status")),
"review_notes": _text(test_record.get("review_notes")),
```

- [ ] **Step 5: Run focused tests and commit**

Run:

```powershell
pymanager exec -3.12 -m unittest software-prototype.backend.tests.test_mvp_report_compare
pymanager exec -3.12 -m compileall -q software-prototype\backend\tools\mvp_report_compare.py
```

Expected: comparison tests pass and compileall exits 0.

Commit:

```powershell
& 'C:\Program Files\Git\cmd\git.exe' add software-prototype/backend/tools/mvp_report_compare.py software-prototype/backend/tests/test_mvp_report_compare.py
& 'C:\Program Files\Git\cmd\git.exe' commit -m "feat: classify mvp sample runs"
```

---

### Task 4: Executable Acceptance Guide and End-to-End Verification

**Files:**
- Create: `software-prototype/docs/MVP_SAMPLE_ACCEPTANCE.md`
- Modify: `software-prototype/README.md:64`
- Modify: `software-prototype/SOFTWARE_TEST_PLAN.md:192`
- Test: `software-prototype/backend/tests/test_start_scripts.py`

**Interfaces:**
- Consumes: Task 2 sample-run parameters and Task 3 CSV status fields.
- Produces: an operator-facing checklist and one copyable command for a traceable sample run.
- Produces: explicit wording that software pass does not equal hardware procurement acceptance.

- [ ] **Step 1: Write a failing documentation-contract test**

Add this test to `StartScriptTests`:

```python
def test_sample_acceptance_guide_documents_traceable_safe_workflow(self) -> None:
    guide = ROOT / "docs" / "MVP_SAMPLE_ACCEPTANCE.md"

    self.assertTrue(guide.exists(), "MVP_SAMPLE_ACCEPTANCE.md should exist")
    content = guide.read_text(encoding="utf-8")
    self.assertIn("TestOperator", content)
    self.assertIn("needs_review", content)
    self.assertIn("sample_run_status", content)
    self.assertIn("不代表整机采购验收通过", content)
    self.assertIn("不得在参数、备注、报告或截图中写入", content)
```

Run:

```powershell
pymanager exec -3.12 -m unittest software-prototype.backend.tests.test_start_scripts
```

Expected: FAIL because `docs/MVP_SAMPLE_ACCEPTANCE.md` does not exist.

- [ ] **Step 2: Create the executable acceptance guide**

Create `docs/MVP_SAMPLE_ACCEPTANCE.md` with this structure and exact rules:

````markdown
# MVP 样机实测验收表

## 使用边界

本表用于记录供应商样机的 MVP 软件链路和人工观察事实。`sample_run_status=pass` 不代表整机采购验收通过，真实光学、音频、温升和连续运行指标需在硬件型号确定后另行设定量化门槛。

## 测试前记录

| 字段 | 必填 | 记录要求 |
| --- | --- | --- |
| 供应商 | 是 | 使用合同或样机标签上的名称 |
| 样机编号 | 是 | 每台样机使用稳定且唯一的编号 |
| 固件版本 | 建议 | 无法读取时留空并在测试备注说明 |
| 测试批次 | 建议 | 同一轮横向对比使用同一批次 ID |
| 测试人员 | 是 | 记录实际操作人 |
| 测试地点 | 否 | 记录实验台或房间名称 |
| 测试目的 | 是 | supplier_sample、regression、comparison 或 other |

## 执行命令

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "C:\Users\Administrator\Documents\New project\software-prototype\scripts\Run-MvpSample.ps1" -SupplierName "Vendor A" -HardwareSampleId "sample-001" -FirmwareVersion "fw-0.3.1" -TestBatchId "batch-202607" -TestOperator "QA One" -TestLocation "Bench 3" -TestPurpose "supplier_sample" -TestNotes "room light, first run" -UpdateComparison
```

## 自动场景核对

确认报告包含五个场景：readiness_visibility、homecoming_wake、companion_chat、reminder_creation、memory_privacy。任一场景失败时，自动结果为 blocked。

## 人工观察

| 观察项 | 只记录可复现事实 |
| --- | --- |
| 投影可见性与稳定性 | 环境光、闪烁、画面中断、视角变化 |
| 音频输出 | 无声、破音、音画明显不同步 |
| 交互响应 | 输入后是否完成预期形象和语音动作 |
| 连续运行 | 运行时长、重启、卡死、异常温升现象 |
| 断网恢复 | 断网提示、恢复联网后的可用状态 |

发现问题时使用 `-ReviewStatus "needs_review" -ReviewNotes "现象；复现步骤；证据文件名"` 重新生成可追溯报告。没有问题时保持默认 `not_flagged`。

## 状态解释

| sample_run_status | 含义 | 后续动作 |
| --- | --- | --- |
| pass | 自动场景通过且未标记人工异常 | 进入负责人硬件评审，不自动采购 |
| blocked | 自动场景或软件链路失败 | 修复或复测 |
| needs_review | 人工标记问题，或旧报告缺少测试记录 | 查看复核说明和证据后决定复测 |

## 数据安全

报告保存在本机 `runtime-data`。不得在参数、备注、报告或截图中写入 Token、账号密码、Wi-Fi 密码、完整用户对话或其他敏感信息。
````

- [ ] **Step 3: Update README usage and comparison-field documentation**

Replace the current recommended supplier command with:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "C:\Users\Administrator\Documents\New project\software-prototype\scripts\Run-MvpSample.ps1" -SupplierName "Vendor A" -HardwareSampleId "sample-001" -FirmwareVersion "fw-0.3.1" -TestBatchId "batch-202607" -TestOperator "QA One" -TestLocation "Bench 3" -TestPurpose "supplier_sample" -TestNotes "room light, first run" -UpdateComparison
```

Replace the existing sample-run and comparison descriptions with:

```markdown
The sample runner requires supplier, sample, and test-operator identifiers. It writes `hardware_sample` identity separately from `sample_test_record` context, including a timezone-aware test timestamp. Use `-ReviewStatus "needs_review"` together with `-ReviewNotes` when a physical or experience issue needs human review.

The comparison output includes `sample_run_status`, test timestamp/operator/location/purpose/notes, review fields, supplier/sample/firmware fields, pass rate, adapter state, and scenario failures. A passing sample-run status is not a procurement acceptance decision. See `docs/MVP_SAMPLE_ACCEPTANCE.md` before testing supplier hardware.
```

- [ ] **Step 4: Extend the software test plan contract**

Add these bullets under `## MVP Demo Acceptance` in `SOFTWARE_TEST_PLAN.md`:

```markdown
- Formal supplier sample runs require supplier name, hardware sample ID, and test operator before startup.
- Test context must be recorded under `mvp.sample_test_record.v1` with a timezone-aware timestamp; blank optional text is stored as null.
- `review_status=needs_review` requires review notes and must not change automatic `ok`, `evaluation.status`, or process exit-code behavior.
- Comparison output must classify blocked automatic runs as `blocked`, passing legacy reports without test context as `needs_review`, flagged passing runs as `needs_review`, and complete unflagged passing runs as `pass`.
- Sample reports and operator notes must not include credentials, Tokens, Wi-Fi passwords, or complete user conversations.
```

- [ ] **Step 5: Run the documentation contract and full automated verification**

Run:

```powershell
pymanager exec -3.12 -m unittest discover -s software-prototype\backend\tests -p test_*.py
pymanager exec -3.12 -m compileall -q software-prototype\backend
& 'C:\Program Files\Git\cmd\git.exe' diff --check
```

Expected: all tests pass with zero failures; compileall and `git diff --check` exit 0.

- [ ] **Step 6: Run one real script smoke test and inspect artifacts**

Run:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "software-prototype\scripts\Run-MvpSample.ps1" -BaseUrl "http://127.0.0.1:8787" -SupplierName "Vendor A" -HardwareSampleId "sample-001" -FirmwareVersion "fw-0.3.1" -TestBatchId "batch-202607" -TestOperator "QA One" -TestLocation "Bench 3" -TestPurpose "supplier_sample" -TestNotes "implementation smoke test" -ReviewStatus "needs_review" -ReviewNotes "documented smoke review" -UpdateComparison
```

Expected: exit 0 when all five automatic scenarios pass even though review status is `needs_review`.

Inspect the newest artifacts:

```powershell
$report = Get-ChildItem -LiteralPath "software-prototype\runtime-data\mvp-reports" -Filter "*.json" | Sort-Object LastWriteTime | Select-Object -Last 1
$json = Get-Content -Raw -Encoding UTF8 -LiteralPath $report.FullName | ConvertFrom-Json
if ($json.evaluation.status -ne "pass") { throw "automatic evaluation did not pass" }
if ($json.sample_test_record.review_status -ne "needs_review") { throw "review status was not recorded" }
if ([string]::IsNullOrWhiteSpace($json.sample_test_record.tested_at)) { throw "tested_at is missing" }
$csv = Import-Csv -LiteralPath "software-prototype\runtime-data\mvp-report-comparison.csv"
$row = $csv | Where-Object { $_.source_file -eq $report.Name } | Select-Object -Last 1
if ($row.sample_run_status -ne "needs_review") { throw "comparison status was not derived" }
Write-Output "sample_record_smoke=pass"
```

Expected: `sample_record_smoke=pass`.

- [ ] **Step 7: Commit documentation and inspect final repository state**

Commit:

```powershell
& 'C:\Program Files\Git\cmd\git.exe' add software-prototype/docs/MVP_SAMPLE_ACCEPTANCE.md software-prototype/README.md software-prototype/SOFTWARE_TEST_PLAN.md software-prototype/backend/tests/test_start_scripts.py
& 'C:\Program Files\Git\cmd\git.exe' commit -m "docs: add mvp sample acceptance workflow"
& 'C:\Program Files\Git\cmd\git.exe' status --short
& 'C:\Program Files\Git\cmd\git.exe' log --oneline -5
```

Expected: documentation commit succeeds, `git status --short` is empty apart from intentionally retained user changes, and the four task commits appear in the latest log.

## Rollback Boundaries

- Each task has an independent commit and can be reverted without rewriting unrelated history.
- Reverting Task 2 requires also stopping use of the new PowerShell parameters; Task 1 can remain because its JSON fields are additive.
- Reverting Task 3 removes derived CSV fields but does not alter saved source JSON reports.
- Generated `runtime-data` reports are local evidence, not source files; do not delete historical sample evidence without explicit user approval.
