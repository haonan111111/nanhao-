# Provider Readiness Gate Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Expose and enforce AI provider readiness so real providers cannot silently fall back to mock behavior or be claimed as ready without required configuration.

**Architecture:** Add a small provider status module that inspects environment configuration without exposing secrets. The backend exposes `GET /providers/status`, diagnostics and policy reference that status, docs describe the no-silent-fallback rule, and tests lock the behavior.

**Tech Stack:** Python 3.12 stdlib HTTP server, existing provider abstractions, vanilla frontend, PowerShell startup scripts, `unittest`.

## Global Constraints

- Mock providers are allowed only when clearly disclosed.
- Real provider selection with missing required configuration must report `not_ready`.
- Unknown provider selection must report `unsupported`.
- Secrets must never be returned from status, diagnostics, policy, or logs.
- Do not silently downgrade real provider failures into product-success mock replies.

---

### Task 1: Provider Status API

**Files:**
- Create: `software-prototype/backend/services/provider_status.py`
- Modify: `software-prototype/backend/server.py`
- Test: `software-prototype/backend/tests/test_api_provider_status.py`

**Interfaces:**
- Produces: `build_provider_status(env: Mapping[str, str] | None = None) -> dict[str, object]`
- Produces: `GET /providers/status`

- [ ] **Step 1: Write failing API tests**
- [ ] **Step 2: Verify the tests fail because `/providers/status` is missing**
- [ ] **Step 3: Implement provider status module and route**
- [ ] **Step 4: Verify focused tests pass**

### Task 2: Integrate Policy, Diagnostics, Frontend, And Docs

**Files:**
- Modify: `software-prototype/backend/server.py`
- Modify: `software-prototype/app.js`
- Modify: `software-prototype/index.html`
- Modify: `software-prototype/docs/API_PROTOCOL.md`
- Modify: `software-prototype/README.md`
- Modify: `software-prototype/SOFTWARE_TEST_PLAN.md`
- Test: `software-prototype/backend/tests/test_frontend_provider_status.py`

**Interfaces:**
- Consumes: `GET /providers/status`
- Produces: frontend diagnostics/safety visibility for provider readiness

- [ ] **Step 1: Write failing frontend/static tests**
- [ ] **Step 2: Add frontend status rendering and docs**
- [ ] **Step 3: Run all tests and startup smoke**
- [ ] **Step 4: Commit changes**
