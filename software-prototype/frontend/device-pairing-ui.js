/**
 * DevicePairingView -- Stage 6 (sellable) honest device-pairing shell (P0-5).
 *
 * Reads the single source of truth `GET /device/adapter/status` and
 * `GET /device/trust`; wires the existing `/device/pair*`, `/device/unpair`
 * endpoints. Per decision #4 it NEVER claims a connected real device: under
 * `is_mock` it explicitly reads "模拟运行器（无真实硬件）" via DisclosureHelper,
 * and the "已连接真实设备" copy is never produced. No silent degradation.
 *
 * DOM-only module. UMD: attaches `DevicePairingView`.
 */
(function (global) {
  "use strict";

  var DEFAULT_DEVICE_ID = "prototype-device";

  function DevicePairingView(options) {
    options = options || {};
    this.apiFetch = options.apiFetch || null;
    this.getState = options.getState || null;
    this.deviceId = options.deviceId || DEFAULT_DEVICE_ID;
    this.els = {};
  }

  DevicePairingView.prototype._fetch = function () {
    return this.apiFetch || (typeof apiFetch !== "undefined" ? apiFetch : null);
  };

  DevicePairingView.prototype._state = function () {
    if (this.getState) return this.getState();
    return typeof state !== "undefined" ? state : null;
  };

  DevicePairingView.prototype.init = function (els) {
    this.els = els || {};
    var self = this;
    if (this.els.pairBtn) {
      this.els.pairBtn.addEventListener("click", function () { self.pair(); });
    }
    if (this.els.unpairBtn) {
      this.els.unpairBtn.addEventListener("click", function () { self.unpair(); });
    }
    if (this.els.trustBtn) {
      // "信任" refreshes the trusted/paired record list (honest, no new API).
      this.els.trustBtn.addEventListener("click", function () { self.renderRecords(); });
    }
  };

  DevicePairingView.prototype.loadStatus = async function () {
    var st = this._state();
    if (st) st.deviceTrust = st.deviceTrust || null;
    var fetch = this._fetch();
    if (!fetch) return;
    try {
      var adapterStatus = await fetch("/device/adapter/status");
      this.renderStatus(adapterStatus);
      await this.renderRecords();
    } catch (_err) {
      this.renderStatusError();
    }
  };

  DevicePairingView.prototype.renderStatus = function (adapterStatus) {
    if (!this.els.status) return;
    if (typeof DisclosureHelper !== "undefined") {
      this.els.status.innerHTML = DisclosureHelper.renderDeviceDisclosure(adapterStatus);
    } else {
      var adapter = (adapterStatus && adapterStatus.adapter) || {};
      this.els.status.textContent = "适配器：" + (adapter.selected || "unknown") +
        (adapter.is_mock ? "（模拟运行器，无真实硬件）" : "");
    }
  };

  DevicePairingView.prototype.renderStatusError = function () {
    if (this.els.status) {
      this.els.status.innerHTML =
        '<div class="disclosure-note disclosure-warn">无法读取设备适配器状态（后端不可达）。</div>';
    }
  };

  DevicePairingView.prototype.renderRecords = async function () {
    var fetch = this._fetch();
    if (!this.els.records) return;
    if (!fetch) {
      this.els.records.innerHTML = "<li>离线：无设备配对记录。</li>";
      return;
    }
    try {
      var trust = await fetch("/device/trust");
      var devices = (trust && trust.paired_devices) || [];
      var st = this._state();
      if (st) st.deviceTrust = trust;
      if (!devices.length) {
        this.els.records.innerHTML = "<li>配对记录：无</li>";
        return;
      }
      this.els.records.innerHTML = devices
        .map(function (d) {
          return (
            "<li>设备 " +
            escapeHtml(d.device_id || "?") +
            "，配对于 " +
            escapeHtml(d.paired_at || "未知") +
            "</li>"
          );
        })
        .join("");
    } catch (_err) {
      this.els.records.innerHTML = "<li>无法读取配对记录。</li>";
    }
  };

  DevicePairingView.prototype.pair = async function () {
    var fetch = this._fetch();
    if (!fetch) return;
    if (this.els.message) this.els.message.textContent = "正在发起配对…";
    try {
      var issued = await fetch("/device/pair", {
        method: "POST",
        body: JSON.stringify({ device_id: this.deviceId }),
      });
      var token = issued && issued.pairing_token;
      if (!token) {
        if (this.els.message) this.els.message.textContent = "配对发起失败：未返回令牌。";
        return;
      }
      var confirmed = await fetch("/device/pair/confirm", {
        method: "POST",
        body: JSON.stringify({ device_id: this.deviceId, token: token }),
      });
      var paired = confirmed && confirmed.paired === true;
      // Honest result: do NOT claim a real device. The adapter status governs
      // how this is surfaced (mock -> "模拟配对成功，无真实硬件").
      if (paired) {
        if (this.els.message) this.els.message.textContent = "配对已提交。";
        await this.loadStatus();
      } else {
        if (this.els.message) this.els.message.textContent = "配对确认未完成。";
      }
    } catch (_err) {
      if (this.els.message) this.els.message.textContent = "配对失败：后端不可达或令牌无效。";
    }
  };

  DevicePairingView.prototype.unpair = async function () {
    var fetch = this._fetch();
    if (!fetch) return;
    try {
      await fetch("/device/unpair", {
        method: "POST",
        body: JSON.stringify({ device_id: this.deviceId }),
      });
      if (this.els.message) this.els.message.textContent = "已解绑（配对记录按 append-only 保留）。";
      await this.loadStatus();
    } catch (_err) {
      if (this.els.message) this.els.message.textContent = "解绑失败。";
    }
  };

  function escapeHtml(value) {
    return String(value == null ? "" : value)
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#039;");
  }

  if (typeof module !== "undefined" && module.exports) {
    module.exports = { DevicePairingView: DevicePairingView };
  } else {
    global.DevicePairingView = DevicePairingView;
  }
})(typeof window !== "undefined" ? window : globalThis);
