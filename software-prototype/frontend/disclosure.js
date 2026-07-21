/**
 * DisclosureHelper -- Stage 6 (sellable) single, honest rendering outlet.
 *
 * HARD RED LINE (shared knowledge #3): ALL "mock / limited / real-ready /
 * not_ready / 已连接真实设备 / transport" copy is generated ONLY here, from the
 * backend `provider_status` (`build_provider_status()`) and `adapterStatus`
 * (`device_adapter_status`). No other module may invent `is_mock` or claim a
 * "connected real device". Under `is_mock`, the device MUST read
 * "模拟运行器（无真实硬件）".
 *
 * Every function is PURE (string-building only, no DOM, no fetch) so it is
 * unit-tested under Node with no jsdom. Output is HTML-escaped.
 */
(function (global) {
  "use strict";

  function escapeHtml(value) {
    return String(value == null ? "" : value)
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#039;");
  }

  /**
   * Map a single provider detail to one of the four honest vocabulary states.
   * @returns {"not_ready"|"mock"|"limited"|"real-ready"}
   */
  function providerKind(detail) {
    if (!detail || typeof detail !== "object") return "not_ready";
    if (detail.status && detail.status !== "ready") return "not_ready";
    if (detail.is_mock) return "mock";
    // Real provider that is ready but cannot claim real AI (incomplete
    // disclosure) is shown as "limited" -- never impersonating full real AI.
    if (detail.can_claim_real_ai) return "real-ready";
    return "limited";
  }

  var KIND_LABELS = {
    "not_ready": "未就绪 / not_ready",
    "mock": "模拟 / mock",
    "limited": "真实（受限）/ limited",
    "real-ready": "真实就绪 / real-ready",
  };

  /**
   * Top-level badge text for the AI status block.
   * "real AI" is claimed ONLY when can_claim_real_ai is true.
   */
  function providerStatusBadgeText(providerStatus) {
    if (!providerStatus || !providerStatus.can_claim_real_ai) return "mock / limited";
    return "real-ready";
  }

  /**
   * Render per-provider disclosure rows as an escaped HTML string.
   * Honestly shows: kind label, is_mock badge, missing-config note, and the
   * explicit "缺少配置，未伪装成功" line for not_ready providers.
   */
  function renderProviderDisclosure(providerStatus) {
    if (!providerStatus || !providerStatus.providers) {
      return '<div class="disclosure-empty">无法读取 AI 接入状态。</div>';
    }
    const providers = providerStatus.providers || {};
    const rows = ["llm", "asr", "tts"]
      .map(function (kind) {
        const item = providers[kind] || {};
        const k = providerKind(item);
        const mockBadge = item.is_mock
          ? '<span class="badge disclosure-mock">mock</span>'
          : '<span class="badge disclosure-real">real</span>';
        let extra = "";
        if (k === "not_ready") {
          const missing = Array.isArray(item.missing_config)
            ? item.missing_config.join(", ")
            : "";
          extra =
            '<div class="disclosure-note disclosure-warn">缺少配置，未伪装成功' +
            (missing ? "（" + escapeHtml(missing) + "）" : "") +
            "</div>";
        }
        return (
          '<div class="disclosure-row">' +
          '<div class="disclosure-kind">' +
          escapeHtml(kind.toUpperCase()) +
          "</div>" +
          '<div class="disclosure-state">' +
          escapeHtml(KIND_LABELS[k] || k) +
          " " +
          mockBadge +
          "</div>" +
          extra +
          "</div>"
        );
      })
      .join("");

    const canClaim = Boolean(providerStatus.can_claim_real_ai);
    const realClaim = canClaim
      ? '<div class="disclosure-note disclosure-real">已接入真实 AI 供应商（已完整披露）。</div>'
      : '<div class="disclosure-note">当前为模拟 / 受限供应商，未声称真实 AI。</div>';
    const mockRequired = providerStatus.mock_disclosure_required
      ? '<div class="disclosure-note disclosure-warn">需显式披露：mock 供应商已标注。</div>'
      : "";
    return '<div class="disclosure-provider">' + rows + realClaim + mockRequired + "</div>";
  }

  /**
   * Render device/adapter disclosure as an escaped HTML string.
   * MOCK adapters explicitly read "模拟运行器（无真实硬件）" and NEVER claim a
   * connected real device. Real adapters show the honest transport.
   */
  function renderDeviceDisclosure(adapterStatus) {
    const adapter =
      (adapterStatus && adapterStatus.adapter) || adapterStatus || {};
    const isMock = Boolean(adapter.is_mock);
    const transport = adapter.transport || (isMock ? "mock" : "unknown");
    const badge = renderTransportBadge(isMock, transport);

    let statusLine;
    if (isMock) {
      statusLine =
        '<div class="disclosure-note disclosure-warn">模拟运行器（无真实硬件）：当前为软件原型模拟运行器，未连接任何真实显示 / 麦克风 / 扬声器硬件。</div>';
    } else if (adapter.status && adapter.status !== "ready") {
      const missing = Array.isArray(adapter.missing_config)
        ? adapter.missing_config.join(", ")
        : "";
      statusLine =
        '<div class="disclosure-note disclosure-warn">真实适配器未就绪（缺少配置，未伪装成功' +
        (missing ? "：" + escapeHtml(missing) : "") +
        "）。</div>";
    } else {
      statusLine =
        '<div class="disclosure-note">已识别真实适配器，传输方式：' +
        escapeHtml(transport) +
        "。</div>";
    }

    return (
      '<div class="disclosure-device">' +
      "<div class=\"disclosure-row\">" +
      '<div class="disclosure-kind">适配器</div>' +
      '<div class="disclosure-state">' +
      escapeHtml(String(adapter.selected || "unknown")) +
      " " +
      badge +
      "</div>" +
      "</div>" +
      statusLine +
      "</div>"
    );
  }

  /**
   * Small transport badge string. Never claims a connected real device.
   */
  function renderTransportBadge(isMock, transport) {
    const t = isMock ? "mock" : transport || "unknown";
    if (isMock) {
      return '<span class="badge disclosure-mock">transport=mock（无真实硬件）</span>';
    }
    return '<span class="badge disclosure-real">transport=' + escapeHtml(t) + "</span>";
  }

  /**
   * Explicit not-ready note (Decision Rule: "never伪装成功").
   */
  function renderNotReady(isMock, missingConfig) {
    const missing = Array.isArray(missingConfig)
      ? missingConfig.join(", ")
      : String(missingConfig || "");
    if (isMock) {
      return "模拟运行器就绪（无真实硬件）";
    }
    return "缺少配置，未伪装成功" + (missing ? "（" + escapeHtml(missing) + "）" : "");
  }

  var api = {
    escapeHtml: escapeHtml,
    providerKind: providerKind,
    providerStatusBadgeText: providerStatusBadgeText,
    renderProviderDisclosure: renderProviderDisclosure,
    renderDeviceDisclosure: renderDeviceDisclosure,
    renderTransportBadge: renderTransportBadge,
    renderNotReady: renderNotReady,
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    global.DisclosureHelper = api;
  }
})(typeof window !== "undefined" ? window : globalThis);
