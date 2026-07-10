# Readiness Gate Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a product-grade local readiness gate so missing required tooling or stale services fail clearly instead of silently falling back.

**Architecture:** Create a dedicated PowerShell readiness script that validates Python 3.12, project files, port ownership, backend health, diagnostics schema, and backend version. The existing startup script calls the readiness script before launching smoke tests.

**Tech Stack:** PowerShell, Python 3.12, stdlib HTTP backend, existing `unittest` tests.

## Global Constraints

- Do not silently downgrade when a missing runtime affects product reliability.
- Keep mock providers only as explicit prototype boundaries.
- Prefer official/local Python Manager or workspace Python, and fail with actionable guidance if neither is usable.
- Validate `/diagnostics` before treating a backend as current.

---

### Task 1: Readiness Script Contract

**Files:**
- Create: `software-prototype/scripts/Check-Readiness.ps1`
- Modify: `software-prototype/backend/tests/test_start_scripts.py`

**Interfaces:**
- Produces: `Check-Readiness.ps1` with parameters `-BaseUrl`, `-ExpectedServerVersionPrefix`, `-AllowRunningBackend`.
- Consumes: existing startup script paths and backend `/diagnostics` response.

- [ ] **Step 1: Write the failing test**

Add assertions that the startup script references `Check-Readiness.ps1`, and that the readiness script contains checks for Python 3.12, `/diagnostics`, `diagnostics.v1`, expected server version, and stale service failure copy.

- [ ] **Step 2: Run the focused test to verify it fails**

Run: `pymanager exec -3.12 -m unittest software-prototype.backend.tests.test_start_scripts`

Expected: FAIL because `Check-Readiness.ps1` does not exist or is not referenced.

- [ ] **Step 3: Implement minimal readiness script**

Create `Check-Readiness.ps1` with focused validation helpers and actionable errors.

- [ ] **Step 4: Run the focused test to verify it passes**

Run: `pymanager exec -3.12 -m unittest software-prototype.backend.tests.test_start_scripts`

Expected: PASS.

### Task 2: Startup Integration

**Files:**
- Modify: `software-prototype/scripts/Start-Prototype.ps1`
- Modify: `software-prototype/README.md`
- Modify: `software-prototype/SOFTWARE_TEST_PLAN.md`

**Interfaces:**
- Consumes: `Check-Readiness.ps1`.
- Produces: startup flow that fails early on missing required runtime or stale service.

- [ ] **Step 1: Write the failing test**

Extend `test_start_scripts.py` to assert `Start-Prototype.ps1` calls `Check-Readiness.ps1` before smoke testing.

- [ ] **Step 2: Run the focused test to verify it fails**

Run: `pymanager exec -3.12 -m unittest software-prototype.backend.tests.test_start_scripts`

Expected: FAIL until startup integration is added.

- [ ] **Step 3: Integrate readiness script**

Call `Check-Readiness.ps1` from `Start-Prototype.ps1` before selecting startup flow, then document manual usage.

- [ ] **Step 4: Verify**

Run:

```powershell
pymanager exec -3.12 -m compileall -q software-prototype\backend
pymanager exec -3.12 -m unittest discover -s software-prototype\backend\tests -p test_*.py
powershell.exe -NoProfile -ExecutionPolicy Bypass -File software-prototype\scripts\Check-Readiness.ps1
powershell.exe -NoProfile -ExecutionPolicy Bypass -File software-prototype\scripts\Start-Prototype.ps1
```

Expected: all commands exit 0.
