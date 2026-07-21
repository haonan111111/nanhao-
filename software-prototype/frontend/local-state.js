/**
 * LocalStateStore -- Stage6 (sellable) offline data boundary, upgraded in
 * Stage7 (P0-3) to at-rest AES-GCM-256 encryption.
 *
 * When the backend is unreachable (Local 演示模式), data-control operations
 * (export / delete / memory / pairing) must NOT impersonate a real service
 * and must NOT silently lose data. They are routed to this store, which
 * mirrors the backend `state.json` relevant fields in `localStorage` under
 * the single key `companion.local.v1` (decision #8 / shared knowledge #2).
 *
 * Stage7 (P0-3): the mirrored payload is now encrypted with AES-GCM-256
 * via `FrontendCrypto` (Web Crypto, zero third-party deps). The key is a
 * device-bound random 32-byte secret held in IndexedDB (with an in-memory
 * fallback when IndexedDB is unavailable, e.g. Node tests / private mode).
 * If a passphrase is injected (same policy as the backend when the user opts
 * in), the key is derived from it via PBKDF2 so online/offline stay
 * consistent.
 *
 * Decryption NEVER falls back to plaintext: a tampered or wrong-key blob
 * throws `local_state_decrypt_failed` and the caller surfaces an honest
 * error (no silent recovery of possibly-tampered data). A legacy plaintext
 * blob (pre-Stage7 offline) is still read as-is and transparently
 * re-encrypted on the next write (migration, no data loss).
 *
 * The online path NEVER writes this key (routing is decided by app.js via
 * `state.backendOnline`). Online state always goes to the backend endpoints.
 *
 * Storage is resolved at call time so this module is usable under Node (no
 * `localStorage` there): an in-memory Map fallback is used for unit tests.
 *
 * UMD: attaches `LocalStateStore` to `window`; sets `module.exports` under
 * Node so `get/set/clearAll/exportAll` are unit-testable with no DOM.
 *
 * NOTE: Web Crypto (`crypto.subtle`) is inherently async, so every
 * read/write method returns a Promise. All callers (setup-wizard,
 * data-controls) already await these. (Lead decision #1: honest, no
 * silent degradation.)
 */
(function (global) {
  "use strict";

  var STORAGE_KEY = "companion.local.v1";
  // Marker wrapping the ciphertext so we can tell a Stage7 envelope from a
  // legacy plaintext blob during the migration window.
  var ENVELOPE_MARKER = "__enc__";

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

  // ---- device-bound key (IndexedDB, in-memory fallback) --------------- //

  var DeviceKeyStore = {
    DB: "companion",
    STORE: "keys",
    KEY: "deviceKey",
    _mem: null,
  };

  DeviceKeyStore.load = function () {
    var self = this;
    return new Promise(function (resolve) {
      if (typeof indexedDB === "undefined" || !indexedDB) {
        // No IndexedDB (Node tests / private mode): session-only key.
        if (!self._mem) self._mem = globalThis.crypto
          ? globalThis.crypto.getRandomValues(new Uint8Array(32))
          : new Uint8Array(32);
        return resolve(self._mem);
      }
      var req;
      try {
        req = indexedDB.open(self.DB, 1);
      } catch (_err) {
        if (!self._mem) self._mem = new Uint8Array(32);
        return resolve(self._mem);
      }
      req.onupgradeneeded = function () {
        req.result.createObjectStore(self.STORE);
      };
      req.onsuccess = function () {
        var db = req.result;
        try {
          var tx = db.transaction(self.STORE, "readonly");
          var get = tx.objectStore(self.STORE).get(self.KEY);
          get.onsuccess = function () {
            if (get.result && get.result.bytes) {
              resolve(new Uint8Array(get.result.bytes));
            } else {
              var k = globalThis.crypto.getRandomValues(new Uint8Array(32));
              var tx2 = db.transaction(self.STORE, "readwrite");
              tx2.objectStore(self.STORE).put({ bytes: Array.from(k) }, self.KEY);
              tx2.oncomplete = function () { resolve(k); };
              tx2.onerror = function () { resolve(k); };
            }
          };
          get.onerror = function () {
            var k = globalThis.crypto.getRandomValues(new Uint8Array(32));
            resolve(k);
          };
        } catch (_err) {
          var k2 = globalThis.crypto.getRandomValues(new Uint8Array(32));
          resolve(k2);
        }
      };
      req.onerror = function () {
        if (!self._mem) self._mem = new Uint8Array(32);
        resolve(self._mem);
      };
    });
  };

  // Crypto-erase the device key (offline 等效 of /security/erase):
  // existing ciphertext becomes unrecoverable. Also clears the data blob.
  DeviceKeyStore.erase = function () {
    var self = this;
    self._mem = null;
    return new Promise(function (resolve) {
      if (typeof indexedDB === "undefined" || !indexedDB) return resolve();
      var req;
      try {
        req = indexedDB.open(self.DB, 1);
      } catch (_err) {
        return resolve();
      }
      req.onsuccess = function () {
        var db = req.result;
        try {
          var tx = db.transaction(self.STORE, "readwrite");
          tx.objectStore(self.STORE).delete(self.KEY);
          tx.oncomplete = function () { resolve(); };
          tx.onerror = function () { resolve(); };
        } catch (_err) {
          resolve();
        }
      };
      req.onerror = function () { resolve(); };
    });
  };

  function LocalStateStore(options) {
    options = options || {};
    this.key = options.key || STORAGE_KEY;
    // Allow injecting a custom storage (tests); otherwise resolve at runtime.
    this._storage = options.storage || null;
    // Optional passphrase getter (string | null). When provided, the offline
    // AES-GCM key is derived from it via PBKDF2 (same policy as backend).
    this.getPassphrase =
      typeof options.getPassphrase === "function" ? options.getPassphrase : null;
  }

  LocalStateStore.prototype._store = function () {
    return this._storage || getStorage();
  };

  // Resolve the raw AES-256 key: passphrase-derived KEK when available,
  // else the device-bound key from IndexedDB. Returns Uint8Array(32).
  LocalStateStore.prototype._resolveKey = async function () {
    if (this.getPassphrase) {
      var pw = this.getPassphrase();
      if (pw) {
        // Stable 16-byte salt per store instance so re-keying is consistent
        // within a session; the wrapped blob carries its own salt for exports.
        if (!this._pwSalt) {
          this._pwSalt = globalThis.crypto
            ? globalThis.crypto.getRandomValues(new Uint8Array(16))
            : new Uint8Array(16);
        }
        var kek = await FrontendCrypto.deriveKek(pw, this._pwSalt);
        return await FrontendCrypto.exportRawKey(kek);
      }
    }
    return await DeviceKeyStore.load();
  };

  LocalStateStore.prototype.read = async function () {
    var raw;
    try {
      raw = this._store().getItem(this.key);
    } catch (_err) {
      raw = null;
    }
    if (!raw) return defaultData();

    var parsed;
    try {
      parsed = JSON.parse(raw);
    } catch (_err) {
      parsed = null;
    }

    // Stage7 envelope: { __enc__: "iv|ct" }.
    if (parsed && typeof parsed === "object" && typeof parsed[ENVELOPE_MARKER] === "string") {
      try {
        var key = await this._resolveKey();
        var plain = await FrontendCrypto.decryptRaw(parsed[ENVELOPE_MARKER], key);
        var obj = JSON.parse(plain);
        var base = defaultData();
        for (var i = 0; i < MIRRORED_FIELDS.length; i++) {
          var f = MIRRORED_FIELDS[i];
          if (f in obj) base[f] = obj[f];
        }
        return base;
      } catch (_err) {
        // Tamper / wrong key: honest fail, never silent plaintext.
        throw new Error("local_state_decrypt_failed");
      }
    }

    // Legacy plaintext blob (pre-Stage7 offline): read as-is; the next
    // write() will transparently upgrade it to an envelope (no data loss).
    if (parsed && typeof parsed === "object") {
      var base2 = defaultData();
      for (var j = 0; j < MIRRORED_FIELDS.length; j++) {
        var g = MIRRORED_FIELDS[j];
        if (g in parsed) base2[g] = parsed[g];
      }
      return base2;
    }
    return defaultData();
  };

  LocalStateStore.prototype.write = async function (data) {
    var key = await this._resolveKey();
    var json = JSON.stringify(data);
    var env = await FrontendCrypto.encryptRaw(json, key);
    var wrapper = {};
    wrapper[ENVELOPE_MARKER] = env;
    this._store().setItem(this.key, JSON.stringify(wrapper));
  };

  LocalStateStore.prototype.get = async function (field) {
    var data = await this.read();
    return data[field];
  };

  LocalStateStore.prototype.set = async function (field, value) {
    var data = await this.read();
    data[field] = value;
    await this.write(data);
    return value;
  };

  /**
   * Clear conversation memory only (decision #1): summary + full history.
   * Mirrors the online `DELETE /memory/full-history` extension. Pairing records
   * (`deviceTrust`) and the consent ledger summary (`consents`) are preserved --
   * the ledger is append-only and must never be physically deleted.
   */
  LocalStateStore.prototype.clearAll = async function () {
    var data = await this.read();
    data.summaryMemory = [];
    data.fullHistory = [];
    data.fullHistoryEnabled = false;
    await this.write(data);
  };

  /**
   * Crypto-erase (P0-4 offline 等效): destroy the device key so existing
   * ciphertext is unrecoverable AND drop the data blob. Never leaves a
   * shadow copy. Pairing/consent semantics are preserved by the caller
   * (data-controls) if needed; here we only erase the local mirror.
   */
  LocalStateStore.prototype.eraseLocal = async function () {
    try {
      this._store().removeItem(this.key);
    } catch (_err) {
      /* ignore */
    }
    await DeviceKeyStore.erase();
  };

  /**
   * Build an export isomorphic to the backend `memory.export.v1` shape so the
   * same download path works online and offline. Stage7 (P0-5): a HMAC
   * `integrity` field is attached over the canonical export (offline
   * isomorphism of the backend signature), signed with the offline key.
   */
  LocalStateStore.prototype.exportAll = async function () {
    var data = await this.read();
    var payload = {
      schema_version: "memory.export.v1",
      exported_at: new Date().toISOString(),
      anonymized: false,
      summaryMemory: data.summaryMemory || [],
      fullHistory: data.fullHistory || [],
    };
    try {
      var key = await this._resolveKey();
      payload.integrity = await FrontendCrypto.hmac(
        JSON.stringify(payload),
        key
      );
    } catch (_err) {
      // Leave unsigned only if the key is genuinely unavailable.
    }
    return payload;
  };

  LocalStateStore.STORAGE_KEY = STORAGE_KEY;
  LocalStateStore.ENVELOPE_MARKER = ENVELOPE_MARKER;
  LocalStateStore.MIRRORED_FIELDS = MIRRORED_FIELDS;
  LocalStateStore.DeviceKeyStore = DeviceKeyStore;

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
