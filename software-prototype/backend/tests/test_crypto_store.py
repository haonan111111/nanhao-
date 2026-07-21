# -*- coding: utf-8 -*-
"""Tests for Stage7 backend crypto primitives (stdlib-only AEAD) + key mgmt.

Run from the repo root with:
    python -m unittest backend.tests.test_crypto_store
or from inside backend/ with:
    python -m unittest tests.test_crypto_store

Zero third-party deps. Uses tempfile so it never touches runtime-data.
"""

from __future__ import annotations

import base64
import json
import secrets
import sys
import tempfile
import unittest
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from services.crypto_store import CryptoStore, sign_payload, verify_payload
from services.exceptions import DecryptionError, KeyLockedError
from services.key_manager import KeyManager


def _rand_key() -> bytes:
    return secrets.token_bytes(32)


class CryptoStoreEnvelopeTests(unittest.TestCase):
    def test_encrypt_decrypt_roundtrip_dict(self):
        mk = _rand_key()
        data = {"hello": "世界", "n": 1, "lst": [1, 2, 3]}
        env = CryptoStore.encrypt(data, mk)
        self.assertTrue(CryptoStore.is_envelope(env))
        self.assertEqual(CryptoStore.decrypt(env, mk), data)

    def test_encrypt_decrypt_roundtrip_bytes(self):
        mk = _rand_key()
        pt = b"\x00\x01binary\xfe data with bytes"
        env = CryptoStore.encrypt_bytes(pt, mk)
        self.assertEqual(CryptoStore.decrypt_bytes(env, mk), pt)

    def test_nonce_uniqueness(self):
        mk = _rand_key()
        pt = b"same plaintext"
        a = CryptoStore.encrypt_bytes(pt, mk)
        b = CryptoStore.encrypt_bytes(pt, mk)
        # Unique nonce -> distinct ciphertext (no keystream reuse).
        self.assertNotEqual(a, b)

    def test_tamper_detected_before_decrypt(self):
        mk = _rand_key()
        env = CryptoStore.encrypt_bytes(b"secret data", mk)
        version, kdf, salt, nonce, mac_b64, ct_b64 = env.split("|")
        raw_ct = base64.b64decode(ct_b64.encode("ascii"))
        flipped = bytearray(raw_ct)
        flipped[0] ^= 0x01
        new_ct_b64 = base64.b64encode(bytes(flipped)).decode("ascii")
        bad_env = "|".join([version, kdf, salt, nonce, mac_b64, new_ct_b64])
        with self.assertRaises(DecryptionError):
            CryptoStore.decrypt_bytes(bad_env, mk)

    def test_wrong_key_fails(self):
        mk = _rand_key()
        other = _rand_key()
        env = CryptoStore.encrypt_bytes(b"secret data", mk)
        with self.assertRaises(DecryptionError):
            CryptoStore.decrypt_bytes(env, other)

    def test_is_envelope_distinguishes_plaintext_json(self):
        # Legacy plaintext JSON must NEVER be mistaken for an envelope
        # (so migration does not flag old files as tampered).
        self.assertFalse(CryptoStore.is_envelope('{"summaryMemory": []}'))
        self.assertFalse(CryptoStore.is_envelope("{}"))
        self.assertFalse(CryptoStore.is_envelope("not json at all"))
        self.assertFalse(CryptoStore.is_envelope(""))
        # A real envelope must be detected.
        env = CryptoStore.encrypt({"a": 1}, _rand_key())
        self.assertTrue(CryptoStore.is_envelope(env))

    def test_sign_and_verify_payload(self):
        mk = _rand_key()
        payload = {"schema_version": "memory.export.v1", "summaryMemory": ["x"]}
        sig = sign_payload(payload, mk)
        self.assertTrue(verify_payload(payload, mk, sig))
        # Tampered payload fails.
        bad = dict(payload)
        bad["summaryMemory"] = ["y"]
        self.assertFalse(verify_payload(bad, mk, sig))
        # Wrong key fails.
        self.assertFalse(verify_payload(payload, _rand_key(), sig))
        # Garbage signature fails cleanly (no exception escapes).
        self.assertFalse(verify_payload(payload, mk, "not!a!sig"))


class KeyManagerTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.key_path = self.dir / "master.key"
        import services.key_manager as km_mod

        self.km_mod = km_mod
        # Redirect the key directory so ensure()/erase() never touch runtime-data.
        self._orig_keys_dir = km_mod.KEYS_DIR
        km_mod.KEYS_DIR = self.dir

    def tearDown(self):
        self.km_mod.KEYS_DIR = self._orig_keys_dir

    def _km(self) -> KeyManager:
        return KeyManager(path=self.key_path)

    def test_ensure_creates_device_bound_key(self):
        km = self._km()
        km.ensure()
        self.assertTrue(self.key_path.exists())
        mk = km.get_key()
        self.assertIsInstance(mk, bytes)
        self.assertEqual(len(mk), 32)
        self.assertFalse(km.locked)
        self.assertFalse(km.passphrase_set)
        self.assertEqual(km.key_source(), "device")

    def test_set_passphrase_then_lock_and_unlock(self):
        km = self._km()
        km.ensure()
        mk = km.get_key()
        km.set_passphrase("correct horse")
        self.assertTrue(km.passphrase_set)
        self.assertEqual(km.key_source(), "device+passphrase")
        self.assertFalse(km.locked)
        # Still usable while cached in this process.
        self.assertEqual(km.get_key(), mk)

        # Simulate a fresh process: reload metadata from disk.
        km2 = self._km()
        km2.ensure()
        self.assertTrue(km2.locked)  # passphrase mode -> locked
        self.assertTrue(km2.passphrase_set)
        with self.assertRaises(KeyLockedError):
            km2.get_key()
        with self.assertRaises(KeyLockedError):
            km2.unlock("wrong passphrase")
        km2.unlock("correct horse")
        self.assertFalse(km2.locked)
        self.assertEqual(km2.get_key(), mk)  # recovers the SAME mk

    def test_unlock_wrong_passphrase_reason(self):
        km = self._km()
        km.ensure()
        km.set_passphrase("s3cret")
        km2 = self._km()
        km2.ensure()
        with self.assertRaises(KeyLockedError) as ctx:
            km2.unlock("nope")
        self.assertEqual(ctx.exception.reason, "wrong_passphrase")

    def test_erase_destroys_key_and_files(self):
        km = self._km()
        km.ensure()
        state_file = self.dir / "state.json"
        state_file.write_text(json.dumps({"a": 1}), encoding="utf-8")
        consents_file = self.dir / "consents.json"
        trust_file = self.dir / "device_trust.json"
        orig = (
            self.km_mod.STATE_FILE,
            self.km_mod.CONSENTS_FILE,
            self.km_mod.TRUST_FILE,
        )
        self.km_mod.STATE_FILE = state_file
        self.km_mod.CONSENTS_FILE = consents_file
        self.km_mod.TRUST_FILE = trust_file
        try:
            km.erase()
        finally:
            (
                self.km_mod.STATE_FILE,
                self.km_mod.CONSENTS_FILE,
                self.km_mod.TRUST_FILE,
            ) = orig
        self.assertFalse(self.key_path.exists())
        self.assertFalse(state_file.exists())
        with self.assertRaises(KeyLockedError):
            km.get_key()

    def test_rotate_reencrypts_files(self):
        km = self._km()
        km.ensure()
        mk = km.get_key()
        state_file = self.dir / "state.json"
        consents_file = self.dir / "consents.json"
        trust_file = self.dir / "device_trust.json"
        # state.json: legacy plaintext JSON; consents.json: encrypted envelope.
        state_file.write_text(
            json.dumps({"summaryMemory": ["s"]}), encoding="utf-8"
        )
        consents_file.write_text(
            CryptoStore.encrypt({"scopes": {}}, mk), encoding="utf-8"
        )
        orig = (
            self.km_mod.STATE_FILE,
            self.km_mod.CONSENTS_FILE,
            self.km_mod.TRUST_FILE,
        )
        self.km_mod.STATE_FILE = state_file
        self.km_mod.CONSENTS_FILE = consents_file
        self.km_mod.TRUST_FILE = trust_file
        try:
            count = km.rotate()
        finally:
            (
                self.km_mod.STATE_FILE,
                self.km_mod.CONSENTS_FILE,
                self.km_mod.TRUST_FILE,
            ) = orig
        self.assertEqual(count, 2)  # plaintext state + envelope consents
        new_mk = km.get_key()
        self.assertNotEqual(new_mk, mk)
        self.assertEqual(
            CryptoStore.decrypt(state_file.read_text(encoding="utf-8"), new_mk),
            {"summaryMemory": ["s"]},
        )
        self.assertEqual(
            CryptoStore.decrypt(consents_file.read_text(encoding="utf-8"), new_mk),
            {"scopes": {}},
        )


class ExportIntegrityTests(unittest.TestCase):
    def test_memory_export_integrity_roundtrip(self):
        from services.memory_export import MemoryExporter

        mk = _rand_key()
        state = {
            "summaryMemory": ["用户偏好手冲咖啡"],
            "fullHistory": [
                {
                    "time": "2026-01-01T00:00:00+00:00",
                    "user": "我喜欢在周末喝手冲咖啡",
                    "ai": "好啊，周末慢一点挺好。",
                }
            ],
        }
        exported = MemoryExporter.export(state, master_key=mk)
        self.assertIn("integrity", exported)
        valid, reason = MemoryExporter.verify(exported, mk)
        self.assertTrue(valid, reason)
        # Tamper with the exported payload -> verify must fail.
        exported["summaryMemory"] = ["篡改后的内容"]
        valid2, reason2 = MemoryExporter.verify(exported, mk)
        self.assertFalse(valid2)
        self.assertEqual(reason2, "integrity_check_failed")


if __name__ == "__main__":
    unittest.main()
