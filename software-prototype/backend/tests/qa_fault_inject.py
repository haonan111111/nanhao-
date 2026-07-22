# -*- coding: utf-8 -*-
"""Fault-injection helpers shared by the Stage 8 provider / network harnesses.

Stdlib-only primitives for driving the backend into honest failure modes:

  * ``env_context(**overrides)``     -- temporarily set / clear env vars.
  * ``reset_singletons_and_state()`` -- clean circuit/rate-limit + state file.
  * ``_FailHandler`` / ``start_stub_server()`` -- a process-internal failing
                                        HTTP stub (500 / 503) for provider
                                        circuit-open and backend-unreachable.
  * ``get_drop_reason_counts(diag)`` -- read honest command-drop telemetry.
  * ``is_connection_error``          -- re-exported for the network harness.

Zero third-party dependencies (Python 3.13 stdlib only). No product source is
modified; everything here is either env-driven or a local stub server.
"""

from __future__ import annotations

import contextlib
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import server
from services.rate_limit import rate_limiter
from services.retry import reset_circuits
from tools.device_control_loop import is_connection_error


@contextlib.contextmanager
def env_context(**overrides: str | None):
    """Temporarily set / clear environment variables, restoring them on exit.

    Args:
        **overrides: Mapping of env name -> value. A value of ``None`` clears
            the variable for the duration of the context.
    """
    prev: dict[str, str | None] = {}
    for key in overrides:
        prev[key] = os.environ.get(key)
    for key, value in overrides.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value
    try:
        yield
    finally:
        for key, value in prev.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def reset_singletons_and_state() -> None:
    """Reset circuit breakers + rate limiter and wipe the isolated state file.

    Gives every fault-injection scenario a clean, deterministic starting point
    (mirrors the s5 harness's reset helper).
    """
    rate_limiter.reset()
    reset_circuits()
    if server.STATE_FILE.exists():
        server.STATE_FILE.unlink()


# --------------------------------------------------------------------------- #
# Failing stub server (provider 500 / 503, or "backend unreachable" target)
# --------------------------------------------------------------------------- #
def _make_fail_handler(status: int):
    """Build a ``BaseHTTPRequestHandler`` subclass that always returns ``status``."""

    class _FailHandler(BaseHTTPRequestHandler):
        def _respond(self) -> None:
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"error":"stub failure"}')

        def do_POST(self) -> None:
            self._respond()

        def do_GET(self) -> None:
            self._respond()

        def log_message(self, *args: Any) -> None:  # silence
            pass

    return _FailHandler


def start_stub_server(status: int = 500) -> tuple[ThreadingHTTPServer, threading.Thread, int]:
    """Start a process-internal HTTP server that always returns ``status``.

    Returns the ``(httpd, thread, port)`` triple so the caller can point a
    provider at ``http://127.0.0.1:{port}`` (to drive ``circuit_open``) or use
    the port as a "dead backend" target for the control loop's reconnect probe.

    Args:
        status: HTTP status the stub replies with (default 500; 503 for soak).

    Returns:
        A 3-tuple of (server object, serve thread, bound port).
    """
    handler = _make_fail_handler(status)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    return httpd, thread, httpd.server_port


def stop_stub_server(httpd: ThreadingHTTPServer, thread: threading.Thread) -> None:
    """Stop a stub server started by :func:`start_stub_server`."""
    try:
        httpd.shutdown()
        httpd.server_close()
    finally:
        thread.join(timeout=2)


# --------------------------------------------------------------------------- #
# Honest drop telemetry
# --------------------------------------------------------------------------- #
def get_drop_reason_counts(diag: dict) -> dict:
    """Extract command-drop telemetry from a ``/diagnostics`` response.

    Args:
        diag: Parsed ``/diagnostics`` JSON body.

    Returns:
        A dict with ``device_command_drops`` (count) and ``last_event`` (the
        most recent device-communication event, or ``None``).
    """
    counts = diag.get("counts", {}) if isinstance(diag, dict) else {}
    device_events = diag.get("device_events", {}) if isinstance(diag, dict) else {}
    return {
        "device_command_drops": counts.get("device_command_drops", 0),
        "last_event": device_events.get("last_event"),
    }
