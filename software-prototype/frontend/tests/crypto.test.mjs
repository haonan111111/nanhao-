/**
 * Stage7 (sellable) FrontendCrypto tests.
 *
 * Run with:  node --test frontend/tests/crypto.test.mjs
 *
 * Zero third-party deps (node:test + node:assert/strict). Uses the Node
 * Web Crypto backend (`crypto.webcrypto`) so no DOM is required. Verifies
 * the honest, no-silent-fallback guarantees: round-trips succeed, wrong
 * keys / wrong passphrases REJECT (never decrypt to garbage).
 */

import { test } from "node:test";
import assert from "node:assert/strict";

import cryptoMod from "../crypto.js";
const FrontendCrypto = cryptoMod;

test("deriveKek is deterministic for same passphrase + salt", async () => {
  const salt = FrontendCrypto.randomBytes(16);
  const k1 = await FrontendCrypto.exportRawKey(
    await FrontendCrypto.deriveKek("pw", salt)
  );
  const k2 = await FrontendCrypto.exportRawKey(
    await FrontendCrypto.deriveKek("pw", salt)
  );
  assert.equal(k1.length, 32);
  assert.deepEqual(Array.from(k1), Array.from(k2));
});

test("aesGcm encrypt/decrypt round-trip (unicode + emoji)", async () => {
  const key = await FrontendCrypto.importAesKey(FrontendCrypto.randomBytes(32));
  const env = await FrontendCrypto.aesGcmEncrypt("你好，世界 🌟", key);
  assert.match(env, /^[A-Za-z0-9+/=]+\|[A-Za-z0-9+/=]+$/);
  const pt = await FrontendCrypto.aesGcmDecrypt(env, key);
  assert.equal(pt, "你好，世界 🌟");
});

test("encryptRaw/decryptRaw round-trip with raw key bytes", async () => {
  const raw = FrontendCrypto.randomBytes(32);
  const env = await FrontendCrypto.encryptRaw('{"a":1,"b":"测试"}', raw);
  const pt = await FrontendCrypto.decryptRaw(env, raw);
  assert.equal(pt, '{"a":1,"b":"测试"}');
});

test("wrong key fails decryption (no silent fallback)", async () => {
  const a = FrontendCrypto.randomBytes(32);
  const b = FrontendCrypto.randomBytes(32);
  const env = await FrontendCrypto.encryptRaw("secret", a);
  await assert.rejects(() => FrontendCrypto.decryptRaw(env, b), Error);
});

test("hmac is deterministic and detects tampering", async () => {
  const key = FrontendCrypto.randomBytes(32);
  const s1 = await FrontendCrypto.hmac("payload", key);
  const s2 = await FrontendCrypto.hmac("payload", key);
  assert.equal(s1, s2);
  const s3 = await FrontendCrypto.hmac("payload!", key);
  assert.notEqual(s1, s3);
});

test("wrapExport/unwrapExport round-trip with passphrase", async () => {
  const payload = {
    schema_version: "memory.export.v1",
    summaryMemory: ["x"],
    fullHistory: [],
  };
  const wrapped = await FrontendCrypto.wrapExport(payload, "s3cret");
  // wrapExport returns {salt, envelope}; the `encrypted` flag is added by
  // the caller (data-controls), so we assert the core contract here.
  assert.ok(wrapped.salt && wrapped.envelope);
  const back = await FrontendCrypto.unwrapExport(wrapped, "s3cret");
  assert.deepEqual(back, payload);
});

test("unwrapExport fails with wrong passphrase", async () => {
  const payload = { a: 1 };
  const wrapped = await FrontendCrypto.wrapExport(payload, "right");
  await assert.rejects(
    () => FrontendCrypto.unwrapExport(wrapped, "wrong"),
    Error
  );
});
