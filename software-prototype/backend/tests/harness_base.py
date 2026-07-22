# -*- coding: utf-8 -*-
"""Shared black-box test-harness base for Stage 8 reliability harnesses.

This module is imported (never executed directly) by ``qa_long_run`` /
``qa_network_failure`` / ``qa_provider_failure``. It centralises the stdlib-only
primitives every Stage-8 harness needs so the three harnesses stay DRY and
behave identically to the pre-existing ``qa_independent_verify_s*.py`` suite:

  * ``check(name, ok, detail)`` / ``_RESULTS`` -- UTF-8 ``[PASS]/[FAIL]`` collector.
  * ``clear_ai_companion_env()``           -- strip inherited ``AI_COMPANION_*``.
  * ``isolate_runtime(tmp)``               -- redirect every persisted file at ``tmp``
                                             (mirrors s7's ``redirect_to_tmp``).
  * ``NODE_BIN``                           -- absolute node binary path.
  * ``_Server(port=8787)``                 -- ``ThreadingHTTPServer`` + ``urllib`` helper.
  * ``summarize_and_exit(results)``        -- aggregate + ``sys.exit(1 if fails)``.
  * ``print_summary(payload)``             -- machine-readable ``SUMMARY {json}`` line
                                             for ``run_regression.py`` to aggregate.

Zero third-party dependencies: Python 3.13 standard library only.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

# backend/ must be importable (server + services live one level up from tests/).
BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import server  # noqa: E402  (heavy import, but required for isolation + _Server)
import services.key_manager as km_mod  # noqa: E402
import services.consent_ledger as consent_ledger_mod  # noqa: E402
import services.device_pairing as device_pairing_mod  # noqa: E402
from services.consent_ledger import ConsentLedger  # noqa: E402
from services.device_pairing import DeviceTrustLedger  # noqa: E402
from services.key_manager import KeyManager  # noqa: E402

# Absolute node binary path (matches the s7 harness convention).
NODE_BIN = Path(
    "C:/Users/Administrator/.workbuddy/binaries/node/versions/22.22.2/node.exe"
)


# --------------------------------------------------------------------------- #
# Results collector
# --------------------------------------------------------------------------- #
_RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> bool:
    """Record a single assertion and print ``[PASS]/[FAIL]`` (UTF-8 safe).

    Args:
        name: Short human-readable assertion label.
        ok: Whether the assertion passed.
        detail: Optional diagnostic string (printed on the same line).

    Returns:
        The ``ok`` value (so callers can ``fails += 0 if check(...) else 1``).
    """
    _RESULTS.append((name, ok, detail))
    mark = "PASS" if ok else "FAIL"
    print(f"[{mark}] {name}" + (f" -- {detail}" if detail else ""), flush=True)
    return ok


def print_summary(payload: dict) -> None:
    """Emit a single machine-readable ``SUMMARY {json}`` line for aggregation.

    ``run_regression.py`` greps the last ``SUMMARY `` line from each harness's
    stdout to populate the JSON report without parsing the human log.
    """
    print("SUMMARY " + json.dumps(payload, ensure_ascii=False), flush=True)


# --------------------------------------------------------------------------- #
# Environment isolation
# --------------------------------------------------------------------------- #
def clear_ai_companion_env() -> None:
    """Remove any inherited ``AI_COMPANION_*`` env so scenarios are deterministic."""
    for key in [k for k in os.environ if k.startswith("AI_COMPANION_")]:
        os.environ.pop(key, None)


def isolate_runtime(tmp: Path) -> None:
    """Redirect every persisted file the server / key-manager touch at ``tmp``.

    Mirrors ``qa_independent_verify_s7.redirect_to_tmp`` exactly (the canonical
    black-box isolation pattern). We patch ``server.DATA_DIR`` / ``STATE_FILE``,
    the ``key_manager`` module globals, the ``KeyManager.__init__`` default
    argument and the ``KeyManager`` singleton, plus the ``consent_ledger`` /
    ``device_pairing`` module globals. The real ``runtime-data/`` is never
    touched, so the harness is fully isolated and repeatable.
    """
    keys_dir = tmp / "keys"
    master_key = keys_dir / "master.key"
    state_file = tmp / "state.json"
    consents_file = tmp / "consents.json"
    trust_file = tmp / "device_trust.json"

    # key_manager module globals (read directly inside methods).
    km_mod.KEYS_DIR = keys_dir
    km_mod.MASTER_KEY_FILE = master_key
    km_mod.STATE_FILE = state_file
    km_mod.CONSENTS_FILE = consents_file
    km_mod.TRUST_FILE = trust_file

    # Rewrite the __init__ default argument so a freshly-built ``cls()``
    # (e.g. on a simulated restart) also points at tmp, never real runtime-data.
    try:
        KeyManager.__init__.__defaults__ = (master_key,)
    except Exception:  # pragma: no cover - defensive
        pass

    # server globals.
    server.DATA_DIR = tmp
    server.STATE_FILE = state_file

    # consent / device trust ledger globals (read at call time, safe to patch).
    consent_ledger_mod.DEFAULT_CONSENTS_FILE = consents_file
    device_pairing_mod.DEFAULT_TRUST_FILE = trust_file
    ConsentLedger.DEFAULT_CONSENTS_FILE = consents_file
    DeviceTrustLedger.DEFAULT_TRUST_FILE = trust_file

    # A fresh singleton pointing at the temp key path (avoids the real one).
    KeyManager._default = KeyManager(master_key)


# --------------------------------------------------------------------------- #
# HTTP helper (in-process real HTTP server + urllib client)
# --------------------------------------------------------------------------- #
class _Server:
    """A real ``ThreadingHTTPServer`` bound to 8787 (falling back to a random
    free port) with a tiny ``urllib`` request helper.

    Used exactly like the pre-existing s7 harness server: real socket, real
    request/response, but all persisted files redirected to an isolated temp
    dir via :func:`isolate_runtime`.
    """

    def __init__(self, port: int = 8787) -> None:
        try:
            self.httpd = ThreadingHTTPServer(("127.0.0.1", port), server.PrototypeHandler)
            bound = port
        except OSError:
            # Port busy -> bind a random free port (still a local black box).
            self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.PrototypeHandler)
            bound = 0
        self.port = self.httpd.server_port
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.port}"
        if bound != self.port:
            print(f"[WARN] port {port} busy, fell back to {self.port} (still local black-box)")

    def stop(self) -> None:
        """Shut the server down and join the serve thread."""
        try:
            self.httpd.shutdown()
            self.httpd.server_close()
        finally:
            self.thread.join(timeout=2)

    def request(
        self, path: str, method: str = "GET", payload: dict | None = None
    ) -> tuple[int, dict, dict]:
        """Make a JSON request; return ``(status, headers, body)``.

        HTTP errors are returned as ``(status, headers, parsed_json)`` rather
        than raised, so the harness can assert honest error bodies directly.
        """
        body_bytes = None
        if payload is not None:
            body_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = Request(
            f"{self.base}{path}",
            data=body_bytes,
            headers={"Content-Type": "application/json; charset=utf-8"},
            method=method,
        )
        try:
            with urlopen(req, timeout=15) as resp:
                return resp.status, dict(resp.headers), json.loads(resp.read().decode("utf-8"))
        except HTTPError as exc:
            raw = exc.read().decode("utf-8", errors="replace")
            try:
                data = json.loads(raw)
            except json.JSONDecodeError:
                data = {"error": raw}
            return exc.code, dict(exc.headers), data


# --------------------------------------------------------------------------- #
# Exit helper
# --------------------------------------------------------------------------- #
def summarize_and_exit(results: list[tuple[str, bool, str]] | None = None) -> int:
    """Aggregate ``_RESULTS`` (or a supplied list) and return the exit code.

    Prints a summary block and returns ``1`` when any check failed, ``0``
    otherwise, so callers do ``sys.exit(summarize_and_exit())``.
    """
    results = results if results is not None else _RESULTS
    passed = sum(1 for _, ok, _ in results if ok)
    total = len(results)
    fails = total - passed
    print("\n" + "=" * 72)
    print("STAGE 8 HARNESS SUMMARY")
    print(f"Total checks : {total} | Passed: {passed} | Failed: {fails}")
    if fails:
        print("FAILED CHECKS:")
        for name, ok, detail in results:
            if not ok:
                print(f"  - {name}: {detail}")
    print("=" * 72)
    return 1 if fails else 0
