# -*- coding: utf-8 -*-
"""Backend at-rest authenticated encryption (stdlib-only, self-implemented).

SECURITY NOTICE (read before use -- Stage 7, Lead decision #1)
----------------------------------------------------------------
This module implements an authenticated-encryption envelope using ONLY the
Python standard library (hashlib / hmac / secrets / base64 / struct).
It is NOT AES-GCM. The construction is:

    enc_key = HMAC-SHA256(MK, b"aead-enc")[:32]
    mac_key = HMAC-SHA256(MK, b"aead-mac")[:32]
    keystream_i = HMAC-SHA256(enc_key, nonce || struct.pack(">Q", i))
    ciphertext  = plaintext XOR keystream

with strict Encrypt-then-MAC:
    AAD    = version|kdf|b64(salt)|b64(nonce)|b64(ciphertext)
    hmac   = HMAC-SHA256(mac_key, AAD)

Strength boundary (honest disclosure):
  * This is a CTR-style keystream built from HMAC-SHA256. It does NOT
    provide the same security margins as AES-GCM (no Galois authentication,
    no hardware counter/nonce, different/auth model). It is NOT an
    industrial-strength symmetric cipher.
  * It is acceptable ONLY as a local at-rest deterrent against casual
    plaintext disclosure and tampering on a device that already protects
    the key file with 0o600 permissions. It MUST NOT be used for
    transport or cross-device scenarios.
  * Nonce MUST be unique per (MK, plaintext). We use
    secrets.token_bytes(16) per encryption; reusing a nonce repeats the
    keystream and is forbidden.
  * Verification order: HMAC is checked BEFORE any decryption
    (Encrypt-then-MAC) to avoid oracle attacks. A HMAC mismatch
    raises DecryptionError and is NEVER silently ignored.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import struct
from typing import Any

from services.exceptions import DecryptionError

ENVELOPE_VERSION = "1"
KDF_NONE = "none"
KDF_PBKDF2 = "pbkdf2-sha256:200000"

_NONCE_LEN = 16
_ENC_LABEL = b"aead-enc"
_MAC_LABEL = b"aead-mac"


def _b64_encode(data: bytes) -> str:
    """Base64-standard (no '|' present) encode to ASCII."""
    return base64.b64encode(data).decode("ascii")


def _b64_decode(value: str) -> bytes:
    """Base64-standard decode from an ASCII string."""
    return base64.b64decode(value.encode("ascii"))


def _derive_keys(master_key: bytes) -> tuple[bytes, bytes]:
    """Derive the encryption + MAC keys from the master key (MK)."""
    if not isinstance(master_key, bytes) or len(master_key) < 16:
        raise DecryptionError(reason="master_key_invalid")
    enc_key = hmac.new(master_key, _ENC_LABEL, hashlib.sha256).digest()[:32]
    mac_key = hmac.new(master_key, _MAC_LABEL, hashlib.sha256).digest()[:32]
    return enc_key, mac_key


def _keystream(enc_key: bytes, nonce: bytes, length: int) -> bytes:
    """Generate ``length`` bytes of keystream from HMAC-SHA256 blocks."""
    if length <= 0:
        return b""
    blocks: list[bytes] = []
    produced = 0
    index = 0
    while produced < length:
        block = hmac.new(
            enc_key, nonce + struct.pack(">Q", index), hashlib.sha256
        ).digest()
        blocks.append(block)
        produced += len(block)
        index += 1
    return b"".join(blocks)[:length]


def _xor(a: bytes, b: bytes) -> bytes:
    """Byte-wise XOR of two equal-length byte strings."""
    return bytes(x ^ y for x, y in zip(a, b))


def sign_payload(payload: dict[str, Any], master_key: bytes) -> str:
    """Return a base64 HMAC-SHA256 signature over a canonical payload dict."""
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    _enc_key, mac_key = _derive_keys(master_key)
    signature = hmac.new(mac_key, raw, hashlib.sha256).digest()
    return _b64_encode(signature)


def verify_payload(payload: dict[str, Any], master_key: bytes, signature_b64: str) -> bool:
    """Verify a base64 HMAC signature over a canonical payload dict."""
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    _enc_key, mac_key = _derive_keys(master_key)
    expected = hmac.new(mac_key, raw, hashlib.sha256).digest()
    try:
        actual = _b64_decode(signature_b64)
    except Exception:
        return False
    return hmac.compare_digest(expected, actual)


class CryptoStore:
    """Stateless at-rest envelope helper (stdlib-only)."""

    ENVELOPE_VERSION = ENVELOPE_VERSION
    KDF_NONE = KDF_NONE
    KDF_PBKDF2 = KDF_PBKDF2

    # ----------------------------------------------------------------- #
    # bytes level
    # ----------------------------------------------------------------- #
    @staticmethod
    def encrypt_bytes(
        plaintext: bytes,
        master_key: bytes,
        salt: bytes | None = None,
        kdf: str = KDF_NONE,
    ) -> str:
        """Return a ``version|kdf|salt|nonce|hmac|ciphertext`` envelope."""
        if not isinstance(plaintext, bytes):
            raise DecryptionError(reason="plaintext_not_bytes")
        nonce = secrets.token_bytes(_NONCE_LEN)
        enc_key, mac_key = _derive_keys(master_key)
        keystream = _keystream(enc_key, nonce, len(plaintext))
        ciphertext = _xor(plaintext, keystream)
        salt_b64 = _b64_encode(salt) if salt else ""
        ciphertext_b64 = _b64_encode(ciphertext)
        aad = (
            f"{ENVELOPE_VERSION}|{kdf}|{salt_b64}|"
            f"{_b64_encode(nonce)}|{ciphertext_b64}"
        )
        signature = hmac.new(mac_key, aad.encode("utf-8"), hashlib.sha256).digest()
        return (
            f"{ENVELOPE_VERSION}|{kdf}|{salt_b64}|"
            f"{_b64_encode(nonce)}|{_b64_encode(signature)}|{ciphertext_b64}"
        )

    @staticmethod
    def decrypt_bytes(envelope: str, master_key: bytes) -> bytes:
        """Reverse :meth:`encrypt_bytes`; raises ``DecryptionError`` on tamper."""
        if not isinstance(envelope, str) or envelope.count("|") != 5:
            raise DecryptionError(reason="envelope_malformed")
        parts = envelope.split("|")
        version, kdf, salt_b64, nonce_b64, hmac_b64, ciphertext_b64 = parts
        if version != ENVELOPE_VERSION:
            raise DecryptionError(reason="unsupported_version")
        enc_key, mac_key = _derive_keys(master_key)
        ciphertext = _b64_decode(ciphertext_b64)
        # Recompute the AAD exactly as during encryption.
        aad = f"{version}|{kdf}|{salt_b64}|{nonce_b64}|{ciphertext_b64}"
        expected = hmac.new(mac_key, aad.encode("utf-8"), hashlib.sha256).digest()
        try:
            actual = _b64_decode(hmac_b64)
        except Exception:
            raise DecryptionError(reason="integrity_check_failed")
        # Constant-time comparison FIRST; never decrypt on mismatch.
        if not hmac.compare_digest(expected, actual):
            raise DecryptionError(reason="integrity_check_failed")
        nonce = _b64_decode(nonce_b64)
        keystream = _keystream(enc_key, nonce, len(ciphertext))
        return _xor(ciphertext, keystream)

    # ----------------------------------------------------------------- #
    # dict / JSON level
    # ----------------------------------------------------------------- #
    @staticmethod
    def encrypt(
        plaintext: dict[str, Any],
        master_key: bytes,
        salt: bytes | None = None,
        kdf: str = KDF_NONE,
    ) -> str:
        """Encrypt a JSON-serializable dict into an envelope string."""
        raw = json.dumps(plaintext, ensure_ascii=False).encode("utf-8")
        return CryptoStore.encrypt_bytes(raw, master_key, salt=salt, kdf=kdf)

    @staticmethod
    def decrypt(envelope: str, master_key: bytes) -> dict[str, Any]:
        """Decrypt an envelope back into a dict; raises ``DecryptionError``."""
        raw = CryptoStore.decrypt_bytes(envelope, master_key)
        try:
            return json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise DecryptionError(reason="plaintext_not_json") from exc

    @staticmethod
    def is_envelope(text: str) -> bool:
        """Heuristic: does ``text`` look like our at-rest envelope?

        Plain JSON files start with '{'; envelopes start with the version tag
        followed by '|'. We never mistake a well-formed JSON file for an
        envelope, so legacy plaintext is never mis-judged as tampering.
        """
        if not isinstance(text, str) or not text:
            return False
        if text.strip().startswith("{"):
            return False
        parts = text.split("|")
        if len(parts) != 6:
            return False
        return parts[0] == ENVELOPE_VERSION
