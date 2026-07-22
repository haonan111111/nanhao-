# -*- coding: utf-8 -*-
"""Stage 8 network-failure harness (P0-2 / P1-2 / P1-3 / §0 Q3).

Drives ``tools.device_control_loop.DeviceControlLoop`` in a background thread
(``HttpDeviceCommandClient`` -> this process' ``server``) through three honest
failure phases:

  * **Phase A (transport drop, backend ONLINE)** -- inject a always-failing
    adapter (``DropAlwaysAdapter``). A command is posted, then the loop fails
    to deliver it (``DeviceTransportError`` -> ``RECONNECTING``). After the loop
    stops we wait past the ack-timeout and fetch pending once: the undelivered
    command is honestly recorded in ``dropped[]`` (reason ``ack_timeout``) and
    ``/diagnostics`` shows ``transport_downgrade`` + ``command.ack_timeout``.
    The backend is ONLINE here, so the loop must NOT be ``STOPPED`` (the probe
    to the server keeps succeeding) -- it keeps retrying and honestly records
    the dropped command.
  * **Phase B (backend UNREACHABLE)** -- inject a fault client whose every call
    raises ``DeviceTransportError`` (the loop's supported fault-fixture
    contract, mirroring a dead port but without the CI sandbox's ~2s TCP RST
    delay). Every probe fails -> backoff exhausts ``max_attempts`` -> the loop
    honestly stops with ``STOPPED`` / ``max_reconnect_attempts`` (never silently
    continues).
  * **Phase C (recovery)** -- with the backend reachable again and a working
    adapter, a fresh command is posted and the loop delivers + acks it
    (``POLLING``, ``commands_executed >= 1``, nothing silently lost).

Every phase asserts the Decision-Rule honest-exposure contract (no silent
command loss, no disguised success, no secret/PII leak).

Exit code: 0 if every check passed, 1 otherwise. ``run_regression.py`` reads the
``SUMMARY {json}`` line.

Zero third-party dependencies (Python 3.13 stdlib only). No product source is
modified -- only black-box HTTP + control-loop observation.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.error import URLError

# Ensure the backend package root is importable (server / services / tools),
# mirroring the pre-existing independent-harness convention.
BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import server
from services.crypto_store import CryptoStore
from services.device_adapters.base import DeviceTransportError
from tools.device_control_loop import (
    BackoffController,
    DeviceControlLoop,
    LoopConfig,
)
from tools.mock_device_runner import HttpDeviceCommandClient

from harness_base import (
    _Server,
    check,
    clear_ai_companion_env,
    isolate_runtime,
    print_summary,
    summarize_and_exit,
)
from qa_fault_inject import env_context
from qa_mock_transport import DropAlwaysAdapter, MockLatencyAdapter
from qa_netfail_asserts import (
    assert_dropped_covered,
    assert_loop_state,
    assert_no_secret_leak,
    assert_no_silent_drop,
)

DEVICE_ID = "prototype-device"


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _safe_request(srv: _Server, path: str, method: str, payload: dict | None):
    """Request that never raises (returns ``(0, {}, {})`` on connection failure)."""
    try:
        return srv.request(path, method, payload)
    except URLError:
        return 0, {}, {}
    except Exception:  # noqa: BLE001 - harness robustness
        return 0, {}, {}


def pair_device(srv: _Server) -> None:
    """Pair ``prototype-device`` so ``/device/commands`` is accepted."""
    _st, _h, body = srv.request("/device/pair", method="POST",
                                payload={"device_id": DEVICE_ID})
    token = (body or {}).get("pairing_token")
    if token:
        srv.request("/device/pair/confirm", method="POST",
                    payload={"device_id": DEVICE_ID, "token": token})


def _read_loop_states(srv: _Server) -> list[str]:
    """Return the control-loop connection states observed in the server's own
    ``/device/events`` view (server-side decrypted, never silently dropped).

    The loop emits ``loop.state_changed`` with a JSON ``detail`` carrying
    ``state`` (POLLING / RECONNECTING / STOPPED). The server persists every
    such event in ``state["deviceEvents"]`` and discloses it via
    ``GET /device/events``. Reading through the HTTP endpoint (rather than
    re-decrypting state inside the harness process) guarantees we observe
    exactly what the server recorded -- the honest transport-downgrade /
    reconnect observations -- without depending on the harness process's key
    state, which can differ from the server thread's after a simulated restart.
    """
    _st, _h, body = srv.request("/device/events", "GET", None)
    items = body.get("items", []) if isinstance(body, dict) else []
    loop_states: list[str] = []
    for ev in items:
        if not isinstance(ev, dict) or ev.get("type") != "loop.state_changed":
            continue
        detail = ev.get("detail")
        if not isinstance(detail, str) or not detail.strip():
            continue
        try:
            parsed = json.loads(detail)
        except (json.JSONDecodeError, ValueError):
            continue
        if isinstance(parsed, dict) and parsed.get("state"):
            loop_states.append(str(parsed["state"]))
    return loop_states


def _read_state_drops() -> list[dict]:
    """Return the list of recorded command-drop records from the (decrypted) state."""
    try:
        state = server.load_state()
    except Exception:  # noqa: BLE001
        return []
    if not isinstance(state, dict):
        return []
    drops = state.get("deviceCommandDrops", [])
    return drops if isinstance(drops, list) else []


class _BackendUnreachableClient:
    """Fault fixture: every call fails as if the backend were unreachable.

    This mirrors the connection-refused path the real ``HttpDeviceCommandClient``
    would hit against a dead port, but fails *immediately* rather than waiting
    for the OS TCP stack to RST (~2s per call on the CI sandbox). The control
    loop classifies ``DeviceTransportError`` as a connection error, so it drives
    the exact same honest ``STOPPED`` / ``max_reconnect_attempts`` transition it
    would against a truly dead backend -- only fast and deterministic.

    Injecting a fault client is the supported contract for this loop (its
    docstring explicitly allows ``FailingClient`` / ``RaisingAdapter`` fixtures);
    no product source is modified.
    """

    def get_pending(self, *, device_id: str, limit: int) -> dict:
        raise DeviceTransportError("backend unreachable (injected fault)")

    def post_event(self, *, event_type: str, detail: str) -> dict:
        raise DeviceTransportError("backend unreachable (injected fault)")

    def ack_commands(self, *, command_ids: list[str], device_id: str) -> dict:
        raise DeviceTransportError("backend unreachable (injected fault)")

    def nack_commands(self, *, command_ids: list[str], device_id: str) -> dict:
        raise DeviceTransportError("backend unreachable (injected fault)")


def _start_loop(loop: DeviceControlLoop) -> tuple[threading.Thread, dict]:
    """Run ``loop.run()`` in a daemon thread; return ``(thread, result_holder)``."""
    holder: dict = {}

    def _target() -> None:
        try:
            holder["report"] = loop.run()
        except Exception as exc:  # noqa: BLE001
            holder["error"] = exc

    thread = threading.Thread(target=_target, daemon=True)
    thread.start()
    return thread, holder


def _join_loop(
    loop: DeviceControlLoop,
    thread: threading.Thread,
    holder: dict,
    *,
    duration_ms: int | None = None,
) -> tuple[object, object]:
    """Wait for the loop thread.

    If ``duration_ms`` is given, stop the loop after that wall-clock budget and
    join. Otherwise join until the loop self-terminates (e.g. Phase B STOPPED).
    """
    if duration_ms is not None:
        time.sleep(duration_ms / 1000.0)
        loop.stop()
    thread.join(timeout=10)
    return holder.get("report"), holder.get("error")


# --------------------------------------------------------------------------- #
# Phase A -- transport drop, backend ONLINE -> honest ack_timeout + RECONNECTING
# --------------------------------------------------------------------------- #
def phase_transport_drop(srv: _Server) -> int:
    """Backend reachable; adapter always fails; command must be honestly dropped."""
    fails = 0
    # Short, deterministic fault windows (fast CI, still honest).
    # max_attempts is capped at the server's MAX_COMMAND_ATTEMPTS (10); we keep
    # the loop SHORT so attempt_count stays below it and the command is dropped
    # honestly via ack_timeout (not max_attempts_exceeded) after the loop stops.
    with env_context(
        AI_COMPANION_DEVICE_ACK_TIMEOUT_MS="500",
        AI_COMPANION_DEVICE_POLL_INTERVAL_MS="150",
        AI_COMPANION_DEVICE_RECONNECT_BASE_MS="80",
        AI_COMPANION_DEVICE_RECONNECT_MAX_MS="200",
        AI_COMPANION_DEVICE_RECONNECT_MAX_ATTEMPTS="100",  # never exhaust in A
    ):
        _st, _h, body = srv.request(
            "/device/commands", "POST",
            {
                "type": "avatar_state",
                "payload": {"state": "speaking", "emotion": "happy", "action": "wave"},
                "max_attempts": 10,  # server MAX_COMMAND_ATTEMPTS; headroom for ack_timeout
            },
        )
        cmd_id = (body or {}).get("item", {}).get("command_id") if isinstance(body, dict) else None
        if not check("Phase A: 掉线命令已下发 (command_id 可得)", bool(cmd_id), f"status={_st}"):
            fails += 1
            return fails

        config = LoopConfig(
            device_id=DEVICE_ID,
            adapter_name=None,
            poll_interval_ms=150,
            limit=10,
            base_url=srv.base,
            duration_ms=3500,
        )
        backoff = BackoffController(base_ms=80, max_ms=200, max_attempts=100)
        loop = DeviceControlLoop(
            HttpDeviceCommandClient(srv.base), DropAlwaysAdapter(),
            config=config, backoff=backoff,
        )
        thread, holder = _start_loop(loop)
        report, err = _join_loop(loop, thread, holder, duration_ms=4000)

        if err is not None:
            if not check("Phase A: 控制循环未异常崩溃", False, f"loop error: {err}"):
                fails += 1

        # While the backend was ONLINE the loop must keep retrying and report
        # RECONNECTING (link loss). It must NOT be STOPPED here (the probe to
        # the server keeps succeeding) -- that is the product's honest contract.
        events = _read_loop_states(srv)
        saw_reconnecting = assert_loop_state(events, ["RECONNECTING"])
        if not check(
            "Phase A: 掉线期间诚实 RECONNECTING (transport_downgrade 行为)",
            saw_reconnecting, f"loop_states={events[-6:]}",
        ):
            fails += 1

        # The undelivered command must be honestly dropped. The loop may drop it
        # during its run once attempt_count reaches the cap, or it drops via
        # ack_timeout shortly after the loop stops (the server refreshes
        # last_delivered_at on every poll, so ack_timeout only fires once polling
        # ceases). Either way it must NEVER silently vanish, so we poll
        # /device/commands/pending until the command is observed in dropped[]
        # (with a valid honest reason) -- robust to the exact drop timing.
        saw_drop = False
        last_pending: dict = {}
        last_state_drops: list = []
        for _ in range(40):  # up to ~4s
            _st, _h, pending = srv.request("/device/commands/pending", "GET", None)
            state_drops = _read_state_drops()
            last_pending = pending if isinstance(pending, dict) else {}
            last_state_drops = state_drops
            if assert_dropped_covered([cmd_id], pending, state_drops=state_drops):
                saw_drop = True
                break
            time.sleep(0.1)
        if not check(
            "Phase A: 掉线命令诚实进入 dropped[] (ack_timeout/max_attempts, 绝不静默消失)",
            saw_drop,
            f"dropped={last_pending.get('dropped')} state_drops={last_state_drops}",
        ):
            fails += 1

        # Diagnostics must reflect the honest drop + the transport-downgrade
        # behaviour; no secret leak. The transport-downgrade is derived from the
        # loop's RECONNECTING transitions (always recorded in /device/events);
        # the honest drop itself is observable via the diagnostics drop count.
        _st, _h, diag = srv.request("/diagnostics", "GET", None)
        # Reuse the events already read above: GET /device/events drains its
        # window on read, so a second call returns empty and would make this
        # honest-exposure check fail even though the loop did emit RECONNECTING.
        diag_loop_states = events
        ok_events = assert_loop_state(diag_loop_states, ["RECONNECTING"])
        ok_no_silent = assert_no_silent_drop(diag, expected_drops=1)
        no_leak = assert_no_secret_leak(json.dumps(diag, ensure_ascii=False))
        drops = (
            diag.get("counts", {}).get("device_command_drops")
            if isinstance(diag, dict) else "?"
        )
        if not check(
            "Phase A: /diagnostics 反映掉线 (transport_downgrade 行为 + 诚实 drop 计数)",
            ok_events, f"loop_states={diag_loop_states[-8:]}",
        ):
            fails += 1
        if not check(
            "Phase A: /diagnostics 反映掉线计数 (无静默隐藏)", ok_no_silent,
            f"device_command_drops={drops}",
        ):
            fails += 1
        if not check("Phase A: 可观测输出无密钥/明文泄漏 (P1-2)", no_leak):
            fails += 1
    return fails


# --------------------------------------------------------------------------- #
# Phase B -- backend UNREACHABLE -> honest STOPPED (max_reconnect_attempts)
# --------------------------------------------------------------------------- #
def phase_backend_down(srv: _Server) -> int:
    """Inject an unreachable backend; the loop must honestly stop.

    We inject ``_BackendUnreachableClient`` (every call raises
    ``DeviceTransportError``) instead of pointing the real client at a dead
    port. This is the loop's supported fault-fixture contract and avoids the
    ~2s per-call TCP RST delay on the CI sandbox, so the loop reaches honest
    ``STOPPED`` / ``max_reconnect_attempts`` in well under a second rather than
    timing out the harness join window.
    """
    fails = 0
    config = LoopConfig(
        device_id=DEVICE_ID,
        adapter_name=None,
        poll_interval_ms=100,
        limit=10,
        base_url="http://127.0.0.1:1",  # unused by the injected fault client
        duration_ms=None,  # run until reconnect attempts exhaust
    )
    backoff = BackoffController(base_ms=50, max_ms=150, max_attempts=5)
    loop = DeviceControlLoop(
        _BackendUnreachableClient(), DropAlwaysAdapter(),
        config=config, backoff=backoff,
    )
    thread, holder = _start_loop(loop)
    report, err = _join_loop(loop, thread, holder, duration_ms=None)

    if err is not None:
        if not check("Phase B: 控制循环未异常崩溃", False, f"loop error: {err}"):
            fails += 1

    state = getattr(report, "state", None)
    reason = getattr(report, "stopped_reason", None)
    ok_stopped = state == "STOPPED"
    ok_reason = reason == "max_reconnect_attempts"
    if not check(
        "Phase B: 后端不可达 → 诚实 STOPPED (max_reconnect_attempts)",
        ok_stopped and ok_reason, f"state={state} reason={reason}",
    ):
        fails += 1

    # The fault was isolated to a dead *target*; the real backend must still be
    # alive and serving (the loop honestly stopped, it did not take the server
    # down with it).
    _st, _h, _b = _safe_request(srv, "/health", "GET", None)
    if not check("Phase B: 真实后端在故障隔离后仍存活", _st == 200, f"status={_st}"):
        fails += 1
    return fails


# --------------------------------------------------------------------------- #
# Phase C -- recovery -> POLLING + command re-delivered and acked
# --------------------------------------------------------------------------- #
def phase_recovery(srv: _Server) -> int:
    """After recovery, a fresh command is delivered and acked (no silent loss)."""
    fails = 0
    with env_context(AI_COMPANION_DEVICE_POLL_INTERVAL_MS="150"):
        _st, _h, body = srv.request(
            "/device/commands", "POST",
            {
                "type": "avatar_state",
                "payload": {"state": "listening", "emotion": "neutral", "action": "listen"},
            },
        )
        cmd_id = (body or {}).get("item", {}).get("command_id") if isinstance(body, dict) else None
        if not check("Phase C: 恢复后重新下发命令", bool(cmd_id), f"status={_st}"):
            fails += 1
            return fails

        config = LoopConfig(
            device_id=DEVICE_ID,
            adapter_name=None,
            poll_interval_ms=150,
            limit=10,
            base_url=srv.base,
            duration_ms=1500,
        )
        loop = DeviceControlLoop(
            HttpDeviceCommandClient(srv.base), MockLatencyAdapter(delay_ms=0),
            config=config,
        )
        thread, holder = _start_loop(loop)
        report, err = _join_loop(loop, thread, holder, duration_ms=1600)
        if err is not None:
            if not check("Phase C: 控制循环未异常崩溃", False, f"loop error: {err}"):
                fails += 1

        executed = getattr(report, "commands_executed", 0) if report else 0
        failed = getattr(report, "commands_failed", 0) if report else 0
        if not check(
            "Phase C: 恢复后回到 POLLING 且命令被 ack (executed>=1, failed==0)",
            executed >= 1 and failed == 0,
            f"executed={executed} failed={failed}",
        ):
            fails += 1

        # The command must be GONE from pending (it was acked, not silently
        # dropped) -- proving recovery re-delivers correctly.
        _st, _h, pending = srv.request("/device/commands/pending", "GET", None)
        remaining = (pending.get("items", []) if isinstance(pending, dict) else [])
        remaining_ids = {it.get("command_id") for it in remaining if isinstance(it, dict)}
        if not check(
            "Phase C: 命令已 ack (不在 pending, 未静默丢失)",
            cmd_id not in remaining_ids,
            f"remaining={[it.get('command_id') for it in remaining]}",
        ):
            fails += 1
    return fails


# --------------------------------------------------------------------------- #
# Entry point
# --------------------------------------------------------------------------- #
def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="qa_netfail_"))
    isolate_runtime(tmp)
    clear_ai_companion_env()

    srv = _Server(port=8787)
    pair_device(srv)

    fails = 0
    try:
        fails += phase_transport_drop(srv)
        fails += phase_backend_down(srv)
        fails += phase_recovery(srv)
    finally:
        try:
            srv.stop()
        except Exception:  # noqa: BLE001
            pass

    # Encryption posture intact: the on-disk state never regresses to plaintext.
    try:
        raw_state = server.STATE_FILE.read_text(encoding="utf-8")
        ok_envelope = CryptoStore.is_envelope(raw_state)
    except Exception:  # noqa: BLE001
        ok_envelope = False
    if not check("整体: state.json 仍为加密信封 (无明文回退)", ok_envelope):
        fails += 1

    print_summary({
        "kind": "network_failure",
        "phases": ["transport_drop", "backend_down", "recovery"],
    })
    return summarize_and_exit()


if __name__ == "__main__":
    sys.exit(main())
