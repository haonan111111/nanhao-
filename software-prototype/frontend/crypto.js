/**
 * FrontendCrypto -- Stage7 (sellable) browser-native crypto (P0-3 / P0-5).
 *
 * Uses the Web Crypto API (`crypto.subtle`, a native browser capability and
 * therefore NOT a third-party dependency) for:
 *   - AES-GCM-256 authenticated encryption of `companion.local.v1`,
 *   - PBKDF2-HMAC-SHA256 key derivation (SAME parameters as the backend:
 *     200000 iterations, SHA-256, 32-byte output, 16-byte salt),
 *   - HMAC-SHA256 integrity (offline isomorphism of the backend export
 *     `integrity` field),
 *   - `wrapExport` / `unwrapExport` for optional passphrase-encrypted
 *     offline exports.
 *
 * Zero third-party dependencies (Lead decision #1). Works under Node 20+
 * (`globalThis.crypto.webcrypto`) for `node --test` with no DOM.
 *
 * HONEST DISCLOSURE: this is real AES-GCM (strong, standard), unlike the
 * backend's self-implemented stdlib-AEAD (which is intentionally weaker and
 * only for at-rest local data). The two envelopes are NOT byte-compatible;
 * an offline export is only decryptable by `unwrapExport` with the same
 * passphrase. That is acceptable because offline and online exports are
 * separate flows in this prototype.
 *
 * UMD: attaches `FrontendCrypto` to `window`; sets `module.exports`
 * under Node so `crypto.test.mjs` (via createRequire) can unit-test it.
 */
(function (global) {
  "use strict";

  // ---- cross-environment primitives ------------------------------------- //

  function getCrypto() {
    var c =
      (typeof globalThis !== "undefined" && globalThis.crypto) ||
      (typeof window !== "undefined" ? window.crypto : null) ||
      (typeof require !== "undefined" ? safeRequireWebcrypto() : null);
    if (!c || !c.subtle) throw new Error("webcrypto_unavailable");
    return c;
  }

  function safeRequireWebcrypto() {
    try {
      // Node: crypto.webcrypto exposes the same SubtleCrypto surface.
      // eslint-disable-next-line no-undef
      var nodeCrypto = require("crypto").webcrypto;
      return nodeCrypto && nodeCrypto.subtle ? nodeCrypto : null;
    } catch (_err) {
      return null;
    }
  }

  function getSubtle() {
    return getCrypto().subtle;
  }

  function randomBytes(n) {
    return getCrypto().getRandomValues(new Uint8Array(n));
  }

  function bytesToB64(bytes) {
    var arr = Array.prototype.slice.call(
      bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes)
    );
    if (typeof Buffer !== "undefined") {
      return Buffer.from(arr).toString("base64");
    }
    var bin = "";
    for (var i = 0; i < arr.length; i++) bin += String.fromCharCode(arr[i]);
    // btoa is browser-only; guarded by the Buffer branch above.
    return btoa(bin);
  }

  function b64ToBytes(b64) {
    if (typeof Buffer !== "undefined") {
      return new Uint8Array(Buffer.from(String(b64), "base64"));
    }
    var bin = atob(String(b64)); // browser-only; guarded by Buffer branch
    var out = new Uint8Array(bin.length);
    for (var i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
    return out;
  }

  function utf8ToBytes(str) {
    if (typeof TextEncoder !== "undefined") return new TextEncoder().encode(str);
    return new Uint8Array(unescape(encodeURIComponent(str)));
  }

  function bytesToUtf8(bytes) {
    if (typeof TextDecoder !== "undefined") return new TextDecoder().decode(bytes);
    return decodeURIComponent(escape(String.fromCharCode.apply(null, bytes)));
  }

  // ---- key handling ---------------------------------------------------- //

  // Derive a PBKDF2-HMAC-SHA256 AES-GCM-256 key from a passphrase.
  // Iterations/algorithm match the backend `key_manager.derive_kek` exactly
  // (200000 / sha256 / 32-byte / 16-byte salt) for a consistent policy.
  async function deriveKek(passphrase, saltBytes) {
    var enc = utf8ToBytes(String(passphrase));
    var baseKey = await getSubtle().importKey(
      "raw",
      enc,
      "PBKDF2",
      false,
      ["deriveKey"]
    );
    return getSubtle().deriveKey(
      {
        name: "PBKDF2",
        salt: saltBytes,
        iterations: 200000,
        hash: "SHA-256",
      },
      baseKey,
      { name: "AES-GCM", length: 256 },
      true, // extractable so it can be exported to raw bytes for HMAC
      ["encrypt", "decrypt"]
    );
  }

  async function importAesKey(rawBytes) {
    return getSubtle().importKey(
      "raw",
      rawBytes,
      { name: "AES-GCM" },
      false,
      ["encrypt", "decrypt"]
    );
  }

  async function exportRawKey(cryptoKey) {
    return new Uint8Array(await getSubtle().exportKey("raw", cryptoKey));
  }

  // ---- AES-GCM (256) -------------------------------------------------- //

  // Encrypt UTF-8 `plaintext` with an AES-GCM CryptoKey. Returns "iv|ct"
  // where both halves are base64 (iv is 12 bytes, ct includes the tag).
  async function aesGcmEncrypt(plaintext, aesKey) {
    var iv = randomBytes(12);
    var data = utf8ToBytes(String(plaintext));
    var ct = await getSubtle().encrypt({ name: "AES-GCM", iv: iv }, aesKey, data);
    return bytesToB64(iv) + "|" + bytesToB64(new Uint8Array(ct));
  }

  // Decrypt an "iv|ct" envelope. Throws on ANY failure (wrong key,
  // tampered ciphertext, malformed envelope) -- NEVER silently returns
  // plaintext. The caller surfaces an honest error (no fallback).
  async function aesGcmDecrypt(envelope, aesKey) {
    var parts = String(envelope).split("|");
    if (parts.length !== 2) throw new Error("malformed_envelope");
    var iv = b64ToBytes(parts[0]);
    var ct = b64ToBytes(parts[1]);
    var pt = await getSubtle().decrypt(
      { name: "AES-GCM", iv: iv },
      aesKey,
      ct
    );
    return bytesToUtf8(new Uint8Array(pt));
  }

  // ---- HMAC-SHA256 integrity ------------------------------------------ //

  // `key` may be either raw bytes (Uint8Array) or an extractable
  // CryptoKey; returns base64 HMAC-SHA256 over the UTF-8 `data`.
  async function hmac(data, key) {
    var raw;
    if (key instanceof Uint8Array) {
      raw = key;
    } else {
      raw = await exportRawKey(key);
    }
    var hmacKey = await getSubtle().importKey(
      "raw",
      raw,
      { name: "HMAC", hash: "SHA-256" },
      false,
      ["sign"]
    );
    var sig = await getSubtle().sign("HMAC", hmacKey, utf8ToBytes(String(data)));
    return bytesToB64(new Uint8Array(sig));
  }

  // ---- optional passphrase-wrapped export (P1-2, offline) ----------- //

  // Returns { salt, envelope } where envelope = AES-GCM("iv|ct") of the
  // JSON payload, keyed by PBKDF2(passphrase, salt). Decryptable only
  // by `unwrapExport` with the same passphrase (never stored).
  async function wrapExport(payloadObj, passphrase) {
    var salt = randomBytes(16);
    var kek = await deriveKek(passphrase, salt);
    var json = JSON.stringify(payloadObj);
    var env = await aesGcmEncrypt(json, kek);
    return { salt: bytesToB64(salt), envelope: env };
  }

  async function unwrapExport(wrapped, passphrase) {
    var salt = b64ToBytes(wrapped.salt);
    var kek = await deriveKek(passphrase, salt);
    var json = await aesGcmDecrypt(wrapped.envelope, kek);
    return JSON.parse(json);
  }

  // ---- raw-key convenience (used by LocalStateStore) ----------------- //

  async function encryptRaw(plaintextUtf8, rawKeyBytes) {
    var key = await importAesKey(rawKeyBytes);
    return aesGcmEncrypt(plaintextUtf8, key);
  }

  async function decryptRaw(envelope, rawKeyBytes) {
    var key = await importAesKey(rawKeyBytes);
    return aesGcmDecrypt(envelope, key);
  }

  var FrontendCrypto = {
    getCrypto: getCrypto,
    getSubtle: getSubtle,
    randomBytes: randomBytes,
    bytesToB64: bytesToB64,
    b64ToBytes: b64ToBytes,
    utf8ToBytes: utf8ToBytes,
    bytesToUtf8: bytesToUtf8,
    deriveKek: deriveKek,
    importAesKey: importAesKey,
    exportRawKey: exportRawKey,
    aesGcmEncrypt: aesGcmEncrypt,
    aesGcmDecrypt: aesGcmDecrypt,
    hmac: hmac,
    wrapExport: wrapExport,
    unwrapExport: unwrapExport,
    encryptRaw: encryptRaw,
    decryptRaw: decryptRaw,
    PBKDF2_ITERATIONS: 200000,
    KEY_BYTES: 32,
    SALT_BYTES: 16,
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = FrontendCrypto;
  } else {
    global.FrontendCrypto = FrontendCrypto;
  }
})(typeof window !== "undefined" ? window : globalThis);
