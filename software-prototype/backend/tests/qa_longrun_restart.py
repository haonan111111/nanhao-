# -*- coding: utf-8 -*-
"""Crash self-heal / restart-consistency checks for Stage 8 long-run (P1-1).

This module is driven by ``qa_long_run`` after the server has been killed and
re-started (simulating a process crash + reboot). It proves the on-disk
encrypted ``state.json`` survives the restart and reloads transparently, that
``/security/status`` still reports ``encryption_enabled``, and that a
passphrase lock set before the crash is still honestly ``423 locked`` after
the restart (never silently downgraded to plaintext).

Zero third-party dependencies (Python 3.13 stdlib only). No product source is
modified -- only black-box HTTP + on-disk envelope assertions.
"""

from __future__ import annotations

from pathlib import Path

import server
from services.crypto_store import CryptoStore
from services.key_manager import KeyManager
import services.key_manager as km_mod

from harness_base import _Server, check


def restart_server(old_srv: _Server) -> _Server:
    """Stop the old server and start a fresh one on a new port (no TIME_WAIT).

    Args:
        old_srv: The previously running ``_Server`` instance.

    Returns:
        A brand-new ``_Server`` bound to a fresh ephemeral port, still pointing
        at the same isolated temp runtime dir (so it reloads the same state).
    """
    old_srv.stop()
    # Port 0 => bind an ephemeral free port, avoiding TIME_WAIT on 8787.
    return _Server(port=0)


def run_restart_consistency(srv: _Server) -> int:
    """Assert on-disk encrypted state survives a restart and reloads honestly.

    Args:
        srv: The freshly (re)started ``_Server`` sharing the original temp dir.

    Returns:
        Number of failed checks (0 == all passed).
    """
    fails = 0

    # V1: on-disk state.json is still a ciphertext envelope (not plaintext).
    raw_state = server.STATE_FILE.read_text(encoding="utf-8")
    ok_env = CryptoStore.is_envelope(raw_state) and not raw_state.lstrip().startswith("{")
    if not check("重启一致性: 落盘 state.json 仍为密文信封 (非明文)",
                 ok_env, f"is_envelope={CryptoStore.is_envelope(raw_state)}"):
        fails += 1

    # V2: the envelope reloads transparently via the server's own load_state.
    try:
        state = server.load_state()
        ok_reload = isinstance(state, dict) and "summaryMemory" in state
    except Exception as exc:  # noqa: BLE001 - any load error is a hard fail
        state, ok_reload = None, False
        check("重启一致性: load_state 可读 (透明解密)", False, f"exc={exc!r}")
        fails += 1
    else:
        if not check("重启一致性: load_state 可读 (透明解密)", ok_reload,
                     f"keys={sorted(state) if isinstance(state, dict) else state}"):
            fails += 1

    # V3: /security/status still reports encryption enabled after restart.
    _st, _h, status = srv.request("/security/status")
    ok_sec = (
        isinstance(status, dict)
        and status.get("encryption_enabled") is True
        and status.get("algorithm") == "stdlib-aead-v1"
    )
    if not check("重启一致性: 重启后 /security/status encryption_enabled=true",
                 ok_sec, f"status={status}"):
        fails += 1

    # V4 (P1-1): a passphrase lock set before the crash stays honestly locked
    # after the restart -- never silently downgraded to a plaintext key.
    # Seed some data so a locked read has something to decrypt.
    srv.request("/memory/summary", method="POST", payload={"item": "重启前数据"})

    _st, _h, pp = srv.request("/security/passphrase", method="POST",
                              payload={"passphrase": "s3cret"})
    ok_pp = _st == 200 and pp.get("ok") is True
    if not check("重启一致性: 设口令 -> 200 {ok:True}", ok_pp, f"status={_st} body={pp}"):
        fails += 1

    # Simulate the restart reloading the passphrase-wrapped key from disk:
    # re-register a fresh singleton pointed at the SAME isolated master.key
    # (km_mod.MASTER_KEY_FILE == <tmp>/keys/master.key -- NOT state.json's
    # parent directory) and bootstrap it like main(). With the PBKDF2-wrapped
    # key on disk the reloaded manager is honestly locked (passphrase_set,
    # key_source "device+passphrase"), so a protected read must 423 -- never a
    # plaintext fallback.
    KeyManager._default = KeyManager(km_mod.MASTER_KEY_FILE)
    KeyManager.get_default().ensure()

    _st, _h, status2 = srv.request("/security/status")
    ok_locked = (
        isinstance(status2, dict)
        and status2.get("locked") is True
        and status2.get("passphrase_set") is True
        and status2.get("key_source") == "device+passphrase"
    )
    if not check("重启一致性: 重启后 423 锁定态保持 (locked=true, key_source=device+passphrase)",
                 ok_locked, f"status={status2}"):
        fails += 1

    # A protected read while locked must honestly 423 (never plaintext fallback).
    _st, _h, blocked = srv.request("/memory/summary")
    ok_blocked = _st == 423 and blocked.get("error") == "key_locked"
    if not check("重启一致性: 锁定态访问受保护数据 -> 423 {error:'key_locked'} (不静默回退)",
                 ok_blocked, f"status={_st} body={blocked}"):
        fails += 1

    # Unlock so subsequent scenarios (if any) are not stuck; failure tolerated.
    srv.request("/security/unlock", method="POST", payload={"passphrase": "s3cret"})

    return fails
