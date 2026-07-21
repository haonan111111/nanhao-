/**
 * DataControls -- Stage 6 (sellable) export / delete user controls (P0-3, P1-2).
 *
 * Online path (backend reachable): wires the existing endpoints
 *   - export: GET /memory/export[?anonymize=true] -> Blob download
 *   - delete: DELETE /memory/full-history  (server also clears summaryMemory)
 * Offline path (Local 演示, decision #8): routes to `LocalStateStore`
 *   (localStorage `companion.local.v1`) for the same operations, never
 *   impersonating a real service.
 *
 * Deletion is the conversation-memory scope ONLY (decision #1): summary +
 * full history. Device pairing records and the consent ledger are preserved
 * (the ledger is append-only).
 *
 * Pure exports (no DOM/fetch): `formatExportTimestamp`, `exportFileName`,
 * `DELETE_SCOPES` -- unit-tested under Node.
 */
(function (global) {
  "use strict";

  var EXPORT_CONFIRM_WORD = "删除";

  // Deletion scope (decision #1 / shared knowledge #8). Conversation memory
  // only; pairing + consent ledger are intentionally excluded.
  var DELETE_SCOPES = {
    summary: true,
    fullHistory: true,
    devicePairing: false,
    consentLedger: false,
  };

  function pad2(n) {
    return String(n).padStart(2, "0");
  }

  /** UTC timestamp `YYYYMMDDTHHMMSSZ` for the export filename. */
  function formatExportTimestamp(date) {
    var d = date instanceof Date ? date : new Date();
    return (
      d.getUTCFullYear() +
      pad2(d.getUTCMonth() + 1) +
      pad2(d.getUTCDate()) +
      "T" +
      pad2(d.getUTCHours()) +
      pad2(d.getUTCMinutes()) +
      pad2(d.getUTCSeconds()) +
      "Z"
    );
  }

  /** Filename `companion-data-export-<ts>.json` (decision #2). */
  function exportFileName(ts) {
    var stamp = ts || formatExportTimestamp(new Date());
    return "companion-data-export-" + stamp + ".json";
  }

  function DataControls(options) {
    options = options || {};
    this.apiFetch = options.apiFetch || null;
    this.getState = options.getState || null;
    this.localStore = options.localStore || null;
    this.els = {};
  }

  DataControls.prototype._fetch = function () {
    return this.apiFetch || (typeof apiFetch !== "undefined" ? apiFetch : null);
  };

  DataControls.prototype._state = function () {
    if (this.getState) return this.getState();
    return typeof state !== "undefined" ? state : null;
  };

  DataControls.prototype._store = function () {
    return (
      this.localStore ||
      (typeof LocalStateStore !== "undefined" ? new LocalStateStore() : null)
    );
  };

  // Stage7 (P1-2): resolve the export-passphrase input. The settings input
  // (#settingsExportPassphrase) only exists after the settings panel is opened,
  // so we query the DOM at call time and fall back to any cached element.
  DataControls.prototype._exportPassphraseInput = function () {
    if (this.els.exportPassphraseInput) return this.els.exportPassphraseInput;
    if (typeof document !== "undefined") {
      return document.querySelector("#settingsExportPassphrase");
    }
    return null;
  };

  /** Cache DOM elements + bind the delete-confirm modal. Call after DOM ready. */
  DataControls.prototype.init = function (els) {
    this.els = els || {};
    var self = this;
    if (this.els.exportBtn) {
      this.els.exportBtn.addEventListener("click", function () {
        self.exportData(false);
      });
    }
    if (this.els.exportAnonBtn) {
      this.els.exportAnonBtn.addEventListener("click", function () {
        self.exportData(true);
      });
    }
    if (this.els.deleteBtn) {
      this.els.deleteBtn.addEventListener("click", function () {
        self.requestDelete();
      });
    }
    if (this.els.deleteConfirmBtn) {
      this.els.deleteConfirmBtn.addEventListener("click", function () {
        var text = self.els.deleteConfirmInput
          ? self.els.deleteConfirmInput.value
          : "";
        self.confirmDelete(text);
      });
    }
    if (this.els.deleteCancelBtn) {
      this.els.deleteCancelBtn.addEventListener("click", function () {
        self.closeDeleteModal();
      });
    }
    if (this.els.deleteExportBtn && this.els.deleteModal) {
      this.els.deleteExportBtn.addEventListener("click", function () {
        var radio = self.els.deleteModal.querySelector('input[name="deleteExport"]:checked');
        var anon = radio ? radio.value === "anon" : false;
        self.exportData(anon);
      });
    }
    // Stage7 (P1-2): optional passphrase for the offline export (set
    // by the settings UI when present).
    if (this.els.exportPassphrase) {
      this.els.exportPassphraseInput = this.els.exportPassphrase;
    }
    if (this.els.deleteConfirmInput) {
      // Keep the confirm button disabled until the exact word is typed.
      this.els.deleteConfirmInput.addEventListener("input", function () {
        var ok = self.els.deleteConfirmInput.value.trim() === EXPORT_CONFIRM_WORD;
        if (self.els.deleteConfirmBtn) self.els.deleteConfirmBtn.disabled = !ok;
      });
    }
  };

  /** Export the user's data and trigger a browser download. */
  DataControls.prototype.exportData = async function (anonymize) {
    var st = this._state();
    var online = st ? st.backendOnline : false;
    var payload;
    if (online) {
      var fetch = this._fetch();
      if (!fetch) return;
      // Stage7 (P0-5 / P1-2): optional passphrase for the online
      // export is forwarded as a query param when provided.
      var qs = anonymize ? "?anonymize=true" : "";
      var pwEl = this._exportPassphraseInput();
      var pw = pwEl && pwEl.value ? pwEl.value : null;
      if (pw && qs.indexOf("?") === -1) qs += "?"; else if (pw) qs += "&";
      if (pw) qs += "passphrase=" + encodeURIComponent(pw);
      try {
        payload = await fetch("/memory/export" + qs);
      } catch (_err) {
        // Honest degradation: surface the failure, do not fabricate a file.
        if (this.els.dataMessage) {
          this.els.dataMessage.textContent = "导出失败：后端不可达，请稍后再试。";
        }
        return;
      }
    } else {
      var store = this._store();
      if (!store) return;
      payload = await store.exportAll();
      if (anonymize) payload = anonymizeExport(payload);
      // Stage7 (P1-2 offline): optional passphrase-wrapped export.
      var offPw = this._exportPassphraseInput();
      var offPwVal = offPw && offPw.value ? offPw.value : null;
      if (
        offPwVal &&
        typeof FrontendCrypto !== "undefined" &&
        FrontendCrypto.wrapExport
      ) {
        try {
          var wrapped = await FrontendCrypto.wrapExport(payload, offPwVal);
          wrapped.encrypted = true;
          wrapped.schema_version = payload.schema_version || "memory.export.v1";
          wrapped.exported_at = payload.exported_at;
          payload = wrapped;
        } catch (_e) {
          // Leave the plaintext-ish export on wrap failure (honest, no fake).
        }
      }
    }
    this.triggerDownload(exportFileName(), JSON.stringify(payload, null, 2));
    if (this.els.dataMessage) {
      var note = "已导出" + (anonymize ? "（匿名化）" : "") + "数据：" + exportFileName();
      if (payload && payload.encrypted) note += "（口令加密）";
      this.els.dataMessage.textContent = note;
    }
  };

  function anonymizeExport(payload) {
    // Minimal local anonymization for the offline path: replace summary strings
    // and full-history user text with a stable token, drop nickname-like fields.
    // The online path relies on the backend MemoryExporter for this.
    var out = {
      schema_version: payload.schema_version || "memory.export.v1",
      exported_at: payload.exported_at || new Date().toISOString(),
      anonymized: true,
      summaryMemory: (payload.summaryMemory || []).map(function (s) {
        return typeof s === "string" ? "anon:" + hashToken(s) : s;
      }),
      fullHistory: (payload.fullHistory || []).map(function (e) {
        if (!e || typeof e !== "object") return e;
        var c = {};
        for (var k in e) if (Object.prototype.hasOwnProperty.call(e, k)) c[k] = e[k];
        if (typeof c.user === "string") c.user = "anon:" + hashToken(c.user);
        delete c.nickname;
        return c;
      }),
    };
    return out;
  }

  function hashToken(text) {
    var h = 0;
    for (var i = 0; i < text.length; i++) {
      h = (h * 31 + text.charCodeAt(i)) >>> 0;
    }
    return h.toString(16);
  }

  DataControls.prototype.triggerDownload = function (filename, content) {
    if (typeof document === "undefined" || typeof Blob === "undefined") return;
    var blob = new Blob([content], { type: "application/json; charset=utf-8" });
    var url = URL.createObjectURL(blob);
    var a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    setTimeout(function () {
      URL.revokeObjectURL(url);
    }, 1000);
  };

  /** Open the delete-confirm modal and reset its inputs. */
  DataControls.prototype.requestDelete = function () {
    if (this.els.deleteModal) this.els.deleteModal.classList.add("open");
    if (this.els.deleteConfirmInput) {
      this.els.deleteConfirmInput.value = "";
      if (this.els.deleteConfirmBtn) this.els.deleteConfirmBtn.disabled = true;
    }
    if (this.els.dataMessage) this.els.dataMessage.textContent = "";
  };

  DataControls.prototype.closeDeleteModal = function () {
    if (this.els.deleteModal) this.els.deleteModal.classList.remove("open");
  };

  /**
   * Confirm the deletion. The exact word "删除" is required (input is also
   * gated in the UI). Routes online/offline per backend reachability.
   */
  DataControls.prototype.confirmDelete = async function (confirmText) {
    if (String(confirmText || "").trim() !== EXPORT_CONFIRM_WORD) {
      if (this.els.dataMessage) {
        this.els.dataMessage.textContent = '请输入「删除」以确认。';
      }
      return;
    }
    var st = this._state();
    var online = st ? st.backendOnline : false;
    var ok = false;
    if (online) {
      var fetch = this._fetch();
      if (!fetch) return;
      try {
        await fetch("/memory/full-history", { method: "DELETE" });
        ok = true;
      } catch (_err) {
        if (this.els.dataMessage) {
          this.els.dataMessage.textContent = "删除失败：后端不可达，请稍后再试。";
        }
        return;
      }
    } else {
      var store = this._store();
      if (!store) return;
      // Stage7 (P0-4 offline 等效): crypto-erase the local mirror
      // -- destroy the device key (existing ciphertext unrecoverable)
      // and drop the data blob. No shadow copy is retained.
      await store.eraseLocal();
      ok = true;
    }
    this.closeDeleteModal();
    if (ok && this.els.dataMessage) {
      this.els.dataMessage.textContent = "已删除对话记忆（摘要 + 完整历史）。此操作不可恢复。";
    }
  };

  var api = {
    DataControls: DataControls,
    formatExportTimestamp: formatExportTimestamp,
    exportFileName: exportFileName,
    DELETE_SCOPES: DELETE_SCOPES,
    EXPORT_CONFIRM_WORD: EXPORT_CONFIRM_WORD,
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    global.DataControls = DataControls;
    global.formatExportTimestamp = formatExportTimestamp;
    global.exportFileName = exportFileName;
    global.DELETE_SCOPES = DELETE_SCOPES;
  }
})(typeof window !== "undefined" ? window : globalThis);
