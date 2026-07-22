/**
 * Stage 6 (sellable) UX-control pure-function tests.
 *
 * Run with:  node frontend/tests/ux-controls.test.mjs
 *
 * Zero third-party deps (node:test + node:assert). No DOM / jsdom -- only the
 * pure logic exported by the frontend modules:
 *   - consent.checkGate            (first-run gate predicate)
 *   - disclosure mappings          (honest disclosure; mock never "已连接")
 *   - data-controls export filename + DELETE_SCOPES
 *   - local-state offline boundary (summary+full history cleared, ledger kept)
 */

import { test } from "node:test";
import assert from "node:assert/strict";

import consentMod from "../consent.js";
import disclosureMod from "../disclosure.js";
import localStateMod from "../local-state.js";
import dataControlsMod from "../data-controls.js";
import cryptoMod from "../crypto.js";

// `local-state.js` (LocalStateStore) references `FrontendCrypto` as a *global*
// for its AES-GCM-256 at-rest encryption. Under Node, crypto.js only attaches
// `module.exports` (not a global), so the LocalStateStore tests fail with
// `ReferenceError: FrontendCrypto is not defined`. Inject the global here
// (test-scaffold wiring only -- no product source is touched). This mirrors the
// successful crypto.test.mjs path (which imports crypto.js) for the missing
// global object.
globalThis.FrontendCrypto = cryptoMod;

const { checkGate, ConsentController } = consentMod;
const DisclosureHelper = disclosureMod;
const { LocalStateStore, createMemoryStorage } = localStateMod;
const { exportFileName, formatExportTimestamp, DELETE_SCOPES } = dataControlsMod;

// --------------------------------------------------------------------------- //
// T1 / consent gate (checkGate)
// --------------------------------------------------------------------------- //

test("checkGate: false when no policy_agreement scope", () => {
  const summary = { policy_version: "1.0.0", scopes: {} };
  assert.equal(checkGate(summary, "1.0.0"), false);
});

test("checkGate: true when active and policy version matches", () => {
  const summary = {
    policy_version: "1.0.0",
    scopes: { policy_agreement: { active: true, policy_version: "1.0.0" } },
  };
  assert.equal(checkGate(summary, "1.0.0"), true);
});

test("checkGate: false when version mismatch (forces re-consent)", () => {
  const summary = {
    policy_version: "1.0.0",
    scopes: { policy_agreement: { active: true, policy_version: "1.0.0" } },
  };
  // Current policy bumped to 2.0.0 -> old consent no longer satisfies the gate.
  assert.equal(checkGate(summary, "2.0.0"), false);
});

test("checkGate: false when not active", () => {
  const summary = {
    policy_version: "1.0.0",
    scopes: { policy_agreement: { active: false, policy_version: "1.0.0" } },
  };
  assert.equal(checkGate(summary, "1.0.0"), false);
});

test("checkGate: false on null/empty input (honest fail-closed)", () => {
  assert.equal(checkGate(null, "1.0.0"), false);
  assert.equal(checkGate({}, "1.0.0"), false);
});

// --------------------------------------------------------------------------- //
// T5 / honest disclosure (DisclosureHelper) -- single render outlet
// --------------------------------------------------------------------------- //

test("renderDeviceDisclosure: mock adapter shows 模拟运行器, never 已连接真实设备", () => {
  const out = DisclosureHelper.renderDeviceDisclosure({
    adapter: { selected: "mock", status: "ready", is_mock: true, transport: "mock" },
  });
  assert.match(out, /模拟运行器（无真实硬件）/);
  assert.doesNotMatch(out, /已连接真实设备/);
  assert.doesNotMatch(out, /已连接设备/);
});

test("renderDeviceDisclosure: real not-ready adapter shows honest missing-config note", () => {
  const out = DisclosureHelper.renderDeviceDisclosure({
    adapter: {
      selected: "http",
      status: "not_ready",
      is_mock: false,
      transport: "wifi",
      missing_config: ["AI_COMPANION_DEVICE_HTTP_BASE_URL"],
    },
  });
  assert.match(out, /未伪装成功/);
  assert.doesNotMatch(out, /已连接真实设备/);
});

test("renderProviderDisclosure: not_ready provider discloses missing config, never 冒充", () => {
  const out = DisclosureHelper.renderProviderDisclosure({
    can_claim_real_ai: false,
    mock_disclosure_required: true,
    providers: {
      llm: { selected: "doubao", status: "not_ready", is_mock: false, can_claim_real_ai: false, missing_config: ["X"] },
      asr: { selected: "mock", status: "ready", is_mock: true, can_claim_real_ai: false, missing_config: [] },
      tts: { selected: "mock", status: "ready", is_mock: true, can_claim_real_ai: false, missing_config: [] },
    },
  });
  assert.match(out, /缺少配置/);
  assert.match(out, /未伪装成功/);
});

test("DisclosureHelper: real-ready only claims real AI when can_claim_real_ai", () => {
  const mockOut = DisclosureHelper.renderProviderDisclosure({
    can_claim_real_ai: false,
    mock_disclosure_required: true,
    providers: { llm: { status: "ready", is_mock: true }, asr: { status: "ready", is_mock: true }, tts: { status: "ready", is_mock: true } },
  });
  assert.doesNotMatch(mockOut, /已接入真实 AI/);

  const realOut = DisclosureHelper.renderProviderDisclosure({
    can_claim_real_ai: true,
    mock_disclosure_required: false,
    providers: { llm: { status: "ready", is_mock: false, can_claim_real_ai: true }, asr: { status: "ready", is_mock: false, can_claim_real_ai: true }, tts: { status: "ready", is_mock: false, can_claim_real_ai: true } },
  });
  assert.match(realOut, /已接入真实 AI/);
});

test("providerKind maps to the four honest vocabularies", () => {
  assert.equal(DisclosureHelper.providerKind({ status: "not_ready" }), "not_ready");
  assert.equal(DisclosureHelper.providerKind({ status: "ready", is_mock: true }), "mock");
  assert.equal(DisclosureHelper.providerKind({ status: "ready", is_mock: false, can_claim_real_ai: false }), "limited");
  assert.equal(DisclosureHelper.providerKind({ status: "ready", is_mock: false, can_claim_real_ai: true }), "real-ready");
});

// --------------------------------------------------------------------------- //
// T4 / export filename + delete scope (decision #1 / #2)
// --------------------------------------------------------------------------- //

test("exportFileName: fixed prefix + YYYYMMDDTHHMMSSZ.json", () => {
  assert.equal(exportFileName("20260721T120000Z"), "companion-data-export-20260721T120000Z.json");
  const generated = exportFileName();
  assert.match(generated, /^companion-data-export-\d{8}T\d{6}Z\.json$/);
});

test("formatExportTimestamp: UTC YYYYMMDDTHHMMSSZ", () => {
  const ts = formatExportTimestamp(new Date(Date.UTC(2026, 6, 21, 12, 0, 0)));
  assert.equal(ts, "20260721T120000Z");
});

test("DELETE_SCOPES: conversation memory only (decision #1)", () => {
  assert.equal(DELETE_SCOPES.summary, true);
  assert.equal(DELETE_SCOPES.fullHistory, true);
  assert.equal(DELETE_SCOPES.devicePairing, false);
  assert.equal(DELETE_SCOPES.consentLedger, false);
});

// --------------------------------------------------------------------------- //
// T7 / LocalStateStore offline boundary (decision #8 / shared knowledge #2)
// --------------------------------------------------------------------------- //

function freshStore() {
  // Inject an isolated in-memory storage so tests never touch localStorage.
  return new LocalStateStore({ storage: createMemoryStorage() });
}

test("LocalStateStore: get/set round-trips mirrored fields", async () => {
  const store = freshStore();
  // local-state.js encrypts at rest with AES-GCM-256 (Web Crypto), so every
  // read/write method is async and must be awaited (returns a Promise).
  await store.set("nickname", "小伙伴");
  await store.set("summaryMemory", ["a", "b"]);
  assert.equal(await store.get("nickname"), "小伙伴");
  assert.deepEqual(await store.get("summaryMemory"), ["a", "b"]);
});

test("LocalStateStore.clearAll: clears summary+full history, keeps consents + deviceTrust", async () => {
  const store = freshStore();
  await store.set("summaryMemory", ["s1", "s2"]);
  await store.set("fullHistory", [{ user: "u", ai: "a" }]);
  await store.set("consents", { policy_version: "1.0.0", scopes: { policy_agreement: { active: true } } });
  await store.set("deviceTrust", { paired_devices: [{ device_id: "prototype-device" }] });

  await store.clearAll();

  assert.deepEqual(await store.get("summaryMemory"), []);
  assert.deepEqual(await store.get("fullHistory"), []);
  // Append-only ledger + pairing records are preserved across clearAll().
  assert.deepEqual(await store.get("consents"), { policy_version: "1.0.0", scopes: { policy_agreement: { active: true } } });
  assert.deepEqual(await store.get("deviceTrust"), { paired_devices: [{ device_id: "prototype-device" }] });
});

test("LocalStateStore.exportAll: isomorphic to memory.export.v1", async () => {
  const store = freshStore();
  await store.set("summaryMemory", ["hello"]);
  await store.set("fullHistory", [{ user: "hi", ai: "yo" }]);
  const out = await store.exportAll();
  assert.equal(out.schema_version, "memory.export.v1");
  assert.equal(out.anonymized, false);
  assert.deepEqual(out.summaryMemory, ["hello"]);
  assert.deepEqual(out.fullHistory, [{ user: "hi", ai: "yo" }]);
});

test("ConsentController is constructible (browser path not exercised here)", () => {
  const c = new ConsentController();
  assert.ok(c);
  assert.equal(typeof c.grant, "function");
  assert.equal(typeof c.withdrawFullHistory, "function");
});
