/**
 * Node pure-function tests for the Stage 5 avatar state machine (sellable).
 *
 * Run with:  node frontend/test_avatar.js
 *
 * No DOM, no third-party deps. Exercises the same API that the browser loads
 * (`require("./avatar.js")`). Asserts:
 *  - mapErrorToAvatarState maps Stage 4 error codes to error/blocked + caption;
 *  - captionForState returns the reason for error/blocked, else the state caption;
 *  - AvatarStateMachine transitions (applyServerAvatar / beginListening /
 *    beginThinking / applyError / toOffline / toIdle / toSleep / setThresholds);
 *  - the machine NEVER fabricates a local mock reply (no `mockAiReply` style
 *    API is exposed, and applyError never lands on speaking).
 */

"use strict";

const assert = require("node:assert/strict");
const path = require("node:path");

const avatar = require(path.join(__dirname, "avatar.js"));

let passed = 0;
function test(name, fn) {
  fn();
  passed += 1;
  console.log("ok - " + name);
}

// --------------------------------------------------------------------------- //
// mapErrorToAvatarState
// --------------------------------------------------------------------------- //

test("mapErrorToAvatarState: 503 provider errors -> error", function () {
  for (const err of ["provider_not_ready", "circuit_open", "provider_request_failed"]) {
    const out = avatar.mapErrorToAvatarState(err, "llm");
    assert.equal(out.state, "error");
    assert.match(out.reason, /AI 暂不可用/);
  }
});

test("mapErrorToAvatarState: 429 rate/budget -> error", function () {
  assert.equal(avatar.mapErrorToAvatarState("rate_limited").state, "error");
  assert.equal(avatar.mapErrorToAvatarState("budget_exceeded").state, "error");
  assert.equal(avatar.mapErrorToAvatarState("rate_limited").reason, "请求太频繁，请稍后再试");
  assert.equal(avatar.mapErrorToAvatarState("budget_exceeded").reason, "额度已用尽，请稍后再试");
});

test("mapErrorToAvatarState: boundary errors -> blocked", function () {
  for (const err of ["content_safety_violation", "clinical_boundary_violation", "age_consent_required"]) {
    const out = avatar.mapErrorToAvatarState(err);
    assert.equal(out.state, "blocked");
  }
  assert.equal(
    avatar.mapErrorToAvatarState("clinical_boundary_violation").reason,
    "这个话题我需要先停一下",
  );
  assert.equal(
    avatar.mapErrorToAvatarState("age_consent_required").reason,
    "这个模式需要先完成成年同意",
  );
});

test("mapErrorToAvatarState: unknown error -> error + neutral default", function () {
  const out = avatar.mapErrorToAvatarState("something_unknown");
  assert.equal(out.state, "error");
  assert.equal(out.reason, "服务暂时不可用，请稍后再试");
});

// --------------------------------------------------------------------------- //
// captionForState
// --------------------------------------------------------------------------- //

test("captionForState: error/blocked surface the reason", function () {
  assert.equal(
    avatar.captionForState("blocked", "这个话题我需要先停一下"),
    "这个话题我需要先停一下",
  );
  assert.equal(
    avatar.captionForState("error", "服务降级：AI 暂不可用，请稍后"),
    "服务降级：AI 暂不可用，请稍后",
  );
});

test("captionForState: normal states return their caption", function () {
  assert.equal(avatar.captionForState("idle"), "待机中：角色在舱内保持轻微呼吸动画");
  assert.equal(avatar.captionForState("homecoming"), "你回来啦：角色正在挥手迎接你");
  assert.equal(avatar.captionForState("bogus"), "未知状态");
});

// --------------------------------------------------------------------------- //
// AvatarStateMachine (headless)
// --------------------------------------------------------------------------- //

function machine() {
  return new avatar.AvatarStateMachine({ headless: true });
}

test("applyServerAvatar: uses authoritative terminal state", function () {
  const m = machine();
  m.applyServerAvatar({ state: "homecoming", emotion: "surprised", action: "wake_and_wave", reason: null });
  assert.equal(m.current.state, "homecoming");
  assert.equal(m.current.emotion, "surprised");
  assert.equal(m.current.action, "wake_and_wave");
  assert.equal(m.renderState.state, "homecoming");

  // Invalid state falls back to a valid terminal state (never invents one).
  m.applyServerAvatar({ state: "bogus", emotion: "friendly", action: "idle_talk" });
  assert.equal(m.current.state, "speaking");
});

test("beginListening / beginThinking derive intermediate states", function () {
  const m = machine();
  m.beginListening();
  assert.equal(m.current.state, "listening");
  m.beginThinking();
  assert.equal(m.current.state, "thinking");
});

test("applyError: maps blocked and never lands on speaking", function () {
  const m = machine();
  m.applyError("content_safety_violation", "clinical_overreach");
  assert.equal(m.current.state, "blocked");
  assert.equal(m.renderState.state, "blocked");

  const m2 = machine();
  m2.applyError("circuit_open", "llm");
  assert.equal(m2.current.state, "error");
  assert.notEqual(m2.current.state, "speaking");
});

test("toOffline: backend unreachable -> honest error, no mock reply", function () {
  const m = machine();
  m.beginThinking();
  m.toOffline();
  assert.equal(m.current.state, "error");
  assert.equal(m.current.reason, "后端未连接，无法获取 AI 服务状态");
});

test("toIdle / toSleep transitions", function () {
  const m = machine();
  m.applyServerAvatar({ state: "speaking", emotion: "friendly", action: "idle_talk" });
  m.toIdle();
  assert.equal(m.current.state, "idle");
  m.toSleep();
  assert.equal(m.current.state, "sleeping");
});

test("setThresholds: never hardcodes idle/sleep; clamps correctly", function () {
  const m = machine();
  // sleep must be strictly greater than idle.
  m.setThresholds(60000, 300000);
  assert.equal(m.idleMs, 60000);
  assert.equal(m.sleepMs, 300000);
  // An invalid (non-increasing) sleep threshold is ignored.
  m.setThresholds(60000, 1000);
  assert.equal(m.sleepMs, 300000);
});

// --------------------------------------------------------------------------- //
// No-silent-mock invariant
// --------------------------------------------------------------------------- //

test("no local mock reply is exposed by the avatar module", function () {
  // The avatar module must not expose any fabricated AI reply API.
  assert.equal(typeof avatar.localMockReply, "undefined");
  assert.equal(typeof avatar.mockAiReply, "undefined");
  // The pure map function returns only {state, reason}.
  const out = avatar.mapErrorToAvatarState("provider_not_ready");
  assert.deepEqual(Object.keys(out).sort(), ["reason", "state"]);
});

console.log("\nAll avatar frontend tests passed: " + passed);
