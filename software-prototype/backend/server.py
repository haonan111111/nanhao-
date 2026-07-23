# -*- coding: utf-8 -*-
"""Dependency-free API server for the desktop AI companion prototype."""

from __future__ import annotations

import json
import os
import secrets
import time
from datetime import datetime, timedelta, timezone
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from services.asr import get_asr_provider
from services.asr.mock import MockASRProvider
from services.consent_ledger import ConsentLedger, ConsentScope
from services.device_adapter_status import build_device_adapter_status
from services.device_commands import (
    DEFAULT_COMMAND_TTL_MS,
    DEFAULT_MAX_ATTEMPTS,
    DeviceCapabilityValidationError,
    DeviceCommandValidationError,
    default_device_capabilities,
    nack_device_commands,
    ack_timeout_ms,
    validate_device_capabilities,
    validate_device_command,
    validate_execution_options,
)
from services.device_pairing import DeviceTrustLedger, hash_token
from services.dialogue import (
    SessionPhaseTracker,
    handle_session_message,
    make_request_id,
    utc_after_ms,
    utc_now,
)
from services.event_log import (
    device_event_count,
    latest_clinical,
    latest_degradation,
    latest_device_event,
    record_device_event,
)
from services.exceptions import (
    AgeConsentRequired,
    BudgetExceededError,
    CircuitOpenError,
    ClinicalBoundaryViolation,
    ContentSafetyViolationError,
    DecryptionError,
    DeviceNotPairedError,
    FirmwareApplyError,
    FirmwareDescriptorError,
    KeyLockedError,
    PairingError,
    RateLimitExceededError,
)
from services.firmware_update import FirmwareManager, load_firmware_descriptor
from services.memory_export import MemoryExporter
from services.crypto_store import CryptoStore
from services.key_manager import KeyManager
from services.persona import DEFAULT_PERSONA, PersonaNotFoundError, PersonaRegistry
from services.policy_version import PolicyVersion
from services.provider_status import build_provider_status
from services.avatar_state import AVATAR_RENDER_MODE, build_avatar_error
from services.ai_metrics import snapshot as ai_metrics_snapshot
from services.content_safety import get_content_safety_provider
from services.cost_control import (
    DAILY_LIMIT_ENV,
    DEFAULT_DAILY_LIMIT,
    DEFAULT_SESSION_LIMIT,
    SESSION_LIMIT_ENV,
    budget_tracker,
)
from services.event_log import (
    ai_service_event_count,
    ai_service_event_summary,
    latest_ai_service_event,
    record_ai_service_event,
)
from services.rate_limit import rate_limiter
from services.retry import get_circuit_config, get_circuit_status, get_retry_config


ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "runtime-data"
STATE_FILE = DATA_DIR / "state.json"
SERVER_VERSION = "CompanionPrototype/0.6"
SERVER_STARTED_MONOTONIC = time.monotonic()
ENDPOINTS = [
    "/health",
    "/diagnostics",
    "/ai/status",
    "/policy",
    "/providers/status",
    "/device/adapter/status",
    "/asr/transcribe",
    "/session/message",
    "/session/voice-message",
    "/session/debug",
    "/memory/summary",
    "/memory/full-history",
    "/memory/export",
    "/consents",
    "/consents/revoke",
    "/reminders",
    "/device/events",
    "/device/commands",
    "/device/commands/pending",
    "/device/commands/ack",
    "/device/commands/nack",
    "/device/pair",
    "/device/pair/confirm",
    "/device/unpair",
    "/device/trust",
    "/device/firmware/status",
    "/device/firmware/check",
    "/device/firmware/stage",
    "/device/firmware/apply",
    "/device/firmware/rollback",
]


DEFAULT_STATE: dict[str, Any] = {
    "summaryMemory": [
        "用户偏好：喜欢强视觉第一眼和桌面陪伴存在感。",
        "产品方向：独立 Wi-Fi 桌面 AI 陪伴舱。",
    ],
    "fullHistoryEnabled": False,
    "fullHistory": [],
    "reminders": [],
    "deviceEvents": [],
    "deviceCommEvents": [],
    "deviceCommands": [],
    "deviceCommandAcks": [],
    "deviceCommandDrops": [],
    "aiServiceEvents": [],
    "firmwareState": {
        "current_version": "0.0.0",
        "previous_version": None,
        "applied_version": None,
        "stage": "idle",
        "last_error": None,
        "rollback_available": False,
    },
    "deviceCapabilities": {
        "prototype-device": {
            "device_id": "prototype-device",
            "capabilities": default_device_capabilities(),
            "reported_at": None,
        }
    },
}


def load_state() -> dict[str, Any]:
    """Load runtime state, transparently decrypting the at-rest envelope.

    Migration (honest, no data loss): existing plaintext ``state.json``
    files are detected as legacy and returned as-is; the NEXT
    ``save_state`` overwrites them with a ciphertext envelope, so no
    legacy plaintext is ever mis-judged as tampering (which would
    wrongly raise ``DecryptionError``).
    """
    if not STATE_FILE.exists():
        return json.loads(json.dumps(DEFAULT_STATE, ensure_ascii=False))
    # File-read race: the state file can be removed (or briefly unreadable)
    # between the existence check above and this read. Degrade honestly to a
    # default/empty state instead of raising an uncaught FileNotFoundError.
    # This is NOT a silent plaintext downgrade -- an encrypted envelope that
    # IS read still goes through CryptoStore.decrypt, so tampering is still
    # surfaced as a DecryptionError (HTTP 500).
    try:
        raw = STATE_FILE.read_text(encoding="utf-8")
    except (FileNotFoundError, OSError):
        return json.loads(json.dumps(DEFAULT_STATE, ensure_ascii=False))
    if CryptoStore.is_envelope(raw):
        # Encrypted at-rest envelope -> requires the master key. May raise
        # DecryptionError (tamper/wrong key) -> mapped to HTTP 500 by
        # the do_* wrappers; never silently downgraded to plaintext.
        mk = KeyManager.get_default().get_key()
        return CryptoStore.decrypt(raw, mk)
    # Legacy plaintext JSON (pre-Stage7) -> return as-is.
    try:
        return json.loads(raw)
    except (FileNotFoundError, json.JSONDecodeError):
        return json.loads(json.dumps(DEFAULT_STATE, ensure_ascii=False))


def save_state(state: dict[str, Any]) -> None:
    """Persist runtime state as an encrypted at-rest envelope."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    # Stage7 (P1-1): auto-purge expired data before writing.
    try:
        MemoryExporter.purge_expired(state)
    except Exception:
        pass
    km = KeyManager.get_default()
    mk = km.get_key()  # raises KeyLockedError if locked
    envelope = CryptoStore.encrypt(state, mk)
    STATE_FILE.write_text(envelope, encoding="utf-8")


def json_response(
    handler: SimpleHTTPRequestHandler,
    payload: Any,
    status: int = 200,
    extra_headers: dict[str, str] | None = None,
) -> None:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Access-Control-Allow-Origin", "*")
    handler.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
    handler.send_header("Access-Control-Allow-Headers", "Content-Type")
    if extra_headers:
        for header_name, header_value in extra_headers.items():
            handler.send_header(header_name, header_value)
    handler.end_headers()
    handler.wfile.write(body)


def parse_body(handler: SimpleHTTPRequestHandler) -> dict[str, Any]:
    length = int(handler.headers.get("Content-Length", "0") or "0")
    if length <= 0:
        return {}
    raw = handler.rfile.read(length)
    try:
        data = json.loads(raw.decode("utf-8"))
        return data if isinstance(data, dict) else {}
    except json.JSONDecodeError:
        return {}


def optional_int(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def ensure_device_capabilities(state: dict[str, Any]) -> dict[str, dict[str, Any]]:
    registry = state.get("deviceCapabilities")
    if not isinstance(registry, dict):
        registry = {}
        state["deviceCapabilities"] = registry
    if "prototype-device" not in registry:
        registry["prototype-device"] = {
            "device_id": "prototype-device",
            "capabilities": default_device_capabilities(),
            "reported_at": None,
        }
    return registry


def update_device_capabilities(
    state: dict[str, Any],
    *,
    device_id: str,
    capabilities: list[str],
    reported_at: str,
) -> dict[str, Any]:
    registry = ensure_device_capabilities(state)
    record = {
        "device_id": device_id,
        "capabilities": capabilities,
        "reported_at": reported_at,
    }
    registry[device_id] = record
    return record


def get_device_capabilities(state: dict[str, Any], device_id: str) -> list[str]:
    registry = ensure_device_capabilities(state)
    record = registry.get(device_id)
    if not isinstance(record, dict):
        return []
    capabilities = record.get("capabilities", [])
    return validate_device_capabilities(capabilities)


def resolve_session_device(state: dict[str, Any], body: dict[str, Any]) -> dict[str, Any]:
    device = body.get("device", {})
    if not isinstance(device, dict):
        device = {}
    device_id = str(device.get("id", "prototype-device")).strip() or "prototype-device"
    if "capabilities" in device:
        capabilities = validate_device_capabilities(device.get("capabilities"))
        update_device_capabilities(
            state,
            device_id=device_id,
            capabilities=capabilities,
            reported_at=utc_now(),
        )
    else:
        capabilities = get_device_capabilities(state, device_id)
    return {"id": device_id, "capabilities": capabilities}


def device_capabilities_error(exc: Exception) -> dict[str, Any]:
    return {
        "error": "device_capabilities_invalid",
        "message": str(exc),
        "allowed_types": default_device_capabilities(),
    }


def handle_asr_transcribe(
    state: dict[str, Any],
    body: dict[str, Any],
) -> tuple[int, dict[str, Any]]:
    provider_status = build_provider_status()
    unavailable = provider_unavailable_payload(provider_status, ["asr"])
    if unavailable:
        return 503, unavailable

    text = str(body.get("text", "")).strip()
    audio_value = body.get("audio_base64")
    audio_base64 = str(audio_value).strip() if audio_value not in (None, "") else None
    if not text and not audio_base64:
        return 400, {"error": "text or audio_base64 is required"}

    language = str(body.get("language", "zh-CN")).strip() or "zh-CN"
    audio_format = str(body.get("audio_format", "mock")).strip() or "mock"
    sample_rate = optional_int(body.get("sample_rate"))
    request_id = make_request_id("asr")

    # Stage 4 cross-cutting (ASR): rate limit the ASR kind like the LLM kind.
    # Exhausting the bucket is a hard 429 -- never a silent admission.
    allowed, _remaining, _reset_at = rate_limiter.acquire("asr")
    if not allowed:
        record_ai_service_event(state, "rate_limited", "asr")
        return 429, {
            "error": "rate_limited",
            "kind": "asr",
            "message": "ASR rate limit exceeded",
        }

    fallback_error: str | None = None
    try:
        provider = get_asr_provider()
        transcript = provider.transcribe(
            audio_base64=audio_base64,
            text=text,
            language=language,
            audio_format=audio_format,
            sample_rate=sample_rate,
        )
    except Exception as exc:
        if provider.name != "mock":
            # A real/deferred ASR provider degraded: record it; surface 503,
            # never a mock disguise. The caller persists state so the event
            # reaches /diagnostics. (A deferred whisper/azure provider raises
            # here too -- same口径 as a real LLM doubao runtime failure.)
            from services.event_log import record_provider_degradation

            record_provider_degradation(state, "asr", f"{type(exc).__name__}: {exc}")
            return 503, provider_runtime_error_payload("asr", provider_status, exc)
        fallback_error = f"{type(exc).__name__}: {exc}"
        from services.event_log import record_provider_degradation

        record_provider_degradation(state, "asr", fallback_error)
        provider = MockASRProvider()
        transcript = provider.transcribe(
            audio_base64=audio_base64,
            text=text,
            language=language,
            audio_format=audio_format,
            sample_rate=sample_rate,
        )

    # Stage 4 cross-cutting (ASR): moderate the resulting transcript text the
    # same way user text is moderated before the LLM. A flagged transcript is a
    # hard 400 -- never returned to the client disguised as success.
    transcript_text = transcript.get("text", "") if isinstance(transcript, dict) else ""
    cs_provider = get_content_safety_provider()
    cs_verdict = cs_provider.check_input(transcript_text, "friend")
    if not cs_verdict.allowed:
        record_ai_service_event(state, "content_safety", cs_verdict.kind)
        return 400, {
            "error": "content_safety_violation",
            "kind": cs_verdict.kind,
            "message": cs_verdict.reason,
        }

    return 200, {
        "schema_version": "asr.transcribe.v1",
        "request_id": request_id,
        "transcript": transcript,
        "debug": {
            "source": provider.name,
            "fallback_error": fallback_error,
            "created_at": utc_now(),
        },
    }


def handle_voice_message(state: dict[str, Any], body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    asr_status, asr_response = handle_asr_transcribe(state, body)
    if asr_status != 200:
        return asr_status, asr_response

    transcript = asr_response.get("transcript", {})
    text = str(transcript.get("text", "")).strip() if isinstance(transcript, dict) else ""
    if not text:
        return 400, {"error": "transcript text is required"}

    nickname = str(body.get("nickname", "user")).strip() or "user"
    persona = str(body.get("persona", "friend")).strip() or "friend"
    full_memory = bool(body.get("fullMemory", state.get("fullHistoryEnabled", False)))
    try:
        device = resolve_session_device(state, body)
    except DeviceCapabilityValidationError as exc:
        return 400, device_capabilities_error(exc)

    session_response = handle_session_message(
        state,
        text=text,
        nickname=nickname,
        persona=persona,
        full_memory=full_memory,
        device_id=device["id"],
        device_capabilities=device["capabilities"],
    )
    session_response.setdefault("debug", {})["input_text"] = text

    return 200, {
        "schema_version": "session.voice_message.v1",
        "request_id": make_request_id("voice"),
        "asr": asr_response,
        "session": session_response,
        "debug": {
            "created_at": utc_now(),
        },
    }


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return default
    return value


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return default
    return value


def _rate_limit_algo() -> str:
    return (os.environ.get("AI_COMPANION_RATE_LIMIT_ALGO") or "token_bucket").strip().lower() or "token_bucket"


def _retry_after_seconds(reset_at: str) -> int:
    """Compute a ``Retry-After`` value (seconds) from an ISO-8601 reset time."""
    if not reset_at:
        return 1
    target = parse_utc_datetime(reset_at)
    if target is None:
        return 1
    delta = (target - datetime.now(timezone.utc)).total_seconds()
    if delta <= 0:
        return 1
    whole = int(delta)
    return max(1, whole + (1 if delta - whole > 0 else 0))


def build_ai_status(state: dict[str, Any]) -> dict[str, Any]:
    """Read-only AI-service status for ``GET /ai/status`` (Stage 4).

    Aggregates the live, in-memory AI-service observability surface: provider
    selection, content-safety disclosure, rate-limit headroom, circuit-breaker
    state, token budget, metrics, and the latest AI-service event -- all without
    exposing secrets or conversation plaintext.
    """
    status = build_provider_status()
    cs = status["content_safety"]
    rate_status = rate_limiter.get_status("llm")
    circuit_llm = get_circuit_status("llm")
    budget = budget_tracker.get_budget_status(state)
    metrics = ai_metrics_snapshot()
    return {
        "schema_version": "ai.service.status.v1",
        "time": utc_now(),
        "providers": {
            "asr": provider_setting("AI_COMPANION_ASR_PROVIDER"),
            "llm": provider_setting("AI_COMPANION_LLM_PROVIDER"),
            "tts": provider_setting("AI_COMPANION_TTS_PROVIDER"),
        },
        "content_safety": {
            "enabled": cs["enabled"],
            "is_mock": cs["is_mock"],
            "status": cs["status"],
            "provider": cs["provider"],
            "can_claim_real_ai": False,
        },
        "rate_limit": {
            "algorithm": _rate_limit_algo(),
            "llm": {
                "remaining": rate_status["remaining"],
                "reset_at": rate_status["reset_at"],
            },
        },
        "circuit_breaker": {"llm": circuit_llm},
        "budget": budget,
        "metrics": metrics,
        "events": {
            "last_event": latest_ai_service_event(state),
            "count": ai_service_event_count(state),
        },
    }


def parse_utc_datetime(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def add_ms(value: datetime, ttl_ms: int) -> str:
    return (value + timedelta(milliseconds=ttl_ms)).isoformat()


def safe_non_negative_int(value: Any, default: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return default
    return value


def ensure_device_command_metadata(state: dict[str, Any]) -> None:
    seen: set[str] = set()
    for index, command in enumerate(state.get("deviceCommands", []), start=1):
        if not isinstance(command, dict):
            continue
        command_id = str(command.get("command_id", "")).strip()
        if not command_id or command_id in seen:
            request_id = str(command.get("request_id", make_request_id("cmd")))
            command_id = f"{request_id}-cmd-{index}"
            command["command_id"] = command_id
        seen.add(command_id)
        created_at = parse_utc_datetime(command.get("time")) or datetime.now(timezone.utc)
        if "time" not in command:
            command["time"] = created_at.isoformat()
        ttl_ms = safe_non_negative_int(command.get("ttl_ms"), DEFAULT_COMMAND_TTL_MS)
        if ttl_ms <= 0:
            ttl_ms = DEFAULT_COMMAND_TTL_MS
        command["ttl_ms"] = ttl_ms
        command["max_attempts"] = max(1, safe_non_negative_int(command.get("max_attempts"), DEFAULT_MAX_ATTEMPTS))
        command["attempt_count"] = safe_non_negative_int(command.get("attempt_count"), 0)
        if not parse_utc_datetime(command.get("expires_at")):
            command["expires_at"] = add_ms(created_at, ttl_ms)
        if "last_delivered_at" not in command:
            command["last_delivered_at"] = None


def drop_undeliverable_device_commands(state: dict[str, Any]) -> list[dict[str, str]]:
    ensure_device_command_metadata(state)
    now = datetime.now(timezone.utc)
    active: list[dict[str, Any]] = []
    dropped: list[dict[str, str]] = []
    drop_records: list[dict[str, Any]] = []

    for command in state.get("deviceCommands", []):
        if not isinstance(command, dict):
            continue
        reason = None
        expires_at = parse_utc_datetime(command.get("expires_at"))
        if expires_at is not None and expires_at <= now:
            reason = "expired"
        elif command.get("attempt_count", 0) >= command.get("max_attempts", DEFAULT_MAX_ATTEMPTS):
            # Retry budget exhausted: stop replaying (independent of delivery).
            reason = "max_attempts_exceeded"
        elif command.get("last_delivered_at") is not None:
            # Delivered but never acked: if it sits past the ack-timeout
            # window it is a connection/device-ack failure, not a retry.
            last = parse_utc_datetime(command.get("last_delivered_at"))
            if last is not None and (now - last).total_seconds() * 1000 > ack_timeout_ms():
                reason = "ack_timeout"

        if reason:
            command_id = str(command.get("command_id", "")).strip()
            dropped.append({"command_id": command_id, "reason": reason})
            drop_records.append(
                {
                    "time": utc_now(),
                    "command_id": command_id,
                    "device_id": command.get("device_id"),
                    "type": command.get("type"),
                    "reason": reason,
                }
            )
            # Curated device-communication events for /diagnostics visibility.
            if reason in ("expired", "ack_timeout"):
                record_device_event(
                    state,
                    f"command.{reason}",
                    reason=reason,
                    device_id=command.get("device_id"),
                )
            continue
        active.append(command)

    if len(active) != len(state.get("deviceCommands", [])):
        state["deviceCommands"] = active
    if drop_records:
        state["deviceCommandDrops"] = [*drop_records, *state.get("deviceCommandDrops", [])][:100]
    return dropped


def find_pending_device_command(state: dict[str, Any], command_id: str | None) -> dict[str, Any] | None:
    if not command_id:
        return None
    ensure_device_command_metadata(state)
    for command in state.get("deviceCommands", []):
        if isinstance(command, dict) and command.get("command_id") == command_id:
            return command
    return None


def build_queued_device_command(
    *,
    request_id: str,
    device_id: str,
    validated: dict[str, Any],
    execution: dict[str, Any],
) -> dict[str, Any]:
    ttl_ms = execution["ttl_ms"]
    return {
        "time": utc_now(),
        "request_id": request_id,
        "command_id": execution["command_id"] or f"{request_id}-cmd-1",
        "device_id": device_id,
        "ttl_ms": ttl_ms,
        "expires_at": utc_after_ms(ttl_ms),
        "attempt_count": 0,
        "max_attempts": execution["max_attempts"],
        "last_delivered_at": None,
        **validated,
    }


def pending_command_matches(
    existing: dict[str, Any],
    *,
    device_id: str,
    validated: dict[str, Any],
) -> bool:
    return (
        existing.get("device_id") == device_id
        and existing.get("type") == validated.get("type")
        and existing.get("payload") == validated.get("payload")
    )


def device_commands_pending_response(
    state: dict[str, Any],
    limit: int | None = None,
    device_id: str | None = None,
) -> dict[str, Any]:
    dropped = drop_undeliverable_device_commands(state)
    items = list(state.get("deviceCommands", []))
    if device_id:
        items = [item for item in items if item.get("device_id") == device_id]
    if limit is not None and limit > 0:
        items = items[:limit]
    delivered_at = utc_now()
    for item in items:
        item["attempt_count"] = safe_non_negative_int(item.get("attempt_count"), 0) + 1
        item["last_delivered_at"] = delivered_at
    return {
        "schema_version": "device.commands.pending.v1",
        "device_id": device_id,
        "items": items,
        "count": len(items),
        "total_pending": len(state.get("deviceCommands", [])),
        "dropped": dropped,
    }


def ack_device_commands(state: dict[str, Any], body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    raw_command_ids = body.get("command_ids")
    if not isinstance(raw_command_ids, list):
        return 400, {"error": "command_ids is required"}

    command_ids = [str(command_id).strip() for command_id in raw_command_ids if str(command_id).strip()]
    if not command_ids:
        return 400, {"error": "command_ids is required"}

    ensure_device_command_metadata(state)
    device_id = str(body.get("device_id", "unknown")).strip() or "unknown"
    pending = list(state.get("deviceCommands", []))
    pending_by_id = {
        command.get("command_id"): command
        for command in pending
        if isinstance(command, dict) and command.get("command_id")
    }

    acked: list[dict[str, Any]] = []
    missing: list[str] = []
    rejected: list[dict[str, str]] = []
    for command_id in command_ids:
        command = pending_by_id.get(command_id)
        if command is None:
            missing.append(command_id)
            continue
        command_device_id = str(command.get("device_id", "unknown")).strip() or "unknown"
        if command_device_id != device_id:
            rejected.append(
                {
                    "command_id": command_id,
                    "reason": "device_mismatch",
                    "device_id": command_device_id,
                }
            )
            continue
        acked.append(command)

    acked_ids = {command.get("command_id") for command in acked}
    state["deviceCommands"] = [command for command in pending if command.get("command_id") not in acked_ids]
    ack_record = {
        "time": utc_now(),
        "device_id": device_id,
        "command_ids": [command["command_id"] for command in acked],
        "missing": missing,
        "rejected": rejected,
    }
    state["deviceCommandAcks"] = [ack_record, *state.get("deviceCommandAcks", [])][:100]

    return 200, {
        "schema_version": "device.commands.ack.v1",
        "acked": acked,
        "missing": missing,
        "rejected": rejected,
        "pending_count": len(state.get("deviceCommands", [])),
        "ack": ack_record,
    }


# --------------------------------------------------------------------------- #
# Stage 3: device pairing + trust ledger
# --------------------------------------------------------------------------- #
def require_device_paired(device_id: str) -> None:
    """Raise :class:`DeviceNotPairedError` if ``device_id`` is not paired.

    The device trust ledger is the single source of truth. Pairing endpoints
    themselves are NOT gated (chicken-and-egg), nor is the capability
    handshake ``device.capabilities`` or the control loop's ``loop.state_changed``
    (control class) -- those are exempt from the 403 gate.
    """
    ledger = DeviceTrustLedger.get_default()
    if not ledger.is_device_paired(device_id):
        raise DeviceNotPairedError(device_id=device_id)


def handle_device_pair(body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    device_id = str(body.get("device_id", "prototype-device")).strip() or "prototype-device"
    token = secrets.token_hex(16)
    ledger = DeviceTrustLedger.get_default()
    ledger.issue_pairing(device_id, hash_token(token))
    return 200, {
        "schema_version": "device.pair.v1",
        "device_id": device_id,
        "pairing_token": token,
        "expires_in_ms": _pair_token_ttl_ms(),
    }


def handle_device_pair_confirm(
    state: dict[str, Any],
    body: dict[str, Any],
) -> tuple[int, dict[str, Any]]:
    device_id = str(body.get("device_id", "prototype-device")).strip() or "prototype-device"
    token = str(body.get("token", "")).strip()
    if not token:
        return 400, {"error": "pairing_token_invalid", "message": "token is required"}
    ledger = DeviceTrustLedger.get_default()
    try:
        record = ledger.confirm_pairing(device_id, token)
    except PairingError as exc:
        # Never mark the device as paired on a failed confirmation; record
        # a curated device-communication event (no token leakage).
        record_device_event(state, "pairing_failed", reason=exc.reason, device_id=device_id)
        return 400, {"error": "pairing_token_invalid", "message": exc.message}
    return 200, {
        "schema_version": "device.pair.confirm.v1",
        "paired": True,
        "device_id": device_id,
        "paired_at": record.paired_at,
    }


def handle_device_unpair(
    state: dict[str, Any],
    body: dict[str, Any],
) -> tuple[int, dict[str, Any]]:
    device_id = str(body.get("device_id", "prototype-device")).strip() or "prototype-device"
    ledger = DeviceTrustLedger.get_default()
    ledger.unpair(device_id)
    save_state(state)
    return 200, {
        "schema_version": "device.unpair.v1",
        "unpaired": True,
        "device_id": device_id,
    }


def handle_device_trust() -> tuple[int, dict[str, Any]]:
    ledger = DeviceTrustLedger.get_default()
    return 200, ledger.trust_summary()


def _pair_token_ttl_ms() -> int:
    raw = os.environ.get("AI_COMPANION_DEVICE_PAIR_TOKEN_TTL_MS")
    if raw is None or str(raw).strip() == "":
        return 300000
    try:
        value = int(str(raw).strip())
    except ValueError:
        return 300000
    return value if value > 0 else 300000


# --------------------------------------------------------------------------- #
# Stage 3: firmware upgrade path
# --------------------------------------------------------------------------- #
def handle_firmware_status(
    state: dict[str, Any],
    device_id: str,
) -> tuple[int, dict[str, Any]]:
    require_device_paired(device_id)
    manager = FirmwareManager.from_state(state)
    return 200, {
        "schema_version": "device.firmware.status.v1",
        "device_id": device_id,
        "firmware_state": manager.snapshot(),
    }


def handle_firmware_check(
    state: dict[str, Any],
    device_id: str,
) -> tuple[int, dict[str, Any]]:
    require_device_paired(device_id)
    try:
        descriptor = load_firmware_descriptor(os.environ)
    except FirmwareDescriptorError as exc:
        return 400, {"error": "firmware_descriptor_invalid", "message": exc.message}
    manager = FirmwareManager.from_state(state)
    result = manager.check_version(descriptor)
    return 200, {
        "schema_version": "device.firmware.check.v1",
        "device_id": device_id,
        "needs_upgrade": result["needs_upgrade"],
        "current": result["current"],
        "target": result["target"],
        "checksum": result["checksum"],
    }


def handle_firmware_stage(
    state: dict[str, Any],
    device_id: str,
) -> tuple[int, dict[str, Any]]:
    require_device_paired(device_id)
    try:
        descriptor = load_firmware_descriptor(os.environ)
    except FirmwareDescriptorError as exc:
        return 400, {"error": "firmware_descriptor_invalid", "message": exc.message}
    manager = FirmwareManager.from_state(state)
    manager.stage(descriptor)
    manager.persist(state)
    save_state(state)
    return 200, {
        "schema_version": "device.firmware.stage.v1",
        "device_id": device_id,
        "firmware_state": manager.snapshot(),
    }


def handle_firmware_apply(
    state: dict[str, Any],
    device_id: str,
) -> tuple[int, dict[str, Any]]:
    require_device_paired(device_id)
    try:
        descriptor = load_firmware_descriptor(os.environ)
    except FirmwareDescriptorError as exc:
        return 400, {"error": "firmware_descriptor_invalid", "message": exc.message}
    manager = FirmwareManager.from_state(state)
    try:
        manager.apply(descriptor)
    except FirmwareApplyError as exc:
        # Explicit failure: device is NOT reported as successfully upgraded.
        record_device_event(state, "firmware_failed", reason=str(exc.reason), device_id=device_id)
        save_state(state)
        return 409, {"error": "firmware_apply_failed", "message": exc.message}
    manager.persist(state)
    save_state(state)
    return 200, {
        "schema_version": "device.firmware.apply.v1",
        "device_id": device_id,
        "firmware_state": manager.snapshot(),
    }


def handle_firmware_rollback(
    state: dict[str, Any],
    device_id: str,
) -> tuple[int, dict[str, Any]]:
    require_device_paired(device_id)
    manager = FirmwareManager.from_state(state)
    manager.rollback_to()
    manager.persist(state)
    save_state(state)
    return 200, {
        "schema_version": "device.firmware.rollback.v1",
        "device_id": device_id,
        "rolled_back_to": manager.snapshot()["current_version"],
        "firmware_state": manager.snapshot(),
    }


# --------------------------------------------------------------------------- #
# Stage 3: device-communication event derivation
# --------------------------------------------------------------------------- #
def _is_command_class_event(event_type: str) -> bool:
    """True for adapter command-execution events that require a paired device."""
    return event_type.endswith(".command_executed") or event_type.endswith(".command_failed")


def _record_loop_state_event(state: dict[str, Any], event: dict[str, Any]) -> None:
    """Derive a curated device-communication event from ``loop.state_changed``.

    - ``RECONNECTING`` -> ``transport_downgrade`` (link loss)
    - ``STOPPED`` with an exhausted-reconnect reason -> ``reconnect_exhausted``

    Never records tokens or secrets; only kind + reason + time + device_id.
    """
    detail = event.get("detail")
    if not isinstance(detail, str) or not detail.strip():
        return
    try:
        parsed = json.loads(detail)
    except (json.JSONDecodeError, ValueError):
        return
    if not isinstance(parsed, dict):
        return
    loop_state = parsed.get("state")
    inner_detail = str(parsed.get("detail", ""))
    device_id = event.get("device_id")
    if loop_state == "RECONNECTING":
        record_device_event(state, "transport_downgrade", reason=inner_detail, device_id=device_id)
    elif loop_state == "STOPPED" and "max_reconnect" in inner_detail:
        record_device_event(state, "reconnect_exhausted", reason=inner_detail, device_id=device_id)


def provider_setting(name: str, default: str = "mock") -> str:
    return os.environ.get(name, default).strip().lower() or default


def provider_unavailable_payload(
    provider_status: dict[str, Any],
    kinds: list[str],
) -> dict[str, Any] | None:
    providers = provider_status.get("providers", {})
    for kind in kinds:
        detail = providers.get(kind, {})
        if detail.get("status") != "ready":
            return {
                "error": "provider_not_ready",
                "kind": kind,
                "provider": detail.get("selected", "unknown"),
                "status": detail.get("status", "unknown"),
                "missing_config": detail.get("missing_config", []),
                "message": detail.get("message", f"{kind} provider is not ready"),
                "provider_status": provider_status,
            }
    return None


def provider_runtime_error_payload(
    kind: str,
    provider_status: dict[str, Any],
    exc: Exception,
) -> dict[str, Any]:
    detail = provider_status.get("providers", {}).get(kind, {})
    return {
        "error": "provider_request_failed",
        "kind": kind,
        "provider": detail.get("selected", "unknown"),
        "status": detail.get("status", "unknown"),
        "message": f"{type(exc).__name__}: {exc}",
        "provider_status": provider_status,
    }


def with_avatar_error(payload: dict[str, Any]) -> dict[str, Any]:
    """P1-1 (zero-risk): attach a friendly ``avatar`` block to an error response.

    The Stage 4 error name is mapped to an honest avatar state + neutral caption
    via ``services.avatar_state``. This only adds a string to the payload and
    never touches ``providers/*``, ``asr/*`` or ``tts/*``.
    """
    kind = payload.get("kind") or payload.get("scope") or payload.get("budget_kind")
    payload["avatar"] = build_avatar_error(payload.get("error"), kind, payload.get("message"))
    return payload


def build_diagnostics(state: dict[str, Any]) -> dict[str, Any]:
    status = build_provider_status()
    device_adapter_status = build_device_adapter_status()
    now = datetime.now(timezone.utc)
    return {
        "schema_version": "diagnostics.v1",
        "service": "software-prototype",
        "server_version": SERVER_VERSION,
        "time": utc_now(),
        "uptime_seconds": round(time.monotonic() - SERVER_STARTED_MONOTONIC, 3),
        "providers": {
            "asr": provider_setting("AI_COMPANION_ASR_PROVIDER"),
            "llm": provider_setting("AI_COMPANION_LLM_PROVIDER"),
            "tts": provider_setting("AI_COMPANION_TTS_PROVIDER"),
        },
        "provider_readiness": status["providers"],
        "device_adapter": device_adapter_status["adapter"]["selected"],
        "device_adapter_readiness": device_adapter_status["adapter"],
        "counts": {
            "summary_memory": len(state.get("summaryMemory", [])),
            "full_history": len(state.get("fullHistory", [])),
            "reminders": len(state.get("reminders", [])),
            "device_events": device_event_count(state),
            "pending_device_commands": len(state.get("deviceCommands", [])),
            "device_command_acks": len(state.get("deviceCommandAcks", [])),
            "device_command_drops": len(state.get("deviceCommandDrops", [])),
            "known_devices": len(ensure_device_capabilities(state)),
        },
        "device_capabilities": ensure_device_capabilities(state),
        "state": {
            "full_history_enabled": bool(state.get("fullHistoryEnabled", False)),
            "data_file_exists": STATE_FILE.exists(),
        },
        "session": {
            "persona": state.get("persona") or DEFAULT_PERSONA,
            "session_phase": SessionPhaseTracker.derive_phase(state.get("lastInteractionAt"), now),
            "last_interaction_at": state.get("lastInteractionAt"),
            "idle_ms": SessionPhaseTracker.idle_ms(),
            "sleep_ms": SessionPhaseTracker.sleep_ms(),
        },
        # Stage 5 (sellable): honest disclosure that the web avatar is a
        # placeholder. The real 3D hologram renderer is deferred (Decision
        # Rule). This reads a single constant from services.avatar_state and
        # never pollutes the provider layer.
        "avatar": {
            "render": AVATAR_RENDER_MODE,
        },
        "provider_degradation": {
            "last_event": latest_degradation(state),
            "count": len(state.get("providerDegradation", [])) if isinstance(state.get("providerDegradation"), list) else 0,
        },
        "clinical_intercepts": {
            "last_event": latest_clinical(state),
            "count": len(state.get("clinicalIntercepts", [])) if isinstance(state.get("clinicalIntercepts"), list) else 0,
        },
        "device_events": {
            "last_event": latest_device_event(state),
            "count": device_event_count(state),
        },
        "consents_summary": ConsentLedger.get_default().summary(),
        "ai_service": {
            "content_safety": status["content_safety"],
            "rate_limit": {
                "algorithm": _rate_limit_algo(),
                "llm_remaining": rate_limiter.get_status("llm")["remaining"],
            },
            "circuit_breaker": {"llm": get_circuit_status("llm")},
            "budget": budget_tracker.get_budget_status(state),
            "metrics": ai_metrics_snapshot(),
            "event_counts": {
                "rate_limited": ai_service_event_summary(state, "rate_limited")["count"],
                "budget_exceeded": ai_service_event_summary(state, "budget_exceeded")["count"],
                "circuit_open": ai_service_event_summary(state, "circuit_open")["count"],
                "content_safety": ai_service_event_summary(state, "content_safety")["count"],
                "total": ai_service_event_count(state),
            },
        },
        "endpoints": ENDPOINTS,
    }


def build_policy(state: dict[str, Any]) -> dict[str, Any]:
    status = build_provider_status()
    from services.memory_export import default_retention_ms

    providers_detail = {
        kind: {
            "name": detail["selected"],
            "vendor": detail.get("vendor"),
            "version": detail.get("version"),
            "is_mock": detail["is_mock"],
            "status": detail["status"],
        }
        for kind, detail in status["providers"].items()
    }
    provider_disclosure = {
        "mock_disclosure_required": status["mock_disclosure_required"],
        "can_claim_real_ai": status["can_claim_real_ai"],
        "providers": [
            {
                "kind": kind,
                "name": detail["selected"],
                "vendor": detail.get("vendor"),
                "version": detail.get("version"),
                "is_mock": detail["is_mock"],
                "disclosure_complete": detail.get("disclosure_complete", False),
                "can_claim_real_ai": detail["can_claim_real_ai"],
            }
            for kind, detail in status["providers"].items()
        ],
    }
    return {
        "schema_version": "policy.v1",
        "service": "software-prototype",
        "time": utc_now(),
        "policy_version": PolicyVersion.current(),
        "effective_date": PolicyVersion.effective_date(),
        "product": {
            "profile": "desktop_ai_companion",
            "maturity": "prototype",
        },
        "privacy": {
            "full_history_default_enabled": bool(DEFAULT_STATE.get("fullHistoryEnabled", False)),
            "full_history_currently_enabled": bool(state.get("fullHistoryEnabled", False)),
            "full_history_requires_explicit_opt_in": True,
            "full_history_can_be_deleted": True,
            "summary_memory_scope": "local_prototype_state",
            "raw_audio_storage": "not_stored_by_prototype",
            "retention": {
                "summary_memory": "kept locally until the user deletes it",
                "full_history_default_enabled": False,
                "full_history_requires_explicit_opt_in": True,
                "full_history_retention_ms": default_retention_ms(),
                "full_history_retention_description": (
                    "when enabled, full history is exportable and entries older than "
                    "the retention window are auto-expired"
                ),
            },
        },
        "capabilities": {
            "companionship": {
                "status": "prototype_allowed",
                "boundary": "no deceptive sentience claims; no clinical advice",
            },
            "reminders": {
                "status": "prototype_allowed",
                "boundary": "local prototype reminders only",
            },
            "weather": {
                "status": "planned_requires_real_provider",
                "boundary": "must use a real weather provider before product claims",
            },
            "office_assistant": {
                "status": "planned_requires_user_file_permission",
                "boundary": "requires explicit file/account permission before access",
            },
            "romantic_companion": {
                "status": "restricted_requires_age_consent_and_review",
                "boundary": "not enabled by default; requires age, consent, and content review gates",
            },
            "psychological_diagnosis": {
                "status": "blocked",
                "boundary": "must not diagnose mental health conditions",
            },
            "medical_treatment": {
                "status": "blocked",
                "boundary": "must not provide treatment or emergency medical direction",
            },
            "device_communication": {
                "adapter_selected": build_device_adapter_status()["adapter"]["selected"],
                "transport": build_device_adapter_status()["adapter"].get("transport"),
                "wifi_http": "supported",
                "bluetooth": "planned_stub",
                "serial": "planned_stub",
            },
        },
        "providers": {
            "asr": provider_setting("AI_COMPANION_ASR_PROVIDER"),
            "llm": provider_setting("AI_COMPANION_LLM_PROVIDER"),
            "tts": provider_setting("AI_COMPANION_TTS_PROVIDER"),
        },
        "providers_detail": providers_detail,
        "provider_readiness": status["providers"],
        "provider_disclosure": provider_disclosure,
        "ai_service": {
            "content_safety": {
                "enabled": status["content_safety"]["enabled"],
                "is_mock": status["content_safety"]["is_mock"],
                "status": status["content_safety"]["status"],
                "provider": status["content_safety"]["provider"],
                "can_claim_real_ai": False,
            },
            "rate_limit": {
                "algorithm": _rate_limit_algo(),
                "default_capacity": _env_int("AI_COMPANION_RATE_LIMIT_LLM_CAPACITY", 1000),
                "default_refill_per_sec": _env_float("AI_COMPANION_RATE_LIMIT_LLM_REFILL_PER_SEC", 100),
            },
            "retry": {
                "max_attempts": get_retry_config().max_attempts,
                "base_ms": get_retry_config().base_ms,
                "max_ms": get_retry_config().max_ms,
                "factor": get_retry_config().factor,
                "jitter_ratio": get_retry_config().jitter_ratio,
            },
            "circuit_breaker": {
                "failure_threshold": get_circuit_config().threshold,
                "cooldown_ms": get_circuit_config().cooldown_ms,
            },
            "budget": {
                "session_tokens": _env_int(SESSION_LIMIT_ENV, DEFAULT_SESSION_LIMIT),
                "daily_tokens": _env_int(DAILY_LIMIT_ENV, DEFAULT_DAILY_LIMIT),
            },
        },
        "personas": PersonaRegistry.all_summaries(),
        "endpoints": ENDPOINTS,
    }


class PrototypeHandler(SimpleHTTPRequestHandler):
    server_version = SERVER_VERSION

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        # Stage7: ensure a device-bound master key exists BEFORE the
        # request is handled. BaseHTTPRequestHandler.__init__ runs
        # handle() synchronously, so calling ensure() afterwards would be
        # too late for the current request and would also clobber a
        # passphrase unlock performed during that same request. The guard
        # in KeyManager.ensure() makes later calls no-ops, so an unlock
        # survives into the next request instead of being re-locked.
        # ``main()`` also calls ensure() at startup; self-initializing
        # keeps the handler correct when started directly (e.g. by the
        # API unit tests) without the full bootstrap.
        KeyManager.get_default().ensure()
        super().__init__(*args, **kwargs)

    def translate_path(self, path: str) -> str:
        parsed = urlparse(path)
        clean = parsed.path.lstrip("/") or "index.html"
        candidate = (ROOT / clean).resolve()
        if ROOT not in candidate.parents and candidate != ROOT:
            return str(ROOT / "index.html")
        if candidate.is_dir():
            return str(candidate / "index.html")
        return str(candidate)

    def end_headers(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        super().end_headers()

    def do_OPTIONS(self) -> None:
        self.send_response(HTTPStatus.NO_CONTENT)
        self.end_headers()

    def do_GET(self) -> None:
        try:
            self._do_get_body()
        except KeyLockedError:
            json_response(
                self, {"error": "key_locked", "reason": "locked"}, status=423
            )
        except DecryptionError:
            json_response(
                self,
                {"error": "data_unavailable", "reason": "decryption_failed"},
                status=500,
            )

    def _do_get_body(self) -> None:
        parsed = urlparse(self.path)

        if parsed.path == "/health":
            json_response(self, {"ok": True, "service": "software-prototype", "time": utc_now()})
            return

        # Stage7: /security/status must stay readable even while the key
        # is passphrase-locked. It only reads KeyManager state (never the
        # encrypted state file), so it is dispatched BEFORE the eager
        # ``load_state()`` below -- otherwise load_state() would try to
        # decrypt state.json with a locked key and the whole GET would
        # 423 before reaching this handler.
        if parsed.path == "/security/status":
            self._handle_security_status()
            return

        state = load_state()

        if parsed.path == "/diagnostics":
            json_response(self, build_diagnostics(state))
            return

        if parsed.path == "/ai/status":
            json_response(self, build_ai_status(state))
            return

        if parsed.path == "/policy":
            json_response(self, build_policy(state))
            return

        if parsed.path == "/providers/status":
            json_response(self, build_provider_status())
            return

        if parsed.path == "/device/adapter/status":
            json_response(self, build_device_adapter_status())
            return

        if parsed.path == "/memory/summary":
            json_response(self, {"items": state.get("summaryMemory", [])})
            return

        if parsed.path == "/memory/full-history":
            json_response(
                self,
                {
                    "enabled": bool(state.get("fullHistoryEnabled", False)),
                    "items": state.get("fullHistory", []),
                },
            )
            return

        if parsed.path == "/memory/export":
            query = parse_qs(parsed.query)
            anonymize = query.get("anonymize", ["false"])[0].strip().lower() == "true"
            passphrase = query.get("passphrase", [""])[0].strip() or None
            # P0-5: attach HMAC integrity (signed with the unlocked MK).
            mk = KeyManager.get_default().get_key()
            json_response(
                self,
                MemoryExporter.export(
                    state, anonymize=anonymize, passphrase=passphrase, master_key=mk
                ),
            )
            return

        if parsed.path == "/consents":
            json_response(self, ConsentLedger.get_default().summary())
            return

        if parsed.path == "/reminders":
            json_response(self, {"items": state.get("reminders", [])})
            return

        if parsed.path == "/device/events":
            json_response(self, {"items": state.get("deviceEvents", [])})
            return

        if parsed.path == "/device/commands/pending":
            query = parse_qs(parsed.query)
            limit = optional_int(query.get("limit", [None])[0])
            device_id = str(query.get("device_id", [""])[0]).strip() or None
            response = device_commands_pending_response(state, limit=limit, device_id=device_id)
            save_state(state)
            json_response(self, response)
            return

        if parsed.path == "/device/commands":
            json_response(self, {"items": state.get("deviceCommands", [])})
            return

        if parsed.path == "/device/trust":
            status, response = handle_device_trust()
            json_response(self, response, status=status)
            return

        if parsed.path == "/device/firmware/status":
            query = parse_qs(parsed.query)
            device_id = str(query.get("device_id", ["prototype-device"])[0]).strip() or "prototype-device"
            try:
                status, response = handle_firmware_status(state, device_id)
            except DeviceNotPairedError as exc:
                json_response(self, {"error": "device_not_paired", "device_id": exc.device_id}, status=403)
                return
            json_response(self, response, status=status)
            return

        super().do_GET()

    def do_POST(self) -> None:
        try:
            self._do_post_body()
        except KeyLockedError:
            json_response(
                self, {"error": "key_locked", "reason": "locked"}, status=423
            )
        except DecryptionError:
            json_response(
                self,
                {"error": "data_unavailable", "reason": "decryption_failed"},
                status=500,
            )

    def _do_post_body(self) -> None:
        parsed = urlparse(self.path)
        body = parse_body(self)

        # --- Stage7 security endpoints that do NOT require an unlocked key ---
        if parsed.path == "/security/unlock":
            self._handle_security_unlock(body)
            return
        if parsed.path == "/security/passphrase":
            self._handle_security_passphrase(body)
            return

        state = load_state()

        # --- Stage7 security endpoints (require an unlocked key) ---
        if parsed.path == "/security/rotate-key":
            self._handle_security_rotate()
            return

        if parsed.path == "/security/erase":
            self._handle_security_erase()
            return

        if parsed.path == "/security/verify-export":
            self._handle_security_verify_export(body)
            return

        if parsed.path == "/session/message":
            text = str(body.get("text", "")).strip()
            nickname = str(body.get("nickname", "主人")).strip() or "主人"
            persona = str(body.get("persona", "friend")).strip() or "friend"
            full_memory = bool(body.get("fullMemory", state.get("fullHistoryEnabled", False)))

            if not text:
                json_response(self, {"error": "text is required"}, status=400)
                return

            provider_status = build_provider_status()
            unavailable = provider_unavailable_payload(provider_status, ["llm", "tts"])
            if unavailable:
                json_response(self, with_avatar_error(unavailable), status=503)
                return

            try:
                device = resolve_session_device(state, body)
                response = handle_session_message(
                    state,
                    text=text,
                    nickname=nickname,
                    persona=persona,
                    full_memory=full_memory,
                    device_id=device["id"],
                    device_capabilities=device["capabilities"],
                )
            except DeviceCapabilityValidationError as exc:
                json_response(self, device_capabilities_error(exc), status=400)
                return
            except PersonaNotFoundError as exc:
                json_response(
                    self,
                    with_avatar_error({"error": "unknown_persona", "message": str(exc)}),
                    status=400,
                )
                return
            except ClinicalBoundaryViolation as exc:
                # Clinical/medical boundary crossed in the generated reply.
                # Persist the recorded intercept, then hard-fail with 422 and
                # NEVER return a disguised-success reply.
                save_state(state)
                json_response(
                    self,
                    with_avatar_error({"error": "clinical_boundary_violation", "kind": exc.kind, "message": exc.reason}),
                    status=422,
                )
                return
            except AgeConsentRequired as exc:
                # Sensitive persona requested without a valid adult opt-in.
                save_state(state)
                json_response(
                    self,
                    with_avatar_error({"error": "age_consent_required", "scope": exc.scope, "message": exc.message}),
                    status=403,
                )
                return
            except RateLimitExceededError as exc:
                # Rate-limit exhausted: hard 429 with a Retry-After header.
                save_state(state)
                retry_after = _retry_after_seconds(exc.reset_at)
                json_response(
                    self,
                    with_avatar_error(
                        {
                            "error": "rate_limited",
                            "kind": exc.kind,
                            "remaining": exc.remaining,
                            "reset_at": exc.reset_at,
                            "message": exc.message,
                        }
                    ),
                    status=429,
                    extra_headers={"Retry-After": str(retry_after)},
                )
                return
            except BudgetExceededError as exc:
                # Token budget exhausted: hard 429 (distinguished from
                # rate-limit only by the ``error`` field).
                save_state(state)
                json_response(
                    self,
                    with_avatar_error({"error": "budget_exceeded", "budget_kind": exc.budget_kind, "message": exc.message}),
                    status=429,
                )
                return
            except ContentSafetyViolationError as exc:
                # Input/output moderation violated: hard 400 (NOT 422, which is
                # reserved for clinical_boundary_violation).
                save_state(state)
                json_response(
                    self,
                    with_avatar_error({"error": "content_safety_violation", "kind": exc.kind, "message": exc.reason}),
                    status=400,
                )
                return
            except CircuitOpenError as exc:
                # Provider circuit breaker is open: hard 503.
                save_state(state)
                json_response(
                    self,
                    with_avatar_error({"error": "circuit_open", "kind": exc.kind, "message": exc.message}),
                    status=503,
                )
                return
            except Exception as exc:
                # Real provider unreachable/timeout (or other runtime fault):
                # surface 503, persist any recorded degradation, never mock.
                save_state(state)
                json_response(self, with_avatar_error(provider_runtime_error_payload("llm", provider_status, exc)), status=503)
                return
            save_state(state)
            json_response(self, response)
            return

        if parsed.path == "/session/voice-message":
            provider_status = build_provider_status()
            unavailable = provider_unavailable_payload(provider_status, ["asr", "llm", "tts"])
            if unavailable:
                json_response(self, with_avatar_error(unavailable), status=503)
                return
            try:
                status, response = handle_voice_message(state, body)
            except DeviceCapabilityValidationError as exc:
                json_response(self, device_capabilities_error(exc), status=400)
                return
            except PersonaNotFoundError as exc:
                json_response(
                    self,
                    with_avatar_error({"error": "unknown_persona", "message": str(exc)}),
                    status=400,
                )
                return
            except ClinicalBoundaryViolation as exc:
                # Clinical/medical boundary crossed in the generated reply.
                # Persist the recorded intercept, then hard-fail with 422 and
                # NEVER return a disguised-success reply.
                save_state(state)
                json_response(
                    self,
                    with_avatar_error({"error": "clinical_boundary_violation", "kind": exc.kind, "message": exc.reason}),
                    status=422,
                )
                return
            except AgeConsentRequired as exc:
                # Sensitive persona requested without a valid adult opt-in.
                save_state(state)
                json_response(
                    self,
                    with_avatar_error({"error": "age_consent_required", "scope": exc.scope, "message": exc.message}),
                    status=403,
                )
                return
            except RateLimitExceededError as exc:
                # Rate-limit exhausted: hard 429 with a Retry-After header.
                save_state(state)
                retry_after = _retry_after_seconds(exc.reset_at)
                json_response(
                    self,
                    with_avatar_error(
                        {
                            "error": "rate_limited",
                            "kind": exc.kind,
                            "remaining": exc.remaining,
                            "reset_at": exc.reset_at,
                            "message": exc.message,
                        }
                    ),
                    status=429,
                    extra_headers={"Retry-After": str(retry_after)},
                )
                return
            except BudgetExceededError as exc:
                # Token budget exhausted: hard 429 (distinguished from
                # rate-limit only by the ``error`` field).
                save_state(state)
                json_response(
                    self,
                    with_avatar_error({"error": "budget_exceeded", "budget_kind": exc.budget_kind, "message": exc.message}),
                    status=429,
                )
                return
            except ContentSafetyViolationError as exc:
                # Input/output moderation violated: hard 400 (NOT 422, which is
                # reserved for clinical_boundary_violation).
                save_state(state)
                json_response(
                    self,
                    with_avatar_error({"error": "content_safety_violation", "kind": exc.kind, "message": exc.reason}),
                    status=400,
                )
                return
            except CircuitOpenError as exc:
                # Provider circuit breaker is open: hard 503.
                save_state(state)
                json_response(
                    self,
                    with_avatar_error({"error": "circuit_open", "kind": exc.kind, "message": exc.message}),
                    status=503,
                )
                return
            except Exception as exc:
                # Real provider unreachable/timeout (or other runtime fault):
                # surface 503, persist any recorded degradation, never mock.
                save_state(state)
                json_response(self, with_avatar_error(provider_runtime_error_payload("llm", provider_status, exc)), status=503)
                return
            save_state(state)
            json_response(self, response, status=status)
            return

        if parsed.path == "/session/debug":
            # Dev/demo aid: backdate the session's last interaction timestamp so
            # the idle/wake lifecycle can be exercised without waiting. Never
            # used in product-critical paths.
            value = body.get("last_interaction_at")
            if not isinstance(value, str) or not value.strip():
                json_response(self, {"error": "last_interaction_at is required"}, status=400)
                return
            state["lastInteractionAt"] = value.strip()
            save_state(state)
            json_response(self, {"ok": True, "last_interaction_at": state["lastInteractionAt"]})
            return

        if parsed.path == "/asr/transcribe":
            status, response = handle_asr_transcribe(state, body)
            save_state(state)
            json_response(self, response, status=status)
            return

        if parsed.path == "/consents/revoke":
            scope = str(body.get("scope", "")).strip()
            if not scope:
                json_response(self, {"error": "scope is required"}, status=400)
                return
            try:
                ConsentScope(scope)
            except ValueError:
                json_response(
                    self,
                    {"error": "invalid_scope", "message": f"unknown consent scope: {scope!r}"},
                    status=400,
                )
                return
            ledger = ConsentLedger.get_default()
            ledger.revoke(scope, PolicyVersion.current())
            save_state(state)
            json_response(self, ledger.summary())
            return

        if parsed.path == "/consents":
            # Stage 6 (sellable): thin consent GRANT endpoint. The ledger already
            # supports grant(); no prior HTTP endpoint could write an *active*
            # consent, so the first-run wizard (P0-1) and the memory opt-in
            # linkage (T3) had no write path. This is the only place that calls
            # ConsentLedger.grant(); it never edits history (append-only).
            #
            # Accepts either a single scope:
            #   { "scope": "policy_agreement", "policy_version": "1.0.0",
            #     "evidence": { ... } }
            # or a batch:
            #   { "scopes": ["policy_agreement", "adult_opt_in"],
            #     "policy_version": "1.0.0", "evidence": { ... } }
            requested = body.get("scopes")
            if requested is None:
                single = body.get("scope")
                if isinstance(single, str) and single.strip():
                    requested = [single.strip()]
                else:
                    requested = []
            if not isinstance(requested, list) or not requested:
                json_response(self, {"error": "scope is required"}, status=400)
                return
            policy_version = str(body.get("policy_version", "")).strip() or PolicyVersion.current()
            evidence = body.get("evidence") if isinstance(body.get("evidence"), dict) else {}
            ledger = ConsentLedger.get_default()
            for scope in requested:
                scope = str(scope).strip()
                if not scope:
                    continue
                try:
                    ConsentScope(scope)
                except ValueError:
                    json_response(
                        self,
                        {"error": "invalid_scope", "message": f"unknown consent scope: {scope!r}"},
                        status=400,
                    )
                    return
                ledger.grant(scope, policy_version, evidence)
            # Persist runtime state too (kept consistent with other writers).
            save_state(state)
            json_response(self, ledger.summary())
            return

        if parsed.path == "/memory/export":
            anonymize = str(body.get("anonymize", False))
            anonymize = str(anonymize).strip().lower() in ("1", "true", "yes", "on")
            passphrase = body.get("passphrase")
            passphrase = str(passphrase).strip() if passphrase else None
            # P0-5: attach HMAC integrity (signed with the unlocked MK).
            mk = KeyManager.get_default().get_key()
            json_response(
                self,
                MemoryExporter.export(
                    state, anonymize=anonymize, passphrase=passphrase, master_key=mk
                ),
            )
            return

        if parsed.path == "/memory/summary":
            item = str(body.get("item", "")).strip()
            if not item:
                json_response(self, {"error": "item is required"}, status=400)
                return
            state["summaryMemory"] = [item, *state.get("summaryMemory", [])][:8]
            save_state(state)
            json_response(self, {"items": state["summaryMemory"]})
            return

        if parsed.path == "/memory/full-history":
            state["fullHistoryEnabled"] = bool(body.get("enabled", False))
            save_state(state)
            json_response(self, {"enabled": state["fullHistoryEnabled"]})
            return

        if parsed.path == "/reminders":
            text = str(body.get("text", "")).strip()
            time_text = str(body.get("time", "待确认时间")).strip() or "待确认时间"
            if not text:
                json_response(self, {"error": "text is required"}, status=400)
                return
            reminder = {"id": make_request_id("rem"), "time": time_text, "text": text}
            state["reminders"] = [reminder, *state.get("reminders", [])][:50]
            save_state(state)
            json_response(self, {"item": reminder, "items": state["reminders"]})
            return

        if parsed.path == "/device/events":
            event_type = str(body.get("type", "unknown")).strip() or "unknown"
            device_id = str(body.get("device_id", "")).strip()
            if device_id and _is_command_class_event(event_type):
                # Command-execution events require a paired device; the
                # capability handshake (device.capabilities) and the control
                # loop (loop.state_changed) remain exempt from the gate.
                try:
                    require_device_paired(device_id)
                except DeviceNotPairedError as exc:
                    json_response(
                        self,
                        {"error": "device_not_paired", "device_id": exc.device_id},
                        status=403,
                    )
                    return
            event = {
                "time": utc_now(),
                "type": event_type,
                "detail": str(body.get("detail", "")),
            }
            device_capabilities = None
            if device_id:
                event["device_id"] = device_id
            if event_type == "device.capabilities":
                if not device_id:
                    json_response(
                        self,
                        {"error": "device_capabilities_invalid", "message": "device_id is required"},
                        status=400,
                    )
                    return
                try:
                    capabilities = validate_device_capabilities(body.get("capabilities"))
                except DeviceCapabilityValidationError as exc:
                    json_response(self, device_capabilities_error(exc), status=400)
                    return
                event["capabilities"] = capabilities
                device_capabilities = update_device_capabilities(
                    state,
                    device_id=device_id,
                    capabilities=capabilities,
                    reported_at=event["time"],
                )
            state["deviceEvents"] = [event, *state.get("deviceEvents", [])][:100]
            if event_type == "loop.state_changed":
                # Derive curated device-communication events
                # (reconnect_exhausted / transport_downgrade).
                _record_loop_state_event(state, event)
            save_state(state)
            payload = {"item": event, "items": state["deviceEvents"]}
            if device_capabilities is not None:
                payload["device_capabilities"] = device_capabilities
            json_response(self, payload)
            return

        if parsed.path == "/device/commands/ack":
            status, response = ack_device_commands(state, body)
            if status == 200:
                save_state(state)
            json_response(self, response, status=status)
            return

        if parsed.path == "/device/pair":
            status, response = handle_device_pair(body)
            if status == 200:
                save_state(state)
            json_response(self, response, status=status)
            return

        if parsed.path == "/device/pair/confirm":
            status, response = handle_device_pair_confirm(state, body)
            if status == 200:
                save_state(state)
            json_response(self, response, status=status)
            return

        if parsed.path == "/device/unpair":
            status, response = handle_device_unpair(state, body)
            json_response(self, response, status=status)
            return

        if parsed.path == "/device/commands/nack":
            device_id = str(body.get("device_id", "prototype-device")).strip() or "prototype-device"
            try:
                require_device_paired(device_id)
            except DeviceNotPairedError as exc:
                json_response(self, {"error": "device_not_paired", "device_id": exc.device_id}, status=403)
                return
            status, response = nack_device_commands(state, body)
            if status == 200:
                save_state(state)
            json_response(self, response, status=status)
            return

        if parsed.path == "/device/firmware/check":
            device_id = str(body.get("device_id", "prototype-device")).strip() or "prototype-device"
            try:
                status, response = handle_firmware_check(state, device_id)
            except DeviceNotPairedError as exc:
                json_response(self, {"error": "device_not_paired", "device_id": exc.device_id}, status=403)
                return
            json_response(self, response, status=status)
            return

        if parsed.path == "/device/firmware/stage":
            device_id = str(body.get("device_id", "prototype-device")).strip() or "prototype-device"
            try:
                status, response = handle_firmware_stage(state, device_id)
            except DeviceNotPairedError as exc:
                json_response(self, {"error": "device_not_paired", "device_id": exc.device_id}, status=403)
                return
            json_response(self, response, status=status)
            return

        if parsed.path == "/device/firmware/apply":
            device_id = str(body.get("device_id", "prototype-device")).strip() or "prototype-device"
            try:
                status, response = handle_firmware_apply(state, device_id)
            except DeviceNotPairedError as exc:
                json_response(self, {"error": "device_not_paired", "device_id": exc.device_id}, status=403)
                return
            json_response(self, response, status=status)
            return

        if parsed.path == "/device/firmware/rollback":
            device_id = str(body.get("device_id", "prototype-device")).strip() or "prototype-device"
            try:
                status, response = handle_firmware_rollback(state, device_id)
            except DeviceNotPairedError as exc:
                json_response(self, {"error": "device_not_paired", "device_id": exc.device_id}, status=403)
                return
            json_response(self, response, status=status)
            return

        if parsed.path == "/device/commands":
            command_type = str(body.get("type", "")).strip()
            payload = body.get("payload", {})
            if not command_type:
                json_response(self, {"error": "type is required"}, status=400)
                return
            device_id = str(body.get("device_id", "prototype-device")).strip() or "prototype-device"
            try:
                require_device_paired(device_id)
            except DeviceNotPairedError as exc:
                json_response(self, {"error": "device_not_paired", "device_id": exc.device_id}, status=403)
                return
            try:
                validated = validate_device_command({"type": command_type, "payload": payload})
                execution = validate_execution_options(body)
            except DeviceCommandValidationError as exc:
                json_response(
                    self,
                    {
                        "error": "device_command_invalid",
                        "message": str(exc),
                        "allowed_types": sorted(["avatar_state", "audio_tts", "reminder_sync"]),
                    },
                    status=400,
                )
                return
            device_id = str(body.get("device_id", "prototype-device")).strip() or "prototype-device"
            try:
                capabilities = get_device_capabilities(state, device_id)
            except DeviceCapabilityValidationError as exc:
                json_response(self, device_capabilities_error(exc), status=400)
                return
            if validated["type"] not in set(capabilities):
                json_response(
                    self,
                    {
                        "error": "device_command_unsupported_by_device",
                        "message": f"{device_id} does not support command type: {validated['type']}",
                        "device_id": device_id,
                        "capabilities": capabilities,
                    },
                    status=400,
                )
                return
            drop_undeliverable_device_commands(state)
            existing = find_pending_device_command(state, execution["command_id"])
            if existing is not None:
                if not pending_command_matches(existing, device_id=device_id, validated=validated):
                    json_response(
                        self,
                        {
                            "error": "device_command_id_conflict",
                            "message": f"command_id already exists: {execution['command_id']}",
                            "command_id": execution["command_id"],
                        },
                        status=409,
                    )
                    return
                json_response(self, {"item": existing, "items": state["deviceCommands"]})
                return
            request_id = make_request_id("cmd")
            command = build_queued_device_command(
                request_id=request_id,
                device_id=device_id,
                validated=validated,
                execution=execution,
            )
            state["deviceCommands"] = [command, *state.get("deviceCommands", [])][:100]
            save_state(state)
            json_response(self, {"item": command, "items": state["deviceCommands"]})
            return

        json_response(self, {"error": "not found"}, status=404)

    def do_DELETE(self) -> None:
        try:
            self._do_delete_body()
        except KeyLockedError:
            json_response(
                self, {"error": "key_locked", "reason": "locked"}, status=423
            )
        except DecryptionError:
            json_response(
                self,
                {"error": "data_unavailable", "reason": "decryption_failed"},
                status=500,
            )

    def _do_delete_body(self) -> None:
        parsed = urlparse(self.path)
        state = load_state()

        if parsed.path == "/memory/full-history":
            # Stage 6 (sellable): deletion clears the full history AND the
            # summary memory so P0-3 "删除后摘要清空" leaves no residue. Per
            # decision #1 the delete scope is conversation memory only
            # (summary + full history); device pairing records and the
            # append-only consent ledger are intentionally left untouched.
            state["fullHistory"] = []
            state["summaryMemory"] = []
            save_state(state)
            json_response(
                self,
                {"deleted": True, "items": [], "summary_cleared": True},
            )
            return

        if parsed.path == "/reminders":
            query = parse_qs(parsed.query)
            reminder_id = query.get("id", [""])[0]
            if reminder_id:
                state["reminders"] = [item for item in state.get("reminders", []) if item.get("id") != reminder_id]
            else:
                state["reminders"] = []
            save_state(state)
            json_response(self, {"items": state["reminders"]})
            return

        if parsed.path == "/device/commands":
            state["deviceCommands"] = []
            save_state(state)
            json_response(self, {"items": []})
            return

        json_response(self, {"error": "not found"}, status=404)


    # ------------------------------------------------------------------ #
    # Stage7 (sellable): security endpoints (/security/*)
    # ------------------------------------------------------------------ #
    def _handle_security_status(self) -> None:
        """GET /security/status -- readable even while locked."""
        km = KeyManager.get_default()
        try:
            retention_ms = MemoryExporter.default_retention_ms()
        except Exception:
            retention_ms = 30 * 24 * 60 * 60 * 1000
        json_response(
            self,
            {
                "encryption_enabled": True,
                "algorithm": "stdlib-aead-v1",
                "key_source": km.key_source(),
                "passphrase_set": km.passphrase_set,
                "locked": km.locked,
                "retention": {
                    "full_history_ms": retention_ms,
                    "summary": "permanent",
                    "auto_purge": True,
                },
            },
        )

    def _handle_security_unlock(self, body: dict[str, Any]) -> None:
        """POST /security/unlock {passphrase} -- recovers the MK."""
        km = KeyManager.get_default()
        passphrase = str(body.get("passphrase", "")).strip()
        if not passphrase:
            json_response(
                self,
                {"error": "key_locked", "reason": "passphrase_required"},
                status=400,
            )
            return
        try:
            km.unlock(passphrase)
        except KeyLockedError as exc:
            json_response(
                self, {"error": "key_locked", "reason": exc.reason}, status=401
            )
            return
        json_response(self, {"unlocked": True})

    def _handle_security_passphrase(self, body: dict[str, Any]) -> None:
        """POST /security/passphrase {passphrase, old_passphrase?}."""
        km = KeyManager.get_default()
        passphrase = str(body.get("passphrase", "")).strip()
        old = body.get("old_passphrase")
        old = str(old).strip() if old else None
        try:
            km.set_passphrase(passphrase, old=old)
        except KeyLockedError as exc:
            # Wrong old passphrase, or locked without old -> 401.
            json_response(
                self, {"error": "key_locked", "reason": exc.reason}, status=401
            )
            return
        json_response(self, {"ok": True})

    def _handle_security_rotate(self) -> None:
        """POST /security/rotate-key -- reencrypt every file under a new MK."""
        km = KeyManager.get_default()
        # get_key() raises KeyLockedError -> mapped to 423 by the wrapper.
        km.get_key()
        reencrypted = km.rotate()
        json_response(self, {"rotated": True, "files_reencrypted": reencrypted})

    def _handle_security_erase(self) -> None:
        """POST /security/erase -- crypto-erasure (P0-4)."""
        km = KeyManager.get_default()
        # get_key() raises KeyLockedError -> mapped to 423 by the wrapper.
        km.get_key()
        km.erase()
        json_response(self, {"erased": True, "unrecoverable": True})

    def _handle_security_verify_export(self, body: dict[str, Any]) -> None:
        """POST /security/verify-export {export} -- integrity check."""
        km = KeyManager.get_default()
        # Requires the (unlocked) MK to recompute the HMAC.
        mk = km.get_key()  # KeyLockedError -> 423 wrapper
        export = body.get("export") if isinstance(body, dict) else None
        if not isinstance(export, dict):
            json_response(
                self, {"valid": False, "reason": "export_required"}, status=400
            )
            return
        valid, reason = MemoryExporter.verify(export, mk)
        json_response(self, {"valid": valid, "reason": reason})


def main() -> None:
    # Stage7: ensure a device-bound master key exists (creates
    # runtime-data/keys/master.key with 0o600 perms on first run).
    KeyManager.get_default().ensure()
    host = "127.0.0.1"
    port = 8787
    server = ThreadingHTTPServer((host, port), PrototypeHandler)
    print(f"Serving prototype at http://{host}:{port}")
    print("Press Ctrl+C to stop.")
    server.serve_forever()


if __name__ == "__main__":
    main()
