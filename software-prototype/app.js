const API_BASE = window.location.protocol === "file:" ? "http://127.0.0.1:8787" : "";

const state = {
  connected: false,
  backendOnline: false,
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
  logs: [],
};

const els = {
  avatar: document.querySelector("#avatar"),
  bootBtn: document.querySelector("#bootBtn"),
  wakeBtn: document.querySelector("#wakeBtn"),
  sleepBtn: document.querySelector("#sleepBtn"),
  errorBtn: document.querySelector("#errorBtn"),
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

class MockDeviceAdapter {
  async connect() {
    await wait(250);
    state.connected = true;
    state.mode = "idle";
    await postDeviceEvent("device.connected", "设备已连接，进入待机状态");
    logEvent("device.connected", "设备已连接，进入待机状态");
    render();
  }

  async wake(reason = "manual") {
    if (!state.connected) {
      await this.connect();
    }
    state.mode = "awake";
    await postDeviceEvent("device.wake", `设备唤醒：${reason}`);
    logEvent("device.wake", `设备唤醒：${reason}`);
    render();
  }

  sleep() {
    state.mode = "sleeping";
    postDeviceEvent("device.sleep", "设备进入休眠");
    logEvent("device.sleep", "设备进入休眠");
    render();
  }

  showSpeaking(text) {
    state.mode = "speaking";
    postDeviceEvent("device.speaking", text);
    logEvent("device.speaking", text);
    render(text);
  }

  showError(message) {
    state.mode = "error";
    postDeviceEvent("device.error", message);
    logEvent("device.error", message);
    render(message);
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

function render(captionOverride) {
  els.connectionDot.classList.toggle("connected", state.connected);
  els.connectionLabel.textContent = state.connected
    ? `已连接 · ${state.battery}% · ${state.backendOnline ? "API" : "Local"}`
    : `未连接 · ${state.backendOnline ? "API ready" : "Local only"}`;
  els.modeBadge.textContent = state.mode;
  els.avatar.className = `avatar ${avatarClassForMode(state.mode)}`;
  els.caption.textContent = captionOverride || captionForMode(state.mode);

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
    ["Session", `会话 ${session.persona ?? "-"} · 相位 ${session.session_phase ?? "-"} · idle ${session.idle_ms ?? 0}ms / sleep ${session.sleep_ms ?? 0}ms`],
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

function avatarClassForMode(mode) {
  if (mode === "sleeping" || mode === "offline") return "sleeping";
  if (mode === "speaking") return "speaking";
  if (mode === "error") return "error";
  return "";
}

function captionForMode(mode) {
  const captions = {
    offline: "等待设备连接",
    idle: "待机中：角色在舱内保持轻微呼吸动画",
    awake: "已醒来：等待用户说话",
    sleeping: "已休眠：保留低功耗待机",
    speaking: "正在说话",
    error: "设备异常：等待恢复",
  };
  return captions[mode] || "未知状态";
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

async function apiFetch(path, options = {}) {
  const response = await fetch(`${API_BASE}${path}`, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  if (!response.ok) {
    throw new Error(`API ${path} failed with ${response.status}`);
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
    logEvent("api.offline", "未连接后端，使用浏览器本地模拟");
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
  await syncDiagnostics();
  await syncPolicy();
  await syncProviderStatus();
}

async function syncDiagnostics() {
  if (!state.backendOnline) return;
  try {
    state.diagnostics = await apiFetch("/diagnostics");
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

async function requestAiReply(text) {
  if (!state.backendOnline) {
    maybeCaptureReminder(text);
    maybeUpdateMemory(text);
    return {
      reply: mockAiReply(text),
      memory_ops: [],
      tool_calls: [],
      device_commands: [],
      source: "local",
    };
  }

  try {
    const payload = await apiFetch("/session/voice-message", {
      method: "POST",
      body: JSON.stringify({
        text,
        language: "zh-CN",
        audio_format: "mock",
        nickname: els.nicknameInput.value.trim() || "主人",
        persona: els.personaSelect.value,
        fullMemory: state.fullMemory,
      }),
    });
    const sessionPayload = payload.session || payload;
    if (sessionPayload.state) {
      state.summaryMemory = sessionPayload.state.summary_memory || state.summaryMemory;
      state.reminders = sessionPayload.state.reminders || state.reminders;
      state.fullMemory = Boolean(sessionPayload.state.full_history_enabled);
      els.fullMemoryToggle.checked = state.fullMemory;
    }
    await syncDiagnostics();
    await syncPolicy();
    await syncProviderStatus();
    return {
      reply: sessionPayload.reply,
      memory_ops: sessionPayload.memory_ops || [],
      tool_calls: sessionPayload.tool_calls || [],
      device_commands: sessionPayload.device_commands || [],
      source: payload.asr ? "api_voice" : "api",
      request_id: sessionPayload.request_id,
      asr_request_id: payload.asr?.request_id,
    };
  } catch (error) {
    state.backendOnline = false;
    logEvent("api.fallback", error.message);
    maybeCaptureReminder(text);
    maybeUpdateMemory(text);
    return {
      reply: mockAiReply(text),
      memory_ops: [],
      tool_calls: [],
      device_commands: [],
      source: "local",
    };
  }
}

async function handleUserMessage(text) {
  if (!text.trim()) return;

  const startedAt = performance.now();
  addMessage("user", text);
  logEvent("asr.simulated", text);

  if (!state.connected) {
    await device.connect();
  }

  await device.wake("user input");
  await wait(180);
  const result = await requestAiReply(text);
  const latency = Math.round(performance.now() - startedAt);
  els.latencyBadge.textContent = `${latency} ms`;

  addMessage("ai", result.reply.text);
  device.showSpeaking(result.reply.display_text || result.reply.text);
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
  logEvent("tts.simulated", "已生成模拟语音输出");

  if (state.fullMemory && result.source === "local") {
    state.fullHistory.push({ user: text, ai: result.reply.text, time: new Date().toISOString() });
  }

  render(result.reply.display_text || result.reply.text);
  await wait(1100);
  if (state.mode === "speaking") {
    state.mode = "awake";
    render();
  }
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
  state.fullMemory = els.fullMemoryToggle.checked;
  logEvent("memory.full_history", state.fullMemory ? "用户开启完整历史" : "用户关闭完整历史");
  if (state.backendOnline) {
    try {
      await apiFetch("/memory/full-history", {
        method: "POST",
        body: JSON.stringify({ enabled: state.fullMemory }),
      });
    } catch (error) {
      state.backendOnline = false;
      logEvent("api.fallback", error.message);
    }
  }
  render();
});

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
  } else {
    state.reminders.unshift({ id: `local-${Date.now()}`, time, text });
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

logEvent("prototype.ready", "软件测试台已加载");
checkBackend();
render();
