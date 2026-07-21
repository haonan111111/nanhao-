# -*- coding: utf-8 -*-
"""Device-bound key management (stdlib-only, no external KMS).

Lead decision #2: the master key (MK) is a device-bound 32-byte random
secret. Optionally the MK is wrapped with a passphrase-derived KEK
(PBKDF2-HMAC-SHA256, 200000 iterations, dklen=32). The passphrase
itself is NEVER persisted -- only the wrapped MK + PBKDF2 salt are.

Key file: runtime-data/keys/master.key (permissions 0o600, dir 0o700).
The MK is cached in process memory; in passphrase mode it stays absent
from memory until the correct passphrase is supplied via ``unlock()``.

Honest disclosure:
  * The device-only MK is protected ONLY by filesystem permissions
    (0o600). The passphrase mode adds a knowledge factor so the
    on-disk material is useless without the passphrase.
  * ``KeyLockedError`` is raised when the MK is required but unavailable
    (passphrase mode, not yet unlocked). Callers map it to HTTP 423.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
from pathlib import Path
from typing import Any

from services.crypto_store import CryptoStore
from services.exceptions import DecryptionError, KeyLockedError

KEYS_DIR = Path(__file__).resolve().parents[2] / "runtime-data" / "keys"
MASTER_KEY_FILE = KEYS_DIR / "master.key"
PBKDF2_ITERATIONS = 200000
PBKDF2_DKLEN = 32
_MK_LEN = 32

# Shared data-file locations (resolved independently of server.DATA_DIR to
# avoid a circular import between server <-> key_manager).
RUNTIME_DIR = KEYS_DIR.parent
STATE_FILE = RUNTIME_DIR / "state.json"
CONSENTS_FILE = RUNTIME_DIR / "consents.json"
TRUST_FILE = RUNTIME_DIR / "device_trust.json"


def _b64_encode(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _b64_decode(value: str) -> bytes:
    return base64.b64decode(value.encode("ascii"))


def derive_kek(passphrase: str, salt: bytes) -> bytes:
    """Derive a key-encryption key from a passphrase + salt."""
    return hashlib.pbkdf2_hmac(
        "sha256", passphrase.encode("utf-8"), salt, PBKDF2_ITERATIONS, dklen=PBKDF2_DKLEN
    )


class KeyManager:
    """Single source of truth for the master-key lifecycle."""

    def __init__(self, path: Path = MASTER_KEY_FILE) -> None:
        self._path = Path(path)
        self._cached_mk: bytes | None = None
        self._kek: bytes | None = None
        self._locked = True
        self._passphrase_set = False
        self._initialized = False

    # ---- singleton-ish default (shared across the server) ---------- #
    @classmethod
    def get_default(cls) -> "KeyManager":
        """Return the process-wide default key manager (created lazily)."""
        if getattr(cls, "_default", None) is None:
            cls._default = cls()
        return cls._default

    # ---- ensure a key exists on first run ------------------------- #
    def ensure(self) -> None:
        """Create the MK if absent; otherwise load metadata (no decrypt).

        Idempotent: the in-memory key state is the single source of
        truth after the first call, so a passphrase-mode ``unlock()``
        performed mid-process is NOT clobbered by a later ``ensure()``
        re-reading the on-disk (locked) metadata. Every mutator
        (``unlock``, ``set_passphrase``, ``rotate``, ``erase``) updates
        the in-memory state directly, so the guarded no-op stays
        consistent.
        """
        if self._initialized:
            return
        if self._path.exists():
            self._load_metadata()
        else:
            self._generate_and_persist()
        self._initialized = True

    def _generate_and_persist(self) -> None:
        mk = secrets.token_bytes(_MK_LEN)
        self._write_device_only(mk)
        self._cached_mk = mk
        self._locked = False
        self._passphrase_set = False

    def _write_device_only(self, mk: bytes) -> None:
        """Persist the raw MK for device-only (no passphrase) mode."""
        payload = {
            "version": 1,
            "kdf": CryptoStore.KDF_NONE,
            "salt": "",
            # Raw MK protected only by 0o600 file permissions.
            "wrapped_master_key": _b64_encode(mk),
        }
        self._write_file(payload)

    def _write_file(self, payload: dict[str, Any]) -> None:
        KEYS_DIR.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(KEYS_DIR, 0o700)
        except OSError:
            pass
        tmp = self._path.with_suffix(".key.tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        # Restrict the temporary file immediately, then atomically replace.
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, self._path)
        try:
            os.chmod(self._path, 0o600)
        except OSError:
            pass

    def _load_metadata(self) -> None:
        try:
            payload = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            # Corrupt key file: treat as absent and regenerate a fresh MK.
            self._generate_and_persist()
            return
        kdf = payload.get("kdf")
        if kdf == CryptoStore.KDF_NONE:
            self._passphrase_set = False
            self._locked = False
            try:
                self._cached_mk = _b64_decode(payload.get("wrapped_master_key", ""))
            except Exception:
                self._generate_and_persist()
        elif kdf == CryptoStore.KDF_PBKDF2:
            # MK cannot be recovered without the passphrase -> locked.
            self._passphrase_set = True
            self._cached_mk = None
            self._locked = True
        else:
            self._generate_and_persist()

    # ---- unlock / access ----------------------------------------- #
    def unlock(self, passphrase: str) -> None:
        """Decrypt the wrapped MK with ``passphrase``; cache it."""
        if not self._path.exists():
            raise KeyLockedError(reason="no_key")
        payload = json.loads(self._path.read_text(encoding="utf-8"))
        if payload.get("kdf") != CryptoStore.KDF_PBKDF2:
            # Device-only: no passphrase needed; already unlocked by ensure().
            self._locked = False
            if self._cached_mk is None:
                self._cached_mk = _b64_decode(payload.get("wrapped_master_key", ""))
            return
        salt = _b64_decode(payload.get("salt", ""))
        kek = derive_kek(passphrase, salt)
        try:
            mk = CryptoStore.decrypt_bytes(payload.get("wrapped_master_key", ""), kek)
        except DecryptionError as exc:
            raise KeyLockedError(reason="wrong_passphrase") from exc
        self._kek = kek
        self._cached_mk = mk
        self._locked = False

    def get_key(self) -> bytes:
        """Return the cached MK, raising ``KeyLockedError`` if locked."""
        if self._cached_mk is None:
            raise KeyLockedError(reason="locked")
        return self._cached_mk

    # ---- passphrase management -------------------------------- #
    def set_passphrase(self, passphrase: str, old: str | None = None) -> None:
        """Wrap the MK with a passphrase-derived KEK (never stores the phrase).

        - Device-only -> device+passphrase (passphrase now required).
        - Passphrase mode -> change to a NEW passphrase (``old`` required).
        """
        if not isinstance(passphrase, str) or not passphrase:
            raise KeyLockedError(reason="passphrase_required")
        if self._cached_mk is None:
            # Currently locked (passphrase mode): require the old passphrase.
            if not old:
                raise KeyLockedError(reason="locked")
            self.unlock(old)  # raises KeyLockedError if wrong
        salt = secrets.token_bytes(16)
        kek = derive_kek(passphrase, salt)
        envelope = CryptoStore.encrypt_bytes(
            self._cached_mk, kek, salt=salt, kdf=CryptoStore.KDF_PBKDF2
        )
        payload = {
            "version": 1,
            "kdf": CryptoStore.KDF_PBKDF2,
            "salt": _b64_encode(salt),
            "wrapped_master_key": envelope,
        }
        self._write_file(payload)
        self._kek = kek
        self._cached_mk = self._cached_mk
        self._passphrase_set = True
        self._locked = False

    # ---- rotation ---------------------------------------------- #
    def rotate(self) -> int:
        """Rotate the MK and re-encrypt every data/ledger file."""
        old_mk = self.get_key()
        new_mk = secrets.token_bytes(_MK_LEN)
        reencrypted = 0
        for path in (STATE_FILE, CONSENTS_FILE, TRUST_FILE):
            if not path.exists():
                continue
            try:
                raw = path.read_text(encoding="utf-8")
            except OSError:
                continue
            if CryptoStore.is_envelope(raw):
                try:
                    data = CryptoStore.decrypt(raw, old_mk)
                except DecryptionError:
                    continue
            else:
                try:
                    data = json.loads(raw)
                except (json.JSONDecodeError, ValueError):
                    continue
            if not isinstance(data, dict):
                continue
            path.write_text(CryptoStore.encrypt(data, new_mk), encoding="utf-8")
            reencrypted += 1
        self._cached_mk = new_mk
        if self._passphrase_set:
            if self._kek is None:
                # Lost the KEK (e.g. rotate without prior unlock): fall
                # back to device-only so the data stays decryptable.
                self._passphrase_set = False
                self._write_device_only(new_mk)
            else:
                salt = secrets.token_bytes(16)
                envelope = CryptoStore.encrypt_bytes(
                    new_mk, self._kek, salt=salt, kdf=CryptoStore.KDF_PBKDF2
                )
                self._write_file(
                    {
                        "version": 1,
                        "kdf": CryptoStore.KDF_PBKDF2,
                        "salt": _b64_encode(salt),
                        "wrapped_master_key": envelope,
                    }
                )
        else:
            self._write_device_only(new_mk)
        return reencrypted

    # ---- crypto-erasure (Stage7, P0-4) --------------------- #
    def _overwrite(self, path: Path) -> None:
        """Best-effort multi-pass random overwrite of ``path``."""
        try:
            size = path.stat().st_size or 1
        except OSError:
            return
        try:
            with open(path, "r+b") as handle:
                for _ in range(3):
                    handle.seek(0)
                    handle.write(os.urandom(size))
                handle.flush()
        except OSError:
            pass

    def erase(self) -> None:
        """Crypto-erase: destroy MK/salt so existing ciphertext is unrecoverable.

        Overwrites + unlinks the key file and the data/ledger files.
        No shadow copy is ever retained. After this, ``load_state`` must
        NOT silently restore old data -- the files are gone and the MK is
        destroyed.
        """
        self._cached_mk = None
        self._kek = None
        self._locked = True
        self._passphrase_set = False
        targets = [self._path, STATE_FILE, CONSENTS_FILE, TRUST_FILE]
        for path in targets:
            if path.exists():
                self._overwrite(path)
                try:
                    path.unlink()
                except OSError:
                    pass
        # Best-effort remove the now-empty keys directory.
        try:
            if KEYS_DIR.exists() and not any(KEYS_DIR.iterdir()):
                KEYS_DIR.rmdir()
        except OSError:
            pass

    # ---- introspection (used by GET /security/status) -------- #
    @property
    def locked(self) -> bool:
        return self._locked

    @property
    def passphrase_set(self) -> bool:
        return self._passphrase_set

    def key_source(self) -> str:
        return "device+passphrase" if self._passphrase_set else "device"
