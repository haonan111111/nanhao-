# Mock Device Runner Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a dependency-free mock hardware runner that polls pending device commands, simulates execution, reports device events, and acknowledges completed commands.

**Architecture:** Add a focused Python module under `backend/tools/` with a small transport interface, command execution mapping, and a one-shot runner function. Add a CLI wrapper so the same logic can be used in tests and manual local validation.

**Tech Stack:** Python 3.12 standard library only, existing `unittest` suite, existing HTTP API endpoints.

## Global Constraints

- Do not add third-party dependencies.
- Keep this as a one-shot runner; do not create a background daemon.
- Simulate execution only; do not call real hardware APIs.
- Acknowledge commands only after simulated execution succeeds.

---

### Task 1: Mock Runner Core

**Files:**
- Create: `software-prototype/backend/tools/mock_device_runner.py`
- Create: `software-prototype/backend/tests/test_mock_device_runner.py`

**Interfaces:**
- Consumes: `GET /device/commands/pending`, `POST /device/events`, `POST /device/commands/ack`
- Produces: `run_once(client, device_id="prototype-device", limit=20) -> dict`

- [ ] **Step 1: Write failing unit tests** covering command execution, event posting, ack posting, and failed command non-ack.
- [ ] **Step 2: Run tests and verify failure** with `python -m unittest software-prototype.backend.tests.test_mock_device_runner`.
- [ ] **Step 3: Implement minimal runner** with a fake-client-friendly transport interface.
- [ ] **Step 4: Run unit tests and verify pass**.

### Task 2: CLI And Docs

**Files:**
- Modify: `software-prototype/backend/tools/mock_device_runner.py`
- Modify: `software-prototype/README.md`
- Modify: `software-prototype/docs/API_PROTOCOL.md`
- Modify: `software-prototype/SOFTWARE_TEST_PLAN.md`

**Interfaces:**
- Consumes: `--base-url`, `--device-id`, `--limit`
- Produces: command-line one-shot runner output JSON

- [ ] **Step 1: Add CLI test or smoke verification command**.
- [ ] **Step 2: Implement `main()` using `urllib.request` standard library client**.
- [ ] **Step 3: Document usage** with exact command.
- [ ] **Step 4: Run compile, unittest, and HTTP smoke verification**.

## Self-Review

- Spec coverage: covers one-shot polling, simulated execution, event reporting, and ack.
- Placeholder scan: no TBD/TODO placeholders.
- Type consistency: `run_once` and HTTP endpoint names are consistent across tasks.
