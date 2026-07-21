/**
 * LocalStateStore -- Stage 6 (sellable) offline data boundary.
 *
 * When the backend is unreachable (Local 演示模式), data-control operations
 * (export / delete / memory / pairing) must NOT impersonate a real service and
 * must NOT silently lose data. They are routed to this store, which mirrors the
 * backend `state.json` relevant fields in `localStorage` under the single key
 * `companion.local.v1` (decision #8 / shared knowledge #2).
 *
 * The online path NEVER writes this key (routing is decided by app.js via
 * `state.backendOnline`). Online state always goes to the backend endpoints.
 *
 * Storage is resolved at call time so this module is usable under Node (no
 * `localStorage` there): an in-memory Map fallback is used for unit tests.
 *
 * UMD: attaches `LocalStateStore` to `window`; sets `module.exports` under Node
 * so `get/set/clearAll/exportAll` are unit-testable with no DOM.
 */
(function (global) {
  "use strict";

  var STORAGE_KEY = "companion.local.v1";

  // Fields mirrored from the backend state (shared knowledge #2). Only these are
  // ever read/written here; pairing records and the consent ledger are kept
  // separately and preserved across clearAll() (decision #1).
  var MIRRORED_FIELDS = [
    "summaryMemory",
    "fullHistory",
    "fullHistoryEnabled",
    "nickname",
    "persona",
    "consents",
    "deviceTrust",
    "policyVersion",
  ];

  function createMemoryStorage() {
    var map = new Map();
    return {
      getItem: function (k) {
        return map.has(k) ? map.get(k) : null;
      },
      setItem: function (k, v) {
        map.set(k, String(v));
      },
      removeItem: function (k) {
        map.delete(k);
      },
    };
  }

  var memoryStorage = null;
  function getStorage() {
    if (typeof globalThis !== "undefined" && globalThis.localStorage) {
      return globalThis.localStorage;
    }
    if (!memoryStorage) memoryStorage = createMemoryStorage();
    return memoryStorage;
  }

  function defaultData() {
    return {
      summaryMemory: [],
      fullHistory: [],
      fullHistoryEnabled: false,
      nickname: "主人",
      persona: "friend",
      consents: { policy_version: "", scopes: {} },
      deviceTrust: { paired_devices: [] },
      policyVersion: "",
    };
  }

  function LocalStateStore(options) {
    options = options || {};
    this.key = options.key || STORAGE_KEY;
    // Allow injecting a custom storage (tests); otherwise resolve at runtime.
    this._storage = options.storage || null;
  }

  LocalStateStore.prototype._store = function () {
    return this._storage || getStorage();
  };

  LocalStateStore.prototype.read = function () {
    var raw;
    try {
      raw = this._store().getItem(this.key);
    } catch (_err) {
      raw = null;
    }
    if (!raw) return defaultData();
    try {
      var parsed = JSON.parse(raw);
      if (parsed && typeof parsed === "object") {
        var base = defaultData();
        for (var i = 0; i < MIRRORED_FIELDS.length; i++) {
          var f = MIRRORED_FIELDS[i];
          if (f in parsed) base[f] = parsed[f];
        }
        return base;
      }
    } catch (_err) {
      // Corrupt payload: fall back to a clean default (no silent recovery of
      // possibly-tampered data).
    }
    return defaultData();
  };

  LocalStateStore.prototype.write = function (data) {
    this._store().setItem(this.key, JSON.stringify(data));
  };

  LocalStateStore.prototype.get = function (field) {
    var data = this.read();
    return data[field];
  };

  LocalStateStore.prototype.set = function (field, value) {
    var data = this.read();
    data[field] = value;
    this.write(data);
    return value;
  };

  /**
   * Clear conversation memory only (decision #1): summary + full history.
   * Mirrors the online `DELETE /memory/full-history` extension. Pairing records
   * (`deviceTrust`) and the consent ledger summary (`consents`) are preserved --
   * the ledger is append-only and must never be physically deleted.
   */
  LocalStateStore.prototype.clearAll = function () {
    var data = this.read();
    data.summaryMemory = [];
    data.fullHistory = [];
    data.fullHistoryEnabled = false;
    this.write(data);
  };

  /**
   * Build an export isomorphic to the backend `memory.export.v1` shape so the
   * same download path works online and offline.
   */
  LocalStateStore.prototype.exportAll = function () {
    var data = this.read();
    return {
      schema_version: "memory.export.v1",
      exported_at: new Date().toISOString(),
      anonymized: false,
      summaryMemory: data.summaryMemory || [],
      fullHistory: data.fullHistory || [],
    };
  };

  LocalStateStore.STORAGE_KEY = STORAGE_KEY;
  LocalStateStore.MIRRORED_FIELDS = MIRRORED_FIELDS;

  var api = {
    LocalStateStore: LocalStateStore,
    STORAGE_KEY: STORAGE_KEY,
    createMemoryStorage: createMemoryStorage,
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    global.LocalStateStore = LocalStateStore;
  }
})(typeof window !== "undefined" ? window : globalThis);
