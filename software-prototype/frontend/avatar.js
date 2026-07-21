/**
 * AvatarStateMachine -- the web avatar state machine for the Stage 5 avatar
 * content pipeline (sellable product).
 *
 * Single source of truth = the backend ``avatar`` block (terminal states
 * speaking / waking / homecoming). The machine ONLY renders states from the
 * shared 9-state vocabulary (services.avatar_state.AVATAR_STATES) and never
 * invents its own names. Intermediate states (listening / thinking) are derived
 * on the request lifecycle; errors (error / blocked) are mapped honestly from
 * Stage 4 error codes and NEVER fall back to a local mock reply.
 *
 * Pure logic (mapErrorToAvatarState / captionForState / state transitions) is
 * testable under Node with no DOM: `require("./avatar.js")` exposes the API.
 */
(function (global) {
  "use strict";

  // The 9-state vocabulary, identical to backend services.avatar_state.AVATAR_STATES.
  var AVATAR_STATES = [
    "idle",
    "listening",
    "thinking",
    "speaking",
    "waking",
    "homecoming",
    "sleeping",
    "error",
    "blocked",
  ];

  // Neutral, non-technical captions keyed by error name (mirror of backend
  // services.avatar_state._AVATAR_ERROR_CAPTIONS). Technical detail lives only
  // in /diagnostics.
  var AVATAR_ERROR_CAPTIONS = {
    provider_not_ready: "服务降级：AI 暂不可用，请稍后",
    circuit_open: "服务降级：AI 暂不可用，请稍后",
    provider_request_failed: "服务降级：AI 暂不可用，请稍后",
    rate_limited: "请求太频繁，请稍后再试",
    budget_exceeded: "额度已用尽，请稍后再试",
    content_safety_violation: "这条内容我需要先确认一下边界",
    clinical_boundary_violation: "这个话题我需要先停一下",
    age_consent_required: "这个模式需要先完成成年同意",
  };

  // Captions per visual state (used by the main avatar area).
  var AVATAR_STATE_CAPTIONS = {
    idle: "待机中：角色在舱内保持轻微呼吸动画",
    listening: "正在听：我在认真听你说",
    thinking: "思考中：我在理解你的意思",
    speaking: "正在说话",
    waking: "唤醒中：角色正在醒来",
    homecoming: "你回来啦：角色正在挥手迎接你",
    sleeping: "已休眠：保留低功耗待机",
    error: "服务降级：AI 暂不可用，请稍后",
    blocked: "这条内容我需要先确认一下边界",
  };

  // Errors that map to the ``blocked`` (boundary intercept) visual. Reuses the
  // Stage 4 error-code semantics exactly -- no new codes.
  var BLOCKED_ERRORS = {
    content_safety_violation: true,
    clinical_boundary_violation: true,
    age_consent_required: true,
  };

  function isAvatarState(value) {
    return AVATAR_STATES.indexOf(value) !== -1;
  }

  // Pure: map a Stage 4 error name to an honest avatar state + neutral caption.
  function mapErrorToAvatarState(error, kind) {
    var state = BLOCKED_ERRORS[error] ? "blocked" : "error";
    var reason =
      error && AVATAR_ERROR_CAPTIONS[error]
        ? AVATAR_ERROR_CAPTIONS[error]
        : "服务暂时不可用，请稍后再试";
    return { state: state, reason: reason };
  }

  // Pure: caption text for a visual state (error/blocked use the reason hint).
  function captionForState(state, reason) {
    if ((state === "error" || state === "blocked") && reason) {
      return reason;
    }
    return AVATAR_STATE_CAPTIONS[state] || "未知状态";
  }

  /**
   * AvatarStateMachine
   *
   * @param {Object} options
   *   - avatarEl: HTMLElement for the #avatar container (browser only)
   *   - captionEl: HTMLElement for the #caption text (browser only)
   *   - idleMs / sleepMs: thresholds (synced from /diagnostics, never hardcoded)
   *   - headless: true to skip all DOM writes (for Node unit tests)
   */
  function AvatarStateMachine(options) {
    options = options || {};
    this.avatarEl = options.avatarEl || null;
    this.captionEl = options.captionEl || null;
    this.idleMs = typeof options.idleMs === "number" && options.idleMs > 0 ? options.idleMs : 60000;
    this.sleepMs = typeof options.sleepMs === "number" && options.sleepMs > this.idleMs ? options.sleepMs : 300000;
    this.headless = !!options.headless;
    this.current = { state: "idle", emotion: "friendly", action: "idle_talk", reason: null };
    this.lastServerBlock = null;
    // Captured render output for headless assertions.
    this.renderState = null;
  }

  // Consume the authoritative backend avatar block (terminal state).
  AvatarStateMachine.prototype.applyServerAvatar = function (block) {
    if (!block || typeof block !== "object") {
      return;
    }
    var state = isAvatarState(block.state) ? block.state : "speaking";
    this.current = {
      state: state,
      emotion: block.emotion || "friendly",
      action: block.action || "idle_talk",
      reason: block.reason || null,
    };
    this.lastServerBlock = this.current;
    this.render();
  };

  // Derived (frontend-only) intermediate state: ASR listening in progress.
  AvatarStateMachine.prototype.beginListening = function () {
    this.current = assign({}, this.current, { state: "listening", reason: null });
    this.render();
  };

  // Derived (frontend-only) intermediate state: LLM thinking in progress.
  AvatarStateMachine.prototype.beginThinking = function () {
    this.current = assign({}, this.current, { state: "thinking", reason: null });
    this.render();
  };

  // Honest error/blocked mapping. NEVER calls a local mock reply.
  AvatarStateMachine.prototype.applyError = function (error, kind, message) {
    var mapped = mapErrorToAvatarState(error, kind);
    this.current = {
      state: mapped.state,
      emotion: this.current.emotion || "friendly",
      action: this.current.action || "idle_talk",
      reason: mapped.reason,
    };
    this.render();
  };

  // Backend unreachable (no HTTP response at all) -> honest offline visual.
  AvatarStateMachine.prototype.toOffline = function () {
    this.current = {
      state: "error",
      emotion: this.current.emotion || "friendly",
      action: this.current.action || "idle_talk",
      reason: "后端未连接，无法获取 AI 服务状态",
    };
    this.render();
  };

  AvatarStateMachine.prototype.toIdle = function () {
    this.current = assign({}, this.current, { state: "idle", reason: null });
    this.render();
  };

  AvatarStateMachine.prototype.toSleep = function () {
    this.current = assign({}, this.current, { state: "sleeping", reason: null });
    this.render();
  };

  // Sync idle/sleep thresholds from /diagnostics (never hardcoded).
  AvatarStateMachine.prototype.setThresholds = function (idleMs, sleepMs) {
    if (typeof idleMs === "number" && idleMs > 0) {
      this.idleMs = idleMs;
    }
    if (typeof sleepMs === "number" && sleepMs > this.idleMs) {
      this.sleepMs = sleepMs;
    }
  };

  AvatarStateMachine.prototype.render = function () {
    var className = "avatar " + this.current.state;
    var caption = captionForState(this.current.state, this.current.reason);
    if (this.headless || !this.avatarEl) {
      this.renderState = {
        className: className,
        caption: caption,
        state: this.current.state,
        emotion: this.current.emotion,
        reason: this.current.reason,
      };
      return;
    }
    this.avatarEl.className = className;
    if (this.current.emotion) {
      this.avatarEl.setAttribute("data-emotion", this.current.emotion);
    } else {
      this.avatarEl.removeAttribute("data-emotion");
    }
    if (this.captionEl) {
      this.captionEl.textContent = caption;
    }
  };

  function assign(target) {
    for (var i = 1; i < arguments.length; i++) {
      var src = arguments[i];
      if (!src) continue;
      for (var key in src) {
        if (Object.prototype.hasOwnProperty.call(src, key)) {
          target[key] = src[key];
        }
      }
    }
    return target;
  }

  var api = {
    AVATAR_STATES: AVATAR_STATES,
    AVATAR_ERROR_CAPTIONS: AVATAR_ERROR_CAPTIONS,
    AVATAR_STATE_CAPTIONS: AVATAR_STATE_CAPTIONS,
    isAvatarState: isAvatarState,
    mapErrorToAvatarState: mapErrorToAvatarState,
    captionForState: captionForState,
    AvatarStateMachine: AvatarStateMachine,
  };

  if (typeof module !== "undefined" && module.exports) {
    // Node (unit tests): expose the pure API.
    module.exports = api;
  } else {
    // Browser: hang on window for app.js. mapErrorToAvatarState is also exposed
    // directly for convenience.
    global.AvatarStateMachine = AvatarStateMachine;
    global.AvatarVocab = api;
    global.mapErrorToAvatarState = mapErrorToAvatarState;
  }
})(typeof window !== "undefined" ? window : globalThis);
