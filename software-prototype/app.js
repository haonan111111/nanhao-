const API_BASE = window.location.protocol === "file:" ? "http://127.0.0.1:8787" : "";

const state = {
  connected: false,
  backendOnline: false,
  localDemoMode: false,
  inputMode: "text", // "text" | "voice"
  mode: "offline",
  battery: 86,
  temperature: 36,
  fullMemory: false,
  summaryMemory: [
    "用户偏好：喜欢强视觉第一眼和桌面陪伴存在感。",
    "产品方向：独立 Wi-Fi 桌面 AI 陪伴舱。",
  ],
  fullHistory: [],
  reminders: [],
  diagnostics: null,
  policy: null,
  providerStatus: null,
  consents: null, // Stage 6 (T1): GET /consents summary
  deviceTrust: null, // Stage 6 (T6): GET /device/trust summary
  logs: [],
};

const els = {
  avatar: document.querySelector("#avatar"),
  avatarPlaceholderBadge: document.querySelector("#avatarPlaceholderBadge"),
  bootBtn: document.querySelector("#bootBtn"),
  wakeBtn: document.querySelector("#wakeBtn"),
  sleepBtn: document.querySelector("#sleepBtn"),
  errorBtn: document.querySelector("#errorBtn"),
  voiceBtn: document.querySelector("#voiceBtn"),
  localDemoToggle: document.querySelector("#localDemoToggle"),
  modeBadge: document.querySelector("#modeBadge"),
  caption: document.querySelector("#caption"),
  connectionDot: document.querySelector("#connectionDot"),
  connectionLabel: document.querySelector("#connectionLabel"),
  latencyBadge: document.querySelector("#latencyBadge"),
  chatLog: document.querySelector("#chatLog"),
  chatForm: document.querySelector("#chatForm"),
  messageInput: document.querySelector("#messageInput"),
  fullMemoryToggle: document.querySelector("#fullMemoryToggle"),
  fullMemoryStatus: document.querySelector("#fullMemoryStatus"),
  summaryMemory: document.querySelector("#summaryMemory"),
  nicknameInput: document.querySelector("#nicknameInput"),
  personaSelect: document.querySelector("#personaSelect"),
  reminderForm: document.querySelector("#reminderForm"),
  reminderText: document.querySelector("#reminderText"),
  reminderTime: document.querySelector("#reminderTime"),
  reminderList: document.querySelector("#reminderList"),
  toolBadge: document.querySelector("#toolBadge"),
  diagnosticsBadge: document.querySelector("#diagnosticsBadge"),
  diagnosticsList: document.querySelector("#diagnosticsList"),
  policyBadge: document.querySelector("#policyBadge"),
  policyList: document.querySelector("#policyList"),
  providerStatusBadge: document.querySelector("#providerStatusBadge"),
  providerStatusList: document.querySelector("#providerStatusList"),
  eventLog: document.querySelector("#eventLog"),
  clearLogBtn: document.querySelector("#clearLogBtn"),
};

// The avatar state machine is the single source of truth for the visual state.
// It only renders the shared 9-state vocabulary and never invents its own.
const avatar = new AvatarStateMachine({
  avatarEl: els.avatar,
  captionEl: els.caption,
  idleMs: 60000,
  sleepMs: 300000,
});

class MockDeviceAdapter {
  async connect() {
    await wait(250);
    state.connected = true;
    // Resolves backend reachability + syncs diagnostics (which feeds the
    // avatar idle/sleep thresholds). The avatar state is driven by the server.
    await checkBackend();
    avatar.toIdle();
    await postDeviceEvent("device.connected", "设备已连接，进入待机状态");
    logEvent("device.connected", "设备已连接，进入待机状态");
    render();
  }

  async wake(reason = "manual") {
    if (!state.connected) {
      await this.connect();
    }
    avatar.toIdle();
    postDeviceEvent("device.wake", `设备唤醒：${reason}`);
    logEvent("device.wake", `设备唤醒：${reason}`);
    render();
  }

  sleep() {
    avatar.toSleep();
    postDeviceEvent("device.sleep", "设备进入休眠");
    logEvent("device.sleep", "设备进入休眠");
    render();
  }

  // Kept for backward-compatible call sites. The speaking visual is otherwise
  // driven by the server ``avatar`` block via applyServerAvatar.
  showSpeaking(text) {
    avatar.applyServerAvatar({ state: "speaking", emotion: "friendly", action: "idle_talk", reason: null });
    render();
  }

  // A user-initiated demonstration of the error visual (honestly labelled).
  showError(message) {
    avatar.applyError("provider_not_ready", "demo");
    logEvent("device.error", message);
    render();
  }
}

const device = new MockDeviceAdapter();

function wait(ms) {
  return new Promise((resolve) => window.setTimeout(resolve, ms));
}

function nowTime() {
  return new Date().toLocaleTimeString("zh-CN", { hour12: false });
}

function logEvent(type, detail) {
  state.logs.unshift({ type, detail, time: nowTime() });
  state.logs = state.logs.slice(0, 40);
}

function avatarStateLabel(stateName) {
  const labels = {
    idle: "idle 待机",
    sleeping: "sleeping 休眠",
    speaking: "speaking 说话",
    listening: "listening 听写",
    thinking: "thinking 思考",
    waking: "waking 唤醒",
    homecoming: "homecoming 回家",
    error: "error 降级",
    blocked: "blocked 拦截",
  };
  return labels[stateName] || stateName;
}

function connectionLabel() {
  // Honest connection badge: it always reflects Local/offline. A reachable
  // backend shows "Local · API"; an unreachable one shows "Local only" /
  // "Local 演示". It never claims a real/cloud service connection.
  if (!state.connected) {
    if (state.backendOnline) return "Local · API ready";
    return state.localDemoMode ? "Local 演示" : "Local only";
  }
  if (state.backendOnline) return `Local · 已连接 ${state.battery}% · API`;
  return state.localDemoMode ? `Local · ${state.battery}% · 演示` : `Local · ${state.battery}% · only`;
}

// Render the surrounding panels. The avatar element's class + caption are
// owned by the AvatarStateMachine (avatar.render()), so we just trigger it.
function render() {
  els.connectionDot.classList.toggle("connected", state.connected);
  els.connectionLabel.textContent = connectionLabel();
  els.modeBadge.textContent = avatarStateLabel(avatar.current.state);
  if (typeof avatar !== "undefined") {
    avatar.render();
  }

  els.fullMemoryStatus.textContent = state.fullMemory
    ? `已开启。完整历史由后端或本地状态保存，用户可随时关闭。`
    : "未开启。只保留摘要和用户确认保存的信息。";

  els.summaryMemory.innerHTML = state.summaryMemory.map((item) => `<li>${escapeHtml(item)}</li>`).join("");
  els.reminderList.innerHTML = state.reminders
    .map((item) => `<li><strong>${escapeHtml(item.time)}</strong>：${escapeHtml(item.text)}</li>`)
    .join("");
  els.toolBadge.textContent = `${state.reminders.length} items`;
  els.eventLog.innerHTML = state.logs
    .map((item) => `<li><strong>${escapeHtml(item.time)} ${escapeHtml(item.type)}</strong><br>${escapeHtml(item.detail)}</li>`)
    .join("");
  renderDiagnostics();
  renderPolicy();
  renderProviderStatus();
}

function renderDiagnostics() {
  if (!els.diagnosticsBadge || !els.diagnosticsList) return;
  const diagnostics = state.diagnostics;
  if (!diagnostics) {
    els.diagnosticsBadge.textContent = state.backendOnline ? "loading" : "offline";
    els.diagnosticsList.innerHTML = `
      <div>
        <dt>Backend</dt>
        <dd>${state.backendOnline ? "Loading diagnostics" : "Offline"}</dd>
      </div>
    `;
    return;
  }

  const providers = diagnostics.providers || {};
  const deviceAdapter = diagnostics.device_adapter_readiness || {};
  const counts = diagnostics.counts || {};
  const session = diagnostics.session || {};
  const avatarBlock = diagnostics.avatar || {};
  const adapterMissing = deviceAdapter.missing_config?.length
    ? ` missing_config=${deviceAdapter.missing_config.join(", ")}`
    : "";
  els.diagnosticsBadge.textContent = diagnostics.service || "ready";
  els.diagnosticsList.innerHTML = [
    ["Server", `${diagnostics.server_version || "unknown"} / ${diagnostics.uptime_seconds ?? 0}s`],
    ["Providers", `ASR ${providers.asr || "-"} · LLM ${providers.llm || "-"} · TTS ${providers.tts || "-"}`],
    ["Device adapter", `${deviceAdapter.selected || diagnostics.device_adapter || "-"} / ${deviceAdapter.status || "unknown"}${adapterMissing}`],
    ["Queue", `${counts.pending_device_commands ?? 0} pending / ${counts.device_command_acks ?? 0} ack`],
    ["Events", `${counts.device_events ?? 0} device event(s)`],
    ["Memory", `${counts.summary_memory ?? 0} summary / full history ${diagnostics.state?.full_history_enabled ? "on" : "off"}`],
    [
      "Session",
      `会话 ${session.persona ?? "-"} · 相位 ${session.session_phase ?? "-"} · idle ${session.idle_ms ?? 0}ms / sleep ${session.sleep_ms ?? 0}ms`,
    ],
    ["Avatar render", `${avatarBlock.render || "unknown"}`],
  ]
    .map(([label, value]) => `<div><dt>${escapeHtml(label)}</dt><dd>${escapeHtml(value)}</dd></div>`)
    .join("");
}

function renderProviderStatus() {
  if (!els.providerStatusBadge || !els.providerStatusList) return;
  const providerStatus = state.providerStatus;
  if (!providerStatus) {
    els.providerStatusBadge.textContent = state.backendOnline ? "loading" : "offline";
    els.providerStatusList.innerHTML = `
      <div>
        <dt>Providers</dt>
        <dd>${state.backendOnline ? "Loading provider status" : "Offline"}</dd>
      </div>
    `;
    return;
  }

  const providers = providerStatus.providers || {};
  els.providerStatusBadge.textContent = providerStatus.can_claim_real_ai ? "real-ready" : "mock/limited";
  els.providerStatusList.innerHTML = ["llm", "asr", "tts"]
    .map((kind) => {
      const item = providers[kind] || {};
      const missing = item.missing_config?.length ? ` missing_config=${item.missing_config.join(", ")}` : "";
      const real = item.can_claim_real_ai ? "real" : item.is_mock ? "mock" : "limited";
      return `<div><dt>${escapeHtml(kind.toUpperCase())}</dt><dd>${escapeHtml(`${item.selected || "-"} / ${item.status || "unknown"} / ${real}${missing}`)}</dd></div>`;
    })
    .join("");
}

function capabilityStatus(policy, key) {
  return policy.capabilities?.[key]?.status || "unknown";
}

function renderPolicy() {
  if (!els.policyBadge || !els.policyList) return;
  const policy = state.policy;
  if (!policy) {
    els.policyBadge.textContent = state.backendOnline ? "loading" : "offline";
    els.policyList.innerHTML = `
      <div>
        <dt>Policy</dt>
        <dd>${state.backendOnline ? "Loading policy" : "Offline"}</dd>
      </div>
    `;
    return;
  }

  const privacy = policy.privacy || {};
  const providers = policy.providers || {};
  const providerDisclosure = policy.provider_disclosure || {};
  const personas = policy.personas || [];
  const personaLabel = (p) =>
    `${p.name}${p.default ? "(默认)" : p.adult_opt_in_required ? "(需成年同意)" : ""}`;
  els.policyBadge.textContent = policy.schema_version || "policy";
  els.policyList.innerHTML = [
    ["Full history", privacy.full_history_default_enabled ? "default on" : "default off / opt-in only"],
    ["Mock disclosure", providerDisclosure.mock_disclosure_required ? `required: ASR ${providers.asr || "-"} · LLM ${providers.llm || "-"} · TTS ${providers.tts || "-"}` : "not required"],
    ["Tools", `reminders ${capabilityStatus(policy, "reminders")} · weather ${capabilityStatus(policy, "weather")}`],
    ["Intimacy", capabilityStatus(policy, "romantic_companion")],
    ["Clinical boundary", `psychological_diagnosis ${capabilityStatus(policy, "psychological_diagnosis")} · medical_treatment ${capabilityStatus(policy, "medical_treatment")}`],
    ["Personas", personas.map(personaLabel).join(" · ") || "无"],
  ]
    .map(([label, value]) => `<div><dt>${escapeHtml(label)}</dt><dd>${escapeHtml(value)}</dd></div>`)
    .join("");
}

function escapeHtml(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function addMessage(role, text) {
  const message = document.createElement("div");
  message.className = `message ${role}`;
  const label = role === "user" ? "用户" : "AI 伙伴";
  message.innerHTML = `<small>${label}</small>${escapeHtml(text)}`;
  els.chatLog.appendChild(message);
  els.chatLog.scrollTop = els.chatLog.scrollHeight;
}

function addSystemMessage(text) {
  const message = document.createElement("div");
  message.className = "message system";
  message.innerHTML = `<small>系统</small>${escapeHtml(text)}`;
  els.chatLog.appendChild(message);
  els.chatLog.scrollTop = els.chatLog.scrollHeight;
}

async function apiFetch(path, options = {}) {
  const response = await fetch(`${API_BASE}${path}`, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  if (!response.ok) {
    // Surface the HTTP error (with body) so the caller can map it honestly.
    let body = {};
    try {
      body = await response.json();
    } catch (_err) {
      // non-JSON error body; keep body empty
    }
    const error = new Error(`API ${path} failed with ${response.status}`);
    error.status = response.status;
    error.body = body;
    throw error;
  }
  return response.json();
}

async function checkBackend() {
  try {
    await apiFetch("/health");
    state.backendOnline = true;
    logEvent("api.connected", "后端 API 已连接");
    await syncBackendState();
  } catch {
    state.backendOnline = false;
    // No silent local mock: only the explicit "离线演示模式" toggle may use a
    // local placeholder, and the connection badge always shows Local/offline.
    logEvent("api.offline", "未连接后端；仅离线演示模式可使用本地占位");
  }
  render();
}

async function syncBackendState() {
  if (!state.backendOnline) return;
  const [memory, fullHistory, reminders] = await Promise.all([
    apiFetch("/memory/summary"),
    apiFetch("/memory/full-history"),
    apiFetch("/reminders"),
  ]);
  state.summaryMemory = memory.items || state.summaryMemory;
  state.fullMemory = Boolean(fullHistory.enabled);
  state.reminders = reminders.items || [];
  els.fullMemoryToggle.checked = state.fullMemory;
  await syncConsents();
  await syncDiagnostics();
  await syncPolicy();
  await syncProviderStatus();
}

async function syncDiagnostics() {
  if (!state.backendOnline) return;
  try {
    state.diagnostics = await apiFetch("/diagnostics");
    // Reuse the server-declared idle/sleep thresholds (never hardcode them).
    if (state.diagnostics && state.diagnostics.session) {
      const sess = state.diagnostics.session;
      avatar.setThresholds(sess.idle_ms, sess.sleep_ms);
    }
  } catch (error) {
    logEvent("diagnostics.error", error.message);
  }
}

async function syncPolicy() {
  if (!state.backendOnline) return;
  try {
    state.policy = await apiFetch("/policy");
  } catch (error) {
    logEvent("policy.error", error.message);
  }
}

async function syncProviderStatus() {
  if (!state.backendOnline) return;
  try {
    state.providerStatus = await apiFetch("/providers/status");
  } catch (error) {
    logEvent("providers.error", error.message);
  }
}

async function syncConsents() {
  if (!state.backendOnline) return;
  try {
    state.consents = await apiFetch("/consents");
  } catch (error) {
    logEvent("consents.error", error.message);
  }
}

async function postDeviceEvent(type, detail) {
  if (!state.backendOnline) return;
  try {
    await apiFetch("/device/events", {
      method: "POST",
      body: JSON.stringify({ type, detail }),
    });
  } catch {
    state.backendOnline = false;
  }
}

// Honest send: typing -> /session/message; voice -> /asr/transcribe (listening)
// then /session/message (thinking). A non-2xx HTTP response is mapped to
// error/blocked with a neutral caption and NEVER falls back to a local mock.
async function sendText(inputMode, text) {
  const nickname = els.nicknameInput.value.trim() || "主人";
  const persona = els.personaSelect.value;

  if (state.backendOnline) {
    try {
      let finalText = text;
      if (inputMode === "voice") {
        // Frontend-derived intermediate state: ASR listening in progress.
        avatar.beginListening();
        const asr = await apiFetch("/asr/transcribe", {
          method: "POST",
          body: JSON.stringify({
            text: finalText,
            language: "zh-CN",
            audio_format: "mock",
            nickname,
            persona,
          }),
        });
        finalText = (asr.transcript && asr.transcript.text) ? asr.transcript.text : finalText;
      }
      // Frontend-derived intermediate state: LLM thinking in progress.
      avatar.beginThinking();
      const payload = await apiFetch("/session/message", {
        method: "POST",
        body: JSON.stringify({
          text: finalText,
          nickname,
          persona,
          fullMemory: state.fullMemory,
        }),
      });
      syncSessionState(payload);
      // Terminal state is authoritative from the backend avatar block.
      avatar.applyServerAvatar(payload.avatar);
      await syncDiagnostics();
      await syncPolicy();
      await syncProviderStatus();
      return {
        reply: payload.reply,
        memory_ops: payload.memory_ops || [],
        tool_calls: payload.tool_calls || [],
        device_commands: payload.device_commands || [],
        source: payload.asr ? "api_voice" : "api",
        request_id: payload.request_id,
        asr_request_id: payload.asr?.request_id,
      };
    } catch (err) {
      if (err && typeof err.status === "number") {
        // Non-2xx HTTP response received -> honest error/blocked mapping.
        // NEVER call a local mock (P0-5 hard requirement).
        const body = err.body || {};
        avatar.applyError(body.error, body.kind, body.message);
        const mapped =
          typeof mapErrorToAvatarState !== "undefined"
            ? mapErrorToAvatarState(body.error, body.kind)
            : null;
        const caption = mapped ? mapped.reason : "服务暂时不可用，请稍后再试";
        addSystemMessage(caption);
        logEvent("api.error", `${body.error || "?"} / ${body.kind || "?"}`);
      } else {
        // Network failure: no HTTP response at all (backend unreachable).
        state.backendOnline = false;
        if (state.localDemoMode) {
          logEvent("api.offline.demo", "无后端，使用本地离线演示（Local）");
          return localMockResult(text);
        }
        avatar.toOffline();
        addSystemMessage("后端未连接。开启「离线演示模式」可使用本地占位回复。");
        logEvent("api.offline", "后端不可达");
      }
      return null;
    }
  }

  // No backend reachable at all.
  if (state.localDemoMode) {
    return localMockResult(text);
  }
  avatar.toOffline();
  addSystemMessage("后端未连接。开启「离线演示模式」可使用本地占位回复。");
  return null;
}

function syncSessionState(payload) {
  if (payload.state) {
    state.summaryMemory = payload.state.summary_memory || state.summaryMemory;
    state.reminders = payload.state.reminders || state.reminders;
    state.fullMemory = Boolean(payload.state.full_history_enabled);
    els.fullMemoryToggle.checked = state.fullMemory;
  }
}

// Local placeholder used ONLY in the explicit offline demo mode. The connection
// badge already shows Local, so this is never silent.
function localMockResult(text) {
  maybeCaptureReminder(text);
  maybeUpdateMemory(text);
  const reply = mockAiReply(text);
  avatar.applyServerAvatar({
    state: reply.intent === "homecoming" ? "homecoming" : "speaking",
    emotion: reply.emotion,
    action: reply.action,
    reason: null,
  });
  return {
    reply,
    memory_ops: [],
    tool_calls: [],
    device_commands: [],
    source: "local",
  };
}

async function handleUserMessage(text) {
  if (!text.trim()) return;

  const startedAt = performance.now();
  addMessage("user", text);
  logEvent("asr.simulated", text);

  if (!state.connected) {
    await device.connect();
  }

  const result = await sendText(state.inputMode, text);
  const latency = Math.round(performance.now() - startedAt);
  els.latencyBadge.textContent = `${latency} ms`;

  if (!result) {
    render();
    return;
  }

  addMessage("ai", result.reply.text);
  logEvent("llm.reply", `${result.reply.intent} / ${result.reply.emotion} / ${result.source}`);
  if (result.device_commands?.length) {
    logEvent("device.commands", `${result.device_commands.length} command(s) from protocol`);
  }
  if (result.tool_calls?.length) {
    logEvent("tool.calls", `${result.tool_calls.length} tool call(s) from protocol`);
  }
  if (result.memory_ops?.length) {
    logEvent("memory.ops", `${result.memory_ops.length} memory op(s) from protocol`);
  }
  if (state.fullMemory && result.source === "local") {
    state.fullHistory.push({ user: text, ai: result.reply.text, time: new Date().toISOString() });
  }

  // Speaking animation duration estimated from the display text length.
  const displayText = result.reply.display_text || result.reply.text || "";
  const speakMs = Math.min(6000, Math.max(1200, displayText.length * 90));
  await wait(speakMs);
  // Return to idle (or stay in error/blocked/offline which must persist).
  if (["speaking", "waking", "homecoming"].includes(avatar.current.state)) {
    avatar.toIdle();
  }
  render();
}

function mockAiReply(text) {
  const nickname = els.nicknameInput.value.trim() || "主人";
  const persona = els.personaSelect.value;

  if (/回来|回家|宝宝/.test(text)) {
    const intimate = persona === "intimate";
    return {
      intent: "homecoming",
      emotion: "surprised",
      action: "wake_and_wave",
      text: intimate
        ? `${nickname}，怎么才回来呀。我刚刚还在等你。`
        : `${nickname}，你回来啦。今天辛苦了，要不要先坐一会儿？`,
      tts_text: intimate
        ? `${nickname}，怎么才回来呀。我刚刚还在等你。`
        : `${nickname}，你回来啦。今天辛苦了，要不要先坐一会儿？`,
      display_text: intimate
        ? `${nickname}，怎么才回来呀。我刚刚还在等你。`
        : `${nickname}，你回来啦。今天辛苦了，要不要先坐一会儿？`,
    };
  }

  if (/累|烦|难受|压力|复盘/.test(text)) {
    return {
      intent: "emotional_support",
      emotion: "calm",
      action: "listen",
      text: "我先听你说。你可以从今天最消耗你的那一件事开始，我会帮你整理重点。",
      tts_text: "我先听你说。你可以从今天最消耗你的那一件事开始，我会帮你整理重点。",
      display_text: "我先听你说。你可以从最消耗你的事开始。",
    };
  }

  if (/提醒|闹钟|待办|明天|今晚|明晚/.test(text)) {
    return {
      intent: "reminder",
      emotion: "focused",
      action: "confirm",
      text: "我先帮你记下了。接入真实服务后，这里会同步到设备提醒和手机 App。",
      tts_text: "我先帮你记下了。接入真实服务后，这里会同步到设备提醒和手机 App。",
      display_text: "已记录提醒。",
    };
  }

  if (/天气/.test(text)) {
    return {
      intent: "weather",
      emotion: "neutral",
      action: "explain",
      text: "天气能力需要后端接入天气 API。当前测试版先保留入口，不返回真实天气。",
      tts_text: "天气能力需要后端接入天气 API。当前测试版先保留入口，不返回真实天气。",
      display_text: "天气接口待接入。",
    };
  }

  return {
    intent: "conversation",
    emotion: "friendly",
    action: "idle_talk",
    text: "我在。你可以继续说，我会把重要内容整理成摘要记忆。",
    tts_text: "我在。你可以继续说，我会把重要内容整理成摘要记忆。",
    display_text: "我在，继续说。",
  };
}

function maybeUpdateMemory(text) {
  const useful = /喜欢|记住|我叫|以后|偏好/.test(text);
  if (!useful) return;

  const memory = `用户确认信息：${text}`;
  state.summaryMemory.unshift(memory);
  state.summaryMemory = state.summaryMemory.slice(0, 8);
  logEvent("memory.summary.updated", memory);
}

function maybeCaptureReminder(text) {
  if (!/提醒|闹钟|待办/.test(text)) return;

  const timeMatch = text.match(/(今天|明天|今晚|明晚|周末|[0-9]{1,2}\s*点)/);
  const time = timeMatch ? timeMatch[0] : "待确认时间";
  const cleanText = text.replace(/提醒我|提醒|闹钟|待办/g, "").trim() || text;
  state.reminders.unshift({ id: `local-${Date.now()}`, time, text: cleanText });
  logEvent("tool.reminder.created", `${time} / ${cleanText}`);
}

els.bootBtn.addEventListener("click", () => device.connect());
els.wakeBtn.addEventListener("click", () => device.wake("manual button"));
els.sleepBtn.addEventListener("click", () => device.sleep());
els.errorBtn.addEventListener("click", () => device.showError("模拟显示模组断连或温度过高"));

els.voiceBtn.addEventListener("click", () => {
  state.inputMode = state.inputMode === "voice" ? "text" : "voice";
  const active = state.inputMode === "voice";
  els.voiceBtn.setAttribute("aria-pressed", active ? "true" : "false");
  els.voiceBtn.classList.toggle("active", active);
  logEvent("input.mode", active ? "语音输入模式（前置 /asr/transcribe）" : "打字输入模式");
});

els.localDemoToggle.addEventListener("change", () => {
  state.localDemoMode = els.localDemoToggle.checked;
  logEvent("demo.mode", state.localDemoMode ? "开启离线演示（Local）" : "关闭离线演示");
  render();
});

els.chatForm.addEventListener("submit", (event) => {
  event.preventDefault();
  const text = els.messageInput.value.trim();
  els.messageInput.value = "";
  handleUserMessage(text);
});

document.querySelectorAll("[data-prompt]").forEach((button) => {
  button.addEventListener("click", () => {
    els.messageInput.value = button.dataset.prompt;
    els.messageInput.focus();
  });
});

els.fullMemoryToggle.addEventListener("change", async () => {
  // Stage 6 (T3, decision #7): reuse this single wiring for the full-history
  // POST, and ADD the consent linkage (grant/revoke full_history) here so the
  // memory switch and the consent ledger stay in sync. No separate fork.
  await setFullMemoryEnabled(els.fullMemoryToggle.checked);
});

/**
 * Stage 6 (T3) unified full-history setter.
 *  - persists the toggle via POST /memory/full-history (existing behavior);
 *  - on enable:  grant `full_history` consent (POST /consents);
 *  - on disable: withdraw `full_history` consent (append-only revoke) so the
 *    gate re-closes honestly (decision #5).
 * Online only touches the backend; offline Local mode is not persisted to the
 * server (the toggle is a UI affordance; data control routes to LocalStateStore
 * via DataControls instead).
 */
async function setFullMemoryEnabled(enabled) {
  state.fullMemory = Boolean(enabled);
  logEvent("memory.full_history", state.fullMemory ? "用户开启完整历史" : "用户关闭完整历史");
  if (state.backendOnline) {
    try {
      await apiFetch("/memory/full-history", {
        method: "POST",
        body: JSON.stringify({ enabled: state.fullMemory }),
      });
      if (state.consentController) {
        const policyVersion = (state.policy && state.policy.policy_version) || "1.0.0";
        const evidence = { source: "memory_toggle", policy_version: policyVersion };
        if (state.fullMemory) {
          await state.consentController.grant(["full_history"], policyVersion, evidence);
        } else {
          await state.consentController.revoke("full_history");
        }
        // Refresh the consent summary so the settings view reflects it.
        await syncConsents();
      }
    } catch (error) {
      state.backendOnline = false;
      logEvent("api.fallback", error.message);
    }
  }
  render();
}

els.reminderForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const text = els.reminderText.value.trim();
  const time = els.reminderTime.value.trim() || "待确认时间";
  if (!text) return;

  if (state.backendOnline) {
    try {
      const payload = await apiFetch("/reminders", {
        method: "POST",
        body: JSON.stringify({ time, text }),
      });
      state.reminders = payload.items || state.reminders;
    } catch (error) {
      state.backendOnline = false;
      state.reminders.unshift({ id: `local-${Date.now()}`, time, text });
      logEvent("api.fallback", error.message);
    }
  } else if (state.localDemoMode) {
    state.reminders.unshift({ id: `local-${Date.now()}`, time, text });
  } else {
    state.reminders.unshift({ id: `local-${Date.now()}`, time, text });
    logEvent("reminder.local", "无后端，本地暂存提醒");
  }

  logEvent("tool.reminder.created", `${time} / ${text}`);
  els.reminderText.value = "";
  els.reminderTime.value = "";
  render();
});

els.clearLogBtn.addEventListener("click", () => {
  state.logs = [];
  render();
});

// --------------------------------------------------------------------------- //
// Stage 6 (sellable): UX control orchestration (T1/T2/T3/T4/T6/T7)
// --------------------------------------------------------------------------- //
// Module instances (created in bootStage6). The new frontend modules are plain
// classes hung on `window` and loaded before app.js (shared knowledge #9/#10).
let consentController = null;
let localStore = null;
let dataControls = null;
let devicePairingView = null;
let settingsView = null;
let wizard = null;
let securityController = null;

function openSettings() {
  if (settingsView) settingsView.open();
}

function closeSettings() {
  if (settingsView) settingsView.close();
}

/**
 * App-level data-control router (architecture §2 `routeDataControl`). Online
 * path -> backend endpoints; offline Local mode -> LocalStateStore. The actual
 * branching lives inside DataControls, keyed off `state.backendOnline`.
 */
function routeDataControl(action, opts) {
  if (!dataControls) return null;
  if (action === "export") return dataControls.exportData(Boolean(opts && opts.anonymize));
  if (action === "delete") return dataControls.requestDelete();
  return null;
}

// --------------------------------------------------------------------------- //
// Stage 7 (sellable): security orchestration (P0-2 / P0-4)
// --------------------------------------------------------------------------- //
// `securityUi` owns the security modals + honest error mapping and is handed to
// SettingsView. Online actions hit the backend via SecurityController; offline
// crypto-erasure maps to LocalStateStore.eraseLocal(). No silent degradation:
// an HTTP error is surfaced in plain language (decision #1).
function honestError(err) {
  const status = err && typeof err.status === "number" ? err.status : 0;
  if (status === 423) return "密钥已锁定，请先解锁。";
  if (status === 401) return "口令错误。";
  if (status === 400) return "请求无效。";
  return err && err.message ? err.message : "未知错误";
}

function securityOnlineStatus(s) {
  s = s || {};
  const srcMap = { generated: "设备生成（未设口令）", restored: "已恢复", passphrase: "口令包裹" };
  const src = srcMap[s.key_source] || s.key_source || "未知";
  const rows = [
    ["加密", s.encryption_enabled ? "已启用" : "未启用"],
    ["算法", s.algorithm || "-"],
    ["密钥来源", src],
    ["口令保护", s.passphrase_set ? "已设置" : "未设置"],
    ["密钥状态", s.locked ? "已锁定（需解锁）" : "已解锁"],
  ];
  let html = rows
    .map(([k, v]) => '<p class="kv">' + escapeHtml(k) + "：" + escapeHtml(String(v)) + "</p>")
    .join("");
  if (s.retention && typeof s.retention === "object") {
    const r = s.retention;
    const days = r.full_history_ms ? Math.round(r.full_history_ms / (24 * 60 * 60 * 1000)) : 30;
    html += '<p class="kv">完整历史保留：≤' + days + ' 天（到期自动清除）</p>';
    html += '<p class="kv">摘要记忆：' + escapeHtml(r.summary || "permanent") + "</p>";
  }
  if (s.locked) {
    html += '<p class="memory-honest">密钥已锁定。导出或轮换前需先在「设置 / 解锁」中解锁。</p>';
  }
  return html;
}

function securityOfflineStatus() {
  return (
    '<p class="kv">本地加密：AES-GCM-256（Web Crypto，零三方依赖）</p>' +
    '<p class="kv">密钥：设备绑定（IndexedDB），不发送任何服务器</p>' +
    '<p class="kv">口令：可在首次向导中附加（离线等价设备绑定）</p>' +
    '<p class="memory-honest">离线（Local）模式下，导出口令加密与加密擦除作用于本地浏览器存储。</p>'
  );
}

const securityUi = {
  els: {},

  refreshStatus: async function () {
    const statusEl = this.els.status;
    if (!statusEl) return;
    if (!state.backendOnline) {
      statusEl.innerHTML = securityOfflineStatus();
      if (this.els.setPassphraseBtn) this.els.setPassphraseBtn.disabled = true;
      if (this.els.rotateKeyBtn) this.els.rotateKeyBtn.disabled = true;
      if (this.els.eraseBtn) this.els.eraseBtn.disabled = false; // local erase
      return;
    }
    if (!securityController) return;
    try {
      const s = await securityController.status();
      statusEl.innerHTML = securityOnlineStatus(s);
      if (this.els.setPassphraseBtn) this.els.setPassphraseBtn.disabled = false;
      if (this.els.rotateKeyBtn) this.els.rotateKeyBtn.disabled = false;
      if (this.els.eraseBtn) this.els.eraseBtn.disabled = false;
    } catch (err) {
      statusEl.innerHTML = '<p class="kv">无法读取安全状态：' + escapeHtml(err.message) + "</p>";
    }
  },

  openUnlockModal: function () {
    if (this.els.unlockModal) this.els.unlockModal.classList.add("open");
    if (this.els.unlockPassphrase) this.els.unlockPassphrase.value = "";
  },
  closeUnlockModal: function () {
    if (this.els.unlockModal) this.els.unlockModal.classList.remove("open");
  },
  doUnlock: async function () {
    const pw = this.els.unlockPassphrase ? this.els.unlockPassphrase.value : "";
    if (!securityController) return;
    try {
      await securityController.unlock(pw);
      this.closeUnlockModal();
      this.showMessage("已解锁数据密钥。");
      this.refreshStatus();
    } catch (err) {
      this.showMessage("解锁失败：" + honestError(err));
    }
  },

  openPassphraseModal: function () {
    if (this.els.passphraseModal) this.els.passphraseModal.classList.add("open");
    if (this.els.passphraseOld) this.els.passphraseOld.value = "";
    if (this.els.passphraseNew) this.els.passphraseNew.value = "";
    if (this.els.passphraseNewConfirm) this.els.passphraseNewConfirm.value = "";
    if (this.els.passphraseMsg) this.els.passphraseMsg.textContent = "";
  },
  closePassphraseModal: function () {
    if (this.els.passphraseModal) this.els.passphraseModal.classList.remove("open");
  },
  setPassphrase: async function () {
    const old = this.els.passphraseOld ? this.els.passphraseOld.value : "";
    const pw = this.els.passphraseNew ? this.els.passphraseNew.value : "";
    const cf = this.els.passphraseNewConfirm ? this.els.passphraseNewConfirm.value : "";
    if (!pw) {
      if (this.els.passphraseMsg) this.els.passphraseMsg.textContent = "请填写新口令。";
      return;
    }
    if (pw !== cf) {
      if (this.els.passphraseMsg) this.els.passphraseMsg.textContent = "两次输入的口令不一致。";
      return;
    }
    if (!securityController) return;
    try {
      await securityController.setPassphrase(pw, old || null);
      this.closePassphraseModal();
      this.showMessage("数据口令已设置 / 更新。");
      this.refreshStatus();
    } catch (err) {
      if (this.els.passphraseMsg) this.els.passphraseMsg.textContent = "失败：" + honestError(err);
    }
  },

  rotateKey: async function () {
    if (!securityController) return;
    try {
      const r = await securityController.rotateKey();
      this.showMessage("密钥已轮换，已重新加密 " + (r.files_reencrypted || 0) + " 个文件。");
      this.refreshStatus();
    } catch (err) {
      this.showMessage("轮换失败：" + honestError(err));
    }
  },

  openEraseModal: function () {
    if (this.els.eraseModal) this.els.eraseModal.classList.add("open");
    if (this.els.eraseConfirmInput) this.els.eraseConfirmInput.value = "";
    if (this.els.eraseConfirmBtn) this.els.eraseConfirmBtn.disabled = true;
    if (this.els.eraseMsg) this.els.eraseMsg.textContent = "";
  },
  closeEraseModal: function () {
    if (this.els.eraseModal) this.els.eraseModal.classList.remove("open");
  },
  cryptoErase: async function () {
    try {
      if (state.backendOnline && securityController) {
        await securityController.erase();
      } else if (localStore) {
        // Offline 等效：销毁设备密钥 + 删除本地数据 blob（不可恢复）。
        await localStore.eraseLocal();
      } else {
        this.showMessage("无可擦除的本地数据。");
        this.closeEraseModal();
        return;
      }
      this.closeEraseModal();
      this.showMessage("已加密擦除（不可恢复）。即将重置应用…");
      window.setTimeout(function () { window.location.reload(); }, 700);
    } catch (err) {
      if (this.els.eraseMsg) this.els.eraseMsg.textContent = "擦除失败：" + honestError(err);
    }
  },

  showMessage: function (text) {
    const el = this.els.message;
    if (el) el.textContent = text;
  },
};

// Wire the security modals + populate securityUi.els. Called once from bootStage6
// after settingsView exists (so the settings security section can find its DOM).
function bootSecurity() {
  if (typeof SecurityController === "undefined") return;
  const q = (sel) => document.querySelector(sel);
  securityUi.els = {
    status: q("#settingsSecurityStatus"),
    message: q("#settingsSecurityMessage"),
    setPassphraseBtn: q("#settingsSetPassphraseBtn"),
    rotateKeyBtn: q("#settingsRotateKeyBtn"),
    eraseBtn: q("#settingsEraseBtn"),
    unlockModal: q("#unlockModal"),
    unlockPassphrase: q("#unlockPassphrase"),
    unlockCancelBtn: q("#unlockCancelBtn"),
    unlockConfirmBtn: q("#unlockConfirmBtn"),
    passphraseModal: q("#passphraseModal"),
    passphraseOld: q("#passphraseOld"),
    passphraseNew: q("#passphraseNew"),
    passphraseNewConfirm: q("#passphraseNewConfirm"),
    passphraseMsg: q("#passphraseMsg"),
    passphraseCancelBtn: q("#passphraseCancelBtn"),
    passphraseConfirmBtn: q("#passphraseConfirmBtn"),
    eraseModal: q("#eraseModal"),
    eraseConfirmInput: q("#eraseConfirmInput"),
    eraseConfirmBtn: q("#eraseConfirmBtn"),
    eraseCancelBtn: q("#eraseCancelBtn"),
    eraseMsg: q("#eraseMsg"),
  };
  const e = securityUi.els;
  if (e.unlockCancelBtn) e.unlockCancelBtn.addEventListener("click", () => securityUi.closeUnlockModal());
  if (e.unlockConfirmBtn) e.unlockConfirmBtn.addEventListener("click", () => securityUi.doUnlock());
  if (e.passphraseCancelBtn) e.passphraseCancelBtn.addEventListener("click", () => securityUi.closePassphraseModal());
  if (e.passphraseConfirmBtn) e.passphraseConfirmBtn.addEventListener("click", () => securityUi.setPassphrase());
  if (e.eraseCancelBtn) e.eraseCancelBtn.addEventListener("click", () => securityUi.closeEraseModal());
  if (e.eraseConfirmBtn) e.eraseConfirmBtn.addEventListener("click", () => securityUi.cryptoErase());
  if (e.eraseConfirmInput) {
    e.eraseConfirmInput.addEventListener("input", () => {
      if (e.eraseConfirmBtn) e.eraseConfirmBtn.disabled = e.eraseConfirmInput.value.trim() !== "擦除";
    });
  }
}

/**
 * First-run gate (P0-1, decision #3). Online: delegate to ConsentController's
 * fetchGate (GET /consents + GET /policy). Offline Local: read the local
 * consent mirror from LocalStateStore. Shows the wizard when not consented.
 */
async function maybeShowWizard() {
  if (!wizard) return;
  await wizard.loadPolicy();
  let gateOk = false;
  if (state.backendOnline) {
    if (state.consentController) {
      gateOk = await state.consentController.fetchGate();
    }
  } else if (localStore) {
    const local = localStore.get("consents");
    const pv = localStore.get("policyVersion") || "";
    gateOk = !!(
      local &&
      local.scopes &&
      local.scopes.policy_agreement &&
      local.scopes.policy_agreement.active &&
      local.policy_version === pv &&
      pv
    );
  }
  if (gateOk) {
    wizard.hide();
  } else {
    wizard.show();
  }
}

function bootStage6() {
  if (typeof LocalStateStore === "undefined") return;

  localStore = new LocalStateStore();
  consentController = new ConsentController({ apiFetch: apiFetch, state: state });
  dataControls = new DataControls({ apiFetch: apiFetch, getState: () => state, localStore: localStore });
  devicePairingView = new DevicePairingView({ apiFetch: apiFetch, getState: () => state });
  wizard = new SetupWizard({ consentController: consentController, securityController: securityController, localStore: localStore, getState: () => state });
  securityController = new SecurityController({ apiFetch: apiFetch, getState: () => state });
  settingsView = new SettingsView({
    getState: () => state,
    consentController: consentController,
    dataControls: dataControls,
    devicePairingView: devicePairingView,
    setFullMemoryEnabled: setFullMemoryEnabled,
    securityController: securityController,
    securityUi: securityUi,
  });

  // Expose the controller so setFullMemoryEnabled() can reach it.
  state.consentController = consentController;

  // Settings entry + panel wiring (P1-1).
  const settingsEntryBtn = document.querySelector("#settingsEntryBtn");
  if (settingsEntryBtn) settingsEntryBtn.addEventListener("click", openSettings);
  settingsView.init({
    root: document.querySelector("#settingsPanel"),
    body: document.querySelector("#settingsBody"),
    closeBtn: document.querySelector("#settingsClose"),
    localBadge: document.querySelector("#settingsLocalBadge"),
  });
  settingsView._wizard = wizard;

  // Wizard wiring (P0-1).
  wizard.init({
    root: document.querySelector("#setupWizard"),
    step: document.querySelector("#wizardStep"),
    back: document.querySelector("#wizardBack"),
    next: document.querySelector("#wizardNext"),
    submit: document.querySelector("#wizardSubmit"),
  });
  // Fallback hook used by SettingsView when withdrawing adult opt-in.
  window.__showWizard = function () { if (wizard) wizard.show(); };

  // Data controls: wire the delete-confirm modal (P0-3).
  dataControls.init({
    deleteModal: document.querySelector("#deleteModal"),
    deleteConfirmBtn: document.querySelector("#deleteConfirmBtn"),
    deleteCancelBtn: document.querySelector("#deleteCancelBtn"),
    deleteConfirmInput: document.querySelector("#deleteConfirmInput"),
    deleteExportBtn: document.querySelector("#deleteExportBtn"),
    dataMessage: null,
  });

  // Device pairing base els (buttons are (re)built inside the settings panel).
  devicePairingView.init({});
  // Stage7 (P0-2 / P0-4): wire security modals + status; expose controller.
  state.securityController = securityController;
  bootSecurity();
}

logEvent("prototype.ready", "软件测试台已加载");
bootStage6();
checkBackend()
  .then(() => { maybeShowWizard(); })
  .catch(() => { maybeShowWizard(); });
render();
