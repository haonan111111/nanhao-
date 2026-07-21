# -*- coding: utf-8 -*-
"""Verify a Stage7 data export's HMAC integrity against the device master key.

The backend ``/security/verify-export`` endpoint and the offline
``MemoryExporter.export(..., master_key=mk)`` both attach an ``integrity``
HMAC (over the canonical export dict). This standalone CLI reproduces that
check without bringing up the server, so a user / auditor can confirm a
downloaded export has not been tampered with.

Usage:
    python scripts/verify_export.py <path-to-export.json> [--passphrase PW]

Exit codes (honest, no silent pass):
    0  valid   -- the signature matches the device master key
    1  invalid -- tampered / wrong key / missing signature
    2  key locked -- passphrase required but not supplied (or wrong)

Zero third-party dependencies. The master key is read from
``runtime-data/keys/master.key`` via KeyManager. When the key is
passphrase-protected, supply ``--passphrase``; the passphrase is NEVER
stored and is only used in-memory to unlock the key for this check.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# Make the backend package importable when run as a standalone script.
SCRIPT_DIR = Path(__file__).resolve().parents[1]
BACKEND_DIR = SCRIPT_DIR / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from services.key_manager import KeyManager  # noqa: E402
from services.memory_export import MemoryExporter  # noqa: E402


def _emit(valid: bool, reason: str | None, exit_code: int) -> int:
    """Print a JSON verdict and return the process exit code."""
    print(json.dumps({"valid": valid, "reason": reason}, ensure_ascii=False))
    return exit_code


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Verify a data export's HMAC integrity against the device key."
    )
    parser.add_argument("export", help="Path to the exported JSON file.")
    parser.add_argument(
        "--passphrase",
        default=None,
        help="Unlocks a passphrase-protected master key (in-memory only).",
    )
    args = parser.parse_args(argv)

    export_path = Path(args.export)
    if not export_path.exists():
        return _emit(False, "export_file_missing", 2)

    try:
        data = json.loads(export_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return _emit(False, "export_unreadable:" + str(exc), 1)

    km = KeyManager.get_default()
    try:
        km.ensure()
    except Exception:
        # ensure() also generates a key when none exists; if it fails we
        # still attempt to load whatever metadata is present.
        pass

    if km.locked:
        if not args.passphrase:
            return _emit(False, "key_locked", 2)
        try:
            km.unlock(args.passphrase)
        except Exception:
            return _emit(False, "key_unlock_failed", 2)

    try:
        mk = km.get_key()
    except Exception:
        return _emit(False, "key_unavailable", 2)

    valid, reason = MemoryExporter.verify(data, mk)
    return _emit(valid, reason, 0 if valid else 1)


if __name__ == "__main__":
    sys.exit(main())
