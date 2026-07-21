/**
 * SettingsView + MemoryControl -- Stage 6 (sellable) integrated settings (P1-1).
 *
 * A single "设置" entry that aggregates six user-facing sections:
 *   账户与同意 / 记忆控制 / AI 接入状态(honest disclosure) /
 *   设备(honest pairing shell) / 数据与隐私 / 关于·诊断.
 *
 * The existing test-bench panels are NOT removed (P1-1: never delete
 * capability); this is the user-facing view on top of them. The "关于/诊断"
 * section curates technical detail so ordinary users are not overwhelmed.
 *
 * All honest disclosure text comes from DisclosureHelper (shared knowledge #3).
 * The Local badge always reflects offline state (connectionLabel()).
 *
 * DOM-only module (no pure logic to unit-test). UMD: attaches SettingsView +
 * MemoryControl.
 */
(function (global) {
  "use strict";

  // ---- MemoryControl: honest memory row (P0-2 / P1-3) --------------------- //

  function escapeHtml(value) {
    return String(value == null ? "" : value)
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#039;");
  }

  var MemoryControl = {
    /**
     * Build the memory-control row HTML.
     * @param {Object} opts
     *   enabled: bool (state.fullMemory)
     *   retentionMs: number (full-history retention window)
     *   consentActive: bool (full_history consent active)
     */
    renderMemoryRow: function (opts) {
      opts = opts || {};
      var enabled = Boolean(opts.enabled);
      var consentActive = Boolean(opts.consentActive);
      var retentionDays = opts.retentionMs
        ? Math.round(opts.retentionMs / (24 * 60 * 60 * 1000))
        : 30;
      var statusText = enabled
        ? "当前：开（已授权 · 保留 ≤" + retentionDays + " 天）"
        : "当前：关（仅保留摘要与你确认保存的信息）";
      var consentText = consentActive
        ? "同意状态：已授权 full_history"
        : "同意状态：未授权（开启即授权 full_history）";
      var toggleId = "settingsFullMemoryToggle";
      var withdrawHtml = enabled
        ? '<button id="settingsMemoryWithdraw" type="button" class="secondary" aria-label="撤回完整历史同意">撤回授权</button>'
        : "";
      return (
        '<div class="memory-control-row">' +
        '<label class="toggle memory-toggle">' +
        '<input id="' + toggleId + '" type="checkbox" ' + (enabled ? "checked" : "") +
        ' aria-label="完整历史记忆开关">' +
        "<span>完整历史记忆</span></label>" +
        '<p class="memory-status">' + escapeHtml(statusText) + "</p>" +
        '<p class="memory-honest">默认仅保留「摘要记忆」与你确认保存的信息；开启后对话完整历史保留 ≤' +
        retentionDays +
        " 天，可随时导出或删除。</p>" +
        '<p class="memory-consent">' + escapeHtml(consentText) + "</p>" +
        withdrawHtml +
        "</div>"
      );
    },

    onToggle: function (enabled, collaborators) {
      // Delegates to app.js's unified handler (decision #7: reuse, don't fork).
      if (collaborators && typeof collaborators.setFullMemoryEnabled === "function") {
        collaborators.setFullMemoryEnabled(enabled);
      }
    },
  };

  // ---- SettingsView ------------------------------------------------------- //

  function SettingsView(options) {
    options = options || {};
    this.getState = options.getState || null;
    this.consentController = options.consentController || null;
    this.dataControls = options.dataControls || null;
    this.devicePairingView = options.devicePairingView || null;
    this.setFullMemoryEnabled = options.setFullMemoryEnabled || null;
    // Stage7 (P0-2 / P0-4): security orchestration. securityController drives
    // the /security/* endpoints; securityUi (provided by app.js) owns the
    // modals + honest error mapping (decision #1: no silent degradation).
    this.securityController = options.securityController || null;
    this.securityUi = options.securityUi || null;
    this.els = {};
  }

  SettingsView.prototype._state = function () {
    if (this.getState) return this.getState();
    return typeof state !== "undefined" ? state : null;
  };

  SettingsView.prototype.init = function (els) {
    this.els = els || {};
    var self = this;
    if (this.els.closeBtn) {
      this.els.closeBtn.addEventListener("click", function () { self.close(); });
    }
  };

  SettingsView.prototype.open = function () {
    if (this.els.root) {
      this.els.root.hidden = false;
      this.els.root.classList.add("open");
    }
    this.renderAll();
    if (this.els.root) this.els.root.focus();
  };

  SettingsView.prototype.close = function () {
    if (this.els.root) {
      this.els.root.hidden = true;
      this.els.root.classList.remove("open");
    }
  };

  SettingsView.prototype.renderAll = function () {
    var st = this._state() || {};
    var body = this.els.body;
    if (!body) return;
    var localBadge = this.els.localBadge;
    if (localBadge) {
      localBadge.textContent = st.backendOnline
        ? "Local · 已连接 API"
        : st.localDemoMode
        ? "Local 演示（离线）"
        : "Local only（离线）";
    }
    var self = this;
    body.innerHTML =
      this._sectionAccount(st) +
      this._sectionMemory(st) +
      this._sectionAI(st) +
      this._sectionDevice() +
      this._sectionData() +
      this._sectionSecurity(st) +
      this._sectionAbout(st);
    this._wire(body, st);
    // Device + consent refresh from backend.
    if (this.devicePairingView) this.devicePairingView.loadStatus();
    if (st.backendOnline && this.consentController) {
      this.consentController.fetchGate().catch(function () {});
    }
  };

  SettingsView.prototype._sectionAccount = function (st) {
    var policy = st.policy || {};
    var pv = policy.policy_version || "1.0.0";
    var ed = policy.effective_date || "2026-07-20";
    var consents = st.consents || (st.consentController && st.consentController.summary) || null;
    var adultActive = !!(consents && consents.scopes && consents.scopes.adult_opt_in && consents.scopes.adult_opt_in.active);
    var policyActive = !!(consents && consents.scopes && consents.scopes.policy_agreement && consents.scopes.policy_agreement.active);
    return (
      '<section class="settings-section" aria-expanded="true">' +
      '<h3>账户与同意</h3>' +
      '<p class="kv">政策版本 <strong>v' + escapeHtml(pv) + "</strong> · 生效 " + escapeHtml(ed) + "</p>" +
      '<p class="kv">成年确认：' + (adultActive ? "已授权 ✓" : "未授权") +
      ' <button id="settingsWithdrawAdult" type="button" class="secondary" aria-label="撤回成年同意">撤回</button></p>' +
      '<p class="kv">政策同意：' + (policyActive ? "已记录 ✓" : "未记录") + "</p>" +
      "</section>"
    );
  };

  SettingsView.prototype._sectionMemory = function (st) {
    var retentionMs = (st.policy && st.policy.privacy && st.policy.privacy.retention)
      ? st.policy.privacy.retention.full_history_retention_ms
      : 30 * 24 * 60 * 60 * 1000;
    var consentActive = !!(st.consents && st.consents.scopes && st.consents.scopes.full_history && st.consents.scopes.full_history.active);
    return (
      '<section class="settings-section" aria-expanded="true">' +
      "<h3>记忆控制</h3>" +
      MemoryControl.renderMemoryRow({
        enabled: Boolean(st.fullMemory),
        retentionMs: retentionMs,
        consentActive: consentActive,
      }) +
      "</section>"
    );
  };

  SettingsView.prototype._sectionAI = function (st) {
    var disclosure =
      typeof DisclosureHelper !== "undefined"
        ? DisclosureHelper.renderProviderDisclosure(st.providerStatus)
        : '<div class="disclosure-empty">无法读取 AI 接入状态。</div>';
    return (
      '<section class="settings-section" aria-expanded="true">' +
      "<h3>AI 接入状态</h3>" +
      disclosure +
      "</section>"
    );
  };

  SettingsView.prototype._sectionDevice = function () {
    // Two distinct child containers (status vs records) so the honest
    // disclosure and the pairing-record list never overwrite each other.
    return (
      '<section class="settings-section" aria-expanded="true">' +
      "<h3>设备</h3>" +
      '<div id="settingsDeviceMount" class="device-mount">' +
      '<div id="settingsDeviceStatus" class="device-status-box"></div>' +
      '<div id="settingsDeviceRecords" class="device-records"></div>' +
      '<div class="data-controls-row">' +
      '<button id="settingsDevicePair" type="button" aria-label="配对设备">配对</button>' +
      '<button id="settingsDeviceUnpair" type="button" class="secondary" aria-label="解绑设备">解绑</button>' +
      '<button id="settingsDeviceTrust" type="button" class="secondary" aria-label="刷新配对记录">信任</button>' +
      "</div>" +
      "</div>" +
      '<p id="settingsDeviceMessage" class="memory-honest" aria-live="polite"></p>' +
      "</section>"
    );
  };

  SettingsView.prototype._sectionData = function () {
    return (
      '<section class="settings-section" aria-expanded="true">' +
      "<h3>数据与隐私</h3>" +
      '<div class="data-controls-row">' +
      '<button id="settingsExportBtn" type="button" aria-label="导出数据 JSON">导出数据 JSON</button>' +
      '<button id="settingsExportAnonBtn" type="button" class="secondary" aria-label="导出匿名化 JSON">导出（匿名）</button>' +
      '<button id="settingsDeleteBtn" type="button" class="danger" aria-label="删除我的数据">删除我的数据…</button>' +
      "</div>" +
      '<label class="wizard-field">导出口令（可选，导出文件将用口令加密）：' +
      '<input id="settingsExportPassphrase" type="password" autocomplete="off" aria-label="导出口令"></label>' +
      '<p id="settingsDataMessage" class="memory-honest" aria-live="polite"></p>' +
      "</section>"
    );
  };

  // Stage7 (P0-2 / P0-4): data-security section. Renders a live status block
  // (filled by app.securityUi.refreshStatus) and the three security actions:
  // set/change passphrase, rotate key, crypto-erasure. Online-only actions are
  // disabled when offline (they map to backend concepts); crypto-erasure stays
  // enabled because offline it maps to the local device-key destruction.
  SettingsView.prototype._sectionSecurity = function (st) {
    var online = !!(st && st.backendOnline);
    return (
      '<section class="settings-section" aria-expanded="true">' +
      "<h3>数据与隐私 · 安全</h3>" +
      '<div id="settingsSecurityStatus" class="security-status"></div>' +
      '<div class="data-controls-row">' +
      '<button id="settingsSetPassphraseBtn" type="button" aria-label="设置或修改数据口令"' +
      (online ? "" : " disabled") + ">设置 / 修改数据口令</button>" +
      '<button id="settingsRotateKeyBtn" type="button" class="secondary" aria-label="轮换密钥"' +
      (online ? "" : " disabled") + ">轮换密钥</button>" +
      '<button id="settingsEraseBtn" type="button" class="danger" aria-label="加密擦除全部数据">加密擦除（不可恢复）</button>' +
      "</div>" +
      '<p id="settingsSecurityMessage" class="memory-honest" aria-live="polite"></p>' +
      "</section>"
    );
  };

  SettingsView.prototype._sectionAbout = function (st) {
    // Curated, non-overwhelming diagnostics (P1-1: technical detail here).
    var diag = st.diagnostics || {};
    var serverVersion = diag.server_version || "unknown";
    var providers = (st.providerStatus && st.providerStatus.providers) || {};
    var providerLine = ["llm", "asr", "tts"]
      .map(function (k) {
        var it = providers[k] || {};
        return k.toUpperCase() + "=" + (it.selected || "-") + (it.is_mock ? "(mock)" : "");
      })
      .join(" · ");
    return (
      '<details class="settings-section settings-about">' +
      "<summary>关于 / 诊断</summary>" +
      '<p class="kv">服务版本 ' + escapeHtml(serverVersion) + "</p>" +
      '<p class="kv">供应商 ' + escapeHtml(providerLine) + "</p>" +
      '<p class="kv">Local 模式：' + (st.backendOnline ? "后端已连接" : "离线（本地存储）") + "</p>" +
      '<p class="memory-honest">本产品为软件原型：AI 可能为模拟供应商，设备可能为模拟运行器，均已如实标注。</p>' +
      "</details>"
    );
  };

  SettingsView.prototype._wire = function (body, st) {
    var self = this;

    // Memory toggle + withdraw.
    var memToggle = body.querySelector("#settingsFullMemoryToggle");
    if (memToggle) {
      memToggle.addEventListener("change", function () {
        MemoryControl.onToggle(memToggle.checked, self);
        // Re-render this section to reflect consent status.
        self.renderAll();
      });
    }
    var memWithdraw = body.querySelector("#settingsMemoryWithdraw");
    if (memWithdraw) {
      memWithdraw.addEventListener("click", async function () {
        if (self.consentController) {
          try {
            await self.consentController.withdrawFullHistory();
            if (typeof render === "function") render();
          } catch (_err) {}
        }
        self.renderAll();
      });
    }

    // Adult opt-in withdraw -> re-show wizard (decision #5).
    var adultWithdraw = body.querySelector("#settingsWithdrawAdult");
    if (adultWithdraw) {
      adultWithdraw.addEventListener("click", async function () {
        if (self.consentController) {
          try {
            await self.consentController.withdrawAdultOptIn();
          } catch (_err) {}
        }
        self.close();
        if (typeof SetupWizard !== "undefined" && self._wizard) {
          self._wizard.show();
        } else if (typeof window !== "undefined" && window.__showWizard) {
          window.__showWizard();
        }
      });
    }

    // Data controls.
    var exportBtn = body.querySelector("#settingsExportBtn");
    if (exportBtn && this.dataControls) {
      exportBtn.addEventListener("click", function () { self.dataControls.exportData(false); });
    }
    var exportAnonBtn = body.querySelector("#settingsExportAnonBtn");
    if (exportAnonBtn && this.dataControls) {
      exportAnonBtn.addEventListener("click", function () { self.dataControls.exportData(true); });
    }
    var deleteBtn = body.querySelector("#settingsDeleteBtn");
    if (deleteBtn && this.dataControls) {
      deleteBtn.addEventListener("click", function () { self.dataControls.requestDelete(); });
    }
    var dataMsg = body.querySelector("#settingsDataMessage");
    if (dataMsg && this.dataControls) this.dataControls.els.dataMessage = dataMsg;

    // Device mount: distinct status + records containers (see _sectionDevice).
    var deviceMount = body.querySelector("#settingsDeviceMount");
    var deviceMsg = body.querySelector("#settingsDeviceMessage");
    if (this.devicePairingView) {
      this.devicePairingView.els = {
        status: body.querySelector("#settingsDeviceStatus"),
        records: body.querySelector("#settingsDeviceRecords"),
        message: deviceMsg,
        pairBtn: body.querySelector("#settingsDevicePair"),
        unpairBtn: body.querySelector("#settingsDeviceUnpair"),
        trustBtn: body.querySelector("#settingsDeviceTrust"),
      };
      this.devicePairingView.init(this.devicePairingView.els);
    }

    // Stage7 (P0-2 / P0-4): security actions delegated to app.securityUi,
    // which owns the modals + honest error mapping. The status block is
    // populated by securityUi.refreshStatus() on each open.
    if (self.securityUi) {
      var secSet = body.querySelector("#settingsSetPassphraseBtn");
      if (secSet) {
        secSet.addEventListener("click", function () {
          if (self.securityUi.openPassphraseModal) self.securityUi.openPassphraseModal();
        });
      }
      var secRot = body.querySelector("#settingsRotateKeyBtn");
      if (secRot) {
        secRot.addEventListener("click", function () {
          if (self.securityUi.rotateKey) self.securityUi.rotateKey();
        });
      }
      var secErase = body.querySelector("#settingsEraseBtn");
      if (secErase) {
        secErase.addEventListener("click", function () {
          if (self.securityUi.openEraseModal) self.securityUi.openEraseModal();
        });
      }
      if (self.securityUi.refreshStatus) self.securityUi.refreshStatus();
    }
  };

  var api = { SettingsView: SettingsView, MemoryControl: MemoryControl };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    global.SettingsView = SettingsView;
    global.MemoryControl = MemoryControl;
  }
})(typeof window !== "undefined" ? window : globalThis);
