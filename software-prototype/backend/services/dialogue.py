# -*- coding: utf-8 -*-
"""Dialogue orchestration for the desktop AI companion prototype.

This module owns the response protocol. Replacing the mock rules with a real
LLM provider should happen here, not in the HTTP server.

Stage 4 additions (cross-cutting AI-service orchestration, applied ONLY around
the provider call -- the ``providers/*`` entity methods are never modified):
- persona resolution through ``services.persona.PersonaRegistry`` (unknown
  personas raise ``PersonaNotFoundError`` before any provider call);
- a post-provider whitelist check so a real provider's out-of-contract reply is
  an explicit error instead of silent coercion;
- a lazy ``SessionPhaseTracker`` that derives ``awake``/``idle``/``sleeping``
  from ``state["lastInteractionAt"]`` (no background thread);
- wake orchestration: an idle/sleeping session forces ``avatar_state="waking"``
  and a lightweight greeting injected by this layer.
- Stage 4 AI-service cross-cutting: rate limit -> budget precheck -> content
  safety (input) -> retry/circuit breaker -> provider -> content safety (output)
  -> metrics -> budget add -> clinical guard. The "real provider failure -> 503
  + degradation, never a silent mock success" semantic is preserved.
"""

from __future__ import annotations

import os
import re
import time
from datetime import datetime, timedelta, timezone
from itertools import count
from typing import Any

from services.ai_metrics import record_error, record_request, record_tokens
from services.avatar_state import build_avatar_state
from services.clinical_guard import ClinicalGuard
from services.consent_ledger import ConsentLedger, ConsentScope
from services.content_safety import (
    ContentSafetyViolationError,
    get_content_safety_provider,
)
from services.cost_control import budget_tracker, estimate_tokens
from services.device_commands import (
    filter_supported_device_commands,
    validate_device_command,
    validate_execution_options,
)
from services.event_log import (
    record_ai_service_event,
    record_clinical_intercept,
    record_provider_degradation,
)
from services.exceptions import (
    AgeConsentRequired,
    CircuitOpenError,
    ClinicalBoundaryViolation,
    RateLimitExceededError,
    BudgetExceededError,
)
from services.memory_export import MemoryExporter, default_retention_ms
from services.persona import DEFAULT_PERSONA, PersonaNotFoundError, PersonaProfile, PersonaRegistry
from services.providers import get_llm_provider
from services.providers.mock import MockLLMProvider
from services.rate_limit import rate_limiter
from services.retry import with_provider_call
from services.tts import get_tts_provider
from services.tts.mock import MockTTSProvider


SCHEMA_VERSION = "session.message.v1"
_REQUEST_COUNTER = count()

HOME_RE = re.compile(r"回来|回家|宝宝")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def utc_after_ms(ttl_ms: int) -> str:
    return (datetime.now(timezone.utc) + timedelta(milliseconds=ttl_ms)).isoformat()


def make_request_id(prefix: str = "msg") -> str:
    return f"{prefix}-{time.time_ns()}-{next(_REQUEST_COUNTER)}"


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return default
    if value < 0:
        return default
    return value


def _parse_iso_utc(value: str) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


class SessionPhaseTracker:
    """Lazily derive the session phase from the last interaction timestamp.

    There is no background thread. The phase is computed on demand (when a
    message arrives or when ``/diagnostics`` is read) from
    ``now - lastInteractionAt`` against the idle/sleep thresholds.
    """

    IDLE_MS_DEFAULT = 60000
    SLEEP_MS_DEFAULT = 300000
    PHASES = ("awake", "idle", "sleeping")

    @staticmethod
    def idle_ms() -> int:
        return _env_int("AI_COMPANION_SESSION_IDLE_MS", SessionPhaseTracker.IDLE_MS_DEFAULT)

    @staticmethod
    def sleep_ms() -> int:
        value = _env_int("AI_COMPANION_SESSION_SLEEP_MS", SessionPhaseTracker.SLEEP_MS_DEFAULT)
        # The sleep threshold must be strictly greater than the idle threshold.
        if value <= SessionPhaseTracker.idle_ms():
            return SessionPhaseTracker.SLEEP_MS_DEFAULT
        return value

    @staticmethod
    def derive_phase(last_interaction_at: str | None, now: datetime) -> str:
        if not last_interaction_at:
            return "awake"
        last = _parse_iso_utc(last_interaction_at)
        if last is None:
            return "awake"
        idle_ms = SessionPhaseTracker.idle_ms()
        sleep_ms = SessionPhaseTracker.sleep_ms()
        delta_ms = (now - last).total_seconds() * 1000.0
        if delta_ms >= sleep_ms:
            return "sleeping"
        if delta_ms >= idle_ms:
            return "idle"
        return "awake"


def maybe_capture_reminder(text: str) -> dict[str, str] | None:
    import re

    if not re.search(r"提醒|闹钟|待办", text):
        return None
    match = re.search(r"(今天|明天|今晚|明晚|周末|[0-9]{1,2}\s*点)", text)
    time_text = match.group(0) if match else "待确认时间"
    clean_text = re.sub(r"提醒我|提醒|闹钟|待办", "", text).strip() or text
    return {"id": make_request_id("rem"), "time": time_text, "text": clean_text}


def maybe_update_memory(state: dict[str, Any], text: str) -> str | None:
    import re

    if not re.search(r"喜欢|记住|我叫|以后|偏好", text):
        return None
    memory = f"用户确认信息：{text}"
    state["summaryMemory"] = [memory, *state.get("summaryMemory", [])][:8]
    return memory


def build_safety(persona: str) -> dict[str, Any]:
    notes: list[str] = []
    if persona == "intimate":
        notes.append("adult_opt_in_required")
    return {
        "mode": persona,
        "level": "normal",
        "notes": notes,
    }


def build_device_commands(
    reply: dict[str, Any],
    reminders: list[dict[str, Any]],
    audio: dict[str, Any],
    *,
    avatar_state: str = "speaking",
) -> list[dict[str, Any]]:
    commands: list[dict[str, Any]] = [
        {
            "type": "avatar_state",
            "payload": {
                "state": avatar_state,
                "emotion": reply["emotion"],
                "action": reply["action"],
            },
        },
        {
            "type": "audio_tts",
            "payload": {
                "text": reply["tts_text"],
                "voice": audio.get("voice", "default"),
                "mode": audio.get("mode", "mock"),
                "provider": audio.get("provider", "unknown"),
                "audio_url": audio.get("audio_url"),
                "audio_base64": audio.get("audio_base64"),
                "mime_type": audio.get("mime_type"),
                "duration_ms": audio.get("duration_ms"),
            },
        },
    ]
    if reminders:
        commands.append(
            {
                "type": "reminder_sync",
                "payload": {"items": reminders},
            }
        )
    return commands


def _derive_avatar_state(phase: str, text: str) -> str:
    """Derive the authoritative terminal avatar state from phase + text.

    - A message arriving while the session is ``idle``/``sleeping`` and matching
      the homecoming hook returns ``"homecoming"`` (rise + wave; provider
      text/action are kept untouched).
    - A message arriving while ``idle``/``sleeping`` (no homecoming) returns
      ``"waking"``.
    - Otherwise returns ``"speaking"``.

    The web ``avatar.state`` and the device ``avatar_state`` command are built
    from the same value, so both channels stay in lockstep.
    """
    if phase in ("idle", "sleeping"):
        if HOME_RE.search(text):
            return "homecoming"
        return "waking"
    return "speaking"


def queue_device_commands(
    state: dict[str, Any],
    request_id: str,
    commands: list[dict[str, Any]],
    *,
    device_id: str,
    capabilities: list[str],
) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    supported_commands, skipped_commands = filter_supported_device_commands(commands, capabilities)
    queued: list[dict[str, Any]] = []
    for index, command in enumerate(supported_commands, start=1):
        validated = validate_device_command(command)
        execution = validate_execution_options(command)
        ttl_ms = execution["ttl_ms"]
        validated["command_id"] = execution["command_id"] or f"{request_id}-cmd-{index}"
        queued.append(
            {
                "time": utc_now(),
                "request_id": request_id,
                "device_id": device_id,
                "ttl_ms": ttl_ms,
                "expires_at": utc_after_ms(ttl_ms),
                "attempt_count": 0,
                "max_attempts": execution["max_attempts"],
                "last_delivered_at": None,
                **validated,
            }
        )
    state["deviceCommands"] = [*queued, *state.get("deviceCommands", [])][:100]
    return queued, skipped_commands


def build_session_response(
    *,
    request_id: str,
    reply: dict[str, Any],
    persona: str,
    provider_name: str,
    fallback_error: str | None,
    tts_provider_name: str,
    tts_fallback_error: str | None,
    memory_ops: list[dict[str, Any]],
    tool_calls: list[dict[str, Any]],
    device_commands: list[dict[str, Any]],
    skipped_device_commands: list[dict[str, Any]],
    device: dict[str, Any],
    state: dict[str, Any],
    avatar_state: str = "speaking",
) -> dict[str, Any]:
    # The top-level ``avatar`` block is the single source of truth shared with
    # the device ``avatar_state`` command (web and device channels stay in
    # lockstep). Its ``state`` value equals the device command payload state.
    avatar = build_avatar_state(
        state=avatar_state,
        emotion=reply["emotion"],
        action=reply["action"],
        reason=None,
    )
    return {
        "schema_version": SCHEMA_VERSION,
        "request_id": request_id,
        "reply": {
            "text": reply["text"],
            "tts_text": reply["tts_text"],
            "display_text": reply["display_text"],
            "intent": reply["intent"],
            "emotion": reply["emotion"],
            "action": reply["action"],
            "safety": build_safety(persona),
        },
        "avatar": avatar,
        "memory_ops": memory_ops,
        "tool_calls": tool_calls,
        "device_commands": device_commands,
        "skipped_device_commands": skipped_device_commands,
        "device": device,
        "state": {
            "summary_memory": state.get("summaryMemory", []),
            "full_history_enabled": bool(state.get("fullHistoryEnabled", False)),
            "full_history_count": len(state.get("fullHistory", [])),
            "reminders": state.get("reminders", []),
        },
        "debug": {
            "source": provider_name,
            "fallback_error": fallback_error,
            "tts_source": tts_provider_name,
            "tts_fallback_error": tts_fallback_error,
            "created_at": utc_now(),
        },
    }


def _validate_reply_within_persona(reply: dict[str, Any], profile: PersonaProfile) -> None:
    """Raise ``ValueError`` if the provider reply escapes the persona whitelist.

    This makes a real provider's out-of-contract reply an explicit error instead
    of silent coercion. For the mock provider this always passes because the
    mock only emits whitelisted actions/emotions.
    """
    action = reply.get("action")
    emotion = reply.get("emotion")
    if not profile.is_allowed_action(action):
        raise ValueError(
            f"reply action {action!r} is not allowed by persona {profile.name!r}; "
            f"allowed actions: {sorted(profile.allowed_actions)}"
        )
    if not profile.is_allowed_emotion(emotion):
        raise ValueError(
            f"reply emotion {emotion!r} is not allowed by persona {profile.name!r}; "
            f"allowed emotions: {sorted(profile.allowed_emotions)}"
        )


def handle_session_message(
    state: dict[str, Any],
    *,
    text: str,
    nickname: str,
    persona: str,
    full_memory: bool,
    device_id: str,
    device_capabilities: list[str],
) -> dict[str, Any]:
    request_id = make_request_id()
    # Resolve the persona up front. Unknown personas raise PersonaNotFoundError,
    # which the HTTP server maps to HTTP 400 (no silent fallback to "friend").
    profile = PersonaRegistry.get(persona)

    # Age/consent gate: sensitive personas (e.g. intimate) require a valid,
    # current-version adult opt-in consent. This runs BEFORE the provider so a
    # missing consent never reaches the model (no silent fallback).
    if profile.requires_age_consent():
        ledger = ConsentLedger.get_default()
        if not ledger.has_active_consent(ConsentScope.ADULT_OPT_IN.value):
            raise AgeConsentRequired(scope=ConsentScope.ADULT_OPT_IN.value)

    now = datetime.now(timezone.utc)
    phase = SessionPhaseTracker.derive_phase(state.get("lastInteractionAt"), now)

    provider = get_llm_provider()

    # ------------------------------------------------------------------ #
    # Stage 4: cross-cutting AI-service orchestration (wrap ONLY the call).
    # Order: rate_limit -> budget precheck -> content safety (input) ->
    # retry/circuit -> provider -> content safety (output) -> metrics ->
    # budget add -> (clinical guard below).
    # ------------------------------------------------------------------ #
    start_ts = time.monotonic()
    in_tokens = estimate_tokens(text)

    # 1) Rate limit (per provider kind).
    allowed, remaining, reset_at = rate_limiter.acquire("llm")
    if not allowed:
        record_ai_service_event(state, "rate_limited", "llm")
        from services.ai_metrics import record_rate_limited

        record_rate_limited()
        ai_metrics_record_error(start_ts)
        raise RateLimitExceededError(kind="llm", remaining=remaining, reset_at=reset_at)

    # 2) Budget precheck (no tokens consumed yet).
    budget_allowed, budget_kind = budget_tracker.check_budget(state, in_tokens, 0)
    if not budget_allowed:
        record_ai_service_event(state, "budget_exceeded", budget_kind)
        from services.ai_metrics import record_budget_exceeded

        record_budget_exceeded()
        ai_metrics_record_error(start_ts)
        raise BudgetExceededError(budget_kind=budget_kind)

    # 3) Content safety: input moderation (before the provider).
    cs_provider = get_content_safety_provider()
    input_verdict = cs_provider.check_input(text, persona)
    if not input_verdict.allowed:
        record_ai_service_event(state, "content_safety", input_verdict.kind)
        ai_metrics_record_error(start_ts)
        raise ContentSafetyViolationError(kind=input_verdict.kind, reason=input_verdict.reason)

    # 4) Provider call wrapped with retry + circuit breaker.
    fallback_error: str | None = None
    try:
        reply = with_provider_call(
            "llm",
            lambda: provider.generate(
                text=text,
                nickname=nickname,
                persona=persona,
                summary_memory=list(state.get("summaryMemory", [])),
            ),
        )
    except CircuitOpenError as exc:
        record_ai_service_event(state, "circuit_open", exc.kind)
        from services.ai_metrics import record_circuit_open

        record_circuit_open()
        ai_metrics_record_error(start_ts)
        raise
    except Exception as exc:  # noqa: BLE001
        # Real provider degraded: record it (no silent mock success), then
        # surface the failure. Mock provider failure falls back to mock.
        if provider.name != "mock":
            record_provider_degradation(state, "llm", f"{type(exc).__name__}: {exc}")
            ai_metrics_record_error(start_ts)
            raise
        fallback_error = f"{type(exc).__name__}: {exc}"
        record_provider_degradation(state, "llm", fallback_error)
        provider = MockLLMProvider()
        reply = provider.generate(
            text=text,
            nickname=nickname,
            persona=persona,
            summary_memory=list(state.get("summaryMemory", [])),
        )

    # 5) Content safety: output moderation (before clinical guard).
    output_verdict = cs_provider.check_output(reply.get("text", ""), persona)
    if not output_verdict.allowed:
        record_ai_service_event(state, "content_safety", output_verdict.kind)
        ai_metrics_record_error(start_ts)
        raise ContentSafetyViolationError(kind=output_verdict.kind, reason=output_verdict.reason)

    # 6) Record metrics + consume budget.
    out_tokens = estimate_tokens(reply.get("text", ""))
    latency_ms = (time.monotonic() - start_ts) * 1000
    record_request(latency_ms)
    record_tokens(in_tokens, out_tokens)
    budget_tracker.add_usage(state, in_tokens, out_tokens)

    # Enforce the persona whitelist on the provider reply: a real provider
    # returning an out-of-whitelist action/emotion is an explicit error.
    _validate_reply_within_persona(reply, profile)

    # Clinical/medical boundary gate (orchestration-layer single point). This
    # covers BOTH the mock provider and any real provider (e.g. Doubao) because
    # it inspects the generated reply, never the provider name. A violation is a
    # hard error: the reply is never returned (no disguised success).
    clinical_guard = ClinicalGuard.from_env()
    verdict = clinical_guard.evaluate(reply, persona)
    if verdict.violated:
        record_clinical_intercept(state, verdict.kind, persona, verdict.reason)
        raise ClinicalBoundaryViolation(kind=verdict.kind, reason=verdict.reason)

    tts_provider = get_tts_provider()
    tts_fallback_error: str | None = None
    try:
        audio = tts_provider.synthesize(
            text=reply["tts_text"],
            voice="default",
            emotion=reply["emotion"],
        )
    except Exception as exc:
        if tts_provider.name != "mock":
            # A real TTS provider degraded: record it, never disguise success.
            record_provider_degradation(state, "tts", f"{type(exc).__name__}: {exc}")
            raise
        tts_fallback_error = f"{type(exc).__name__}: {exc}"
        tts_provider = MockTTSProvider()
        audio = tts_provider.synthesize(
            text=reply["tts_text"],
            voice="default",
            emotion=reply["emotion"],
        )

    memory_ops: list[dict[str, Any]] = []
    tool_calls: list[dict[str, Any]] = []

    reminder = maybe_capture_reminder(text)
    if reminder:
        state["reminders"] = [reminder, *state.get("reminders", [])][:50]
        tool_calls.append(
            {
                "type": "reminder.create",
                "status": "created",
                "payload": reminder,
            }
        )

    memory_update = maybe_update_memory(state, text)
    if memory_update:
        memory_ops.append(
            {
                "op": "append_summary",
                "status": "applied",
                "scope": "user_confirmed",
                "text": memory_update,
            }
        )

    state["fullHistoryEnabled"] = full_memory
    if full_memory:
        # Enforce the full-history retention window before appending a new entry.
        MemoryExporter.purge_expired(state, default_retention_ms())
        state["fullHistory"] = [
            {
                "time": utc_now(),
                "request_id": request_id,
                "user": text,
                "ai": reply["text"],
                "intent": reply["intent"],
                "emotion": reply["emotion"],
            },
            *state.get("fullHistory", []),
        ][:200]
        memory_ops.append(
            {
                "op": "write_full_history",
                "status": "applied",
                "scope": "user_enabled",
            }
        )
    else:
        memory_ops.append(
            {
                "op": "write_full_history",
                "status": "skipped",
                "scope": "disabled",
            }
        )

    # Session lifecycle: a message arriving while the session is idle/sleeping
    # forces a wake. This layer (not the provider) derives the authoritative
    # terminal avatar state via ``_derive_avatar_state``. For a plain wake the
    # reply gains a lightweight greeting + semantic action; for homecoming the
    # provider text/action are kept untouched (just the rise + wave visual).
    avatar_state = _derive_avatar_state(phase, text)
    if avatar_state == "waking":
        reply["text"] = profile.wake_greeting_normal + reply["text"]
        reply["tts_text"] = profile.wake_greeting_normal + reply["tts_text"]
        intent = reply.get("intent")
        if intent == "emotional_support":
            reply["action"] = "listen"
        elif intent == "reminder":
            reply["action"] = "confirm"
        else:
            reply["action"] = "wake_and_wave"
    # homecoming: keep provider text/action untouched.

    candidate_device_commands = build_device_commands(
        reply, state.get("reminders", []), audio, avatar_state=avatar_state
    )
    device_commands, skipped_device_commands = queue_device_commands(
        state,
        request_id,
        candidate_device_commands,
        device_id=device_id,
        capabilities=device_capabilities,
    )

    # Persist session bookkeeping for lazy phase derivation on the next call
    # and for /diagnostics disclosure.
    state["lastInteractionAt"] = utc_now()
    state["persona"] = persona

    return build_session_response(
        request_id=request_id,
        reply=reply,
        persona=persona,
        provider_name=provider.name,
        fallback_error=fallback_error,
        tts_provider_name=tts_provider.name,
        tts_fallback_error=tts_fallback_error,
        memory_ops=memory_ops,
        tool_calls=tool_calls,
        device_commands=device_commands,
        skipped_device_commands=skipped_device_commands,
        device={"id": device_id, "capabilities": device_capabilities},
        state=state,
        avatar_state=avatar_state,
    )


def ai_metrics_record_error(start_ts: float) -> None:
    """Record latency + one error for an AI-service hard failure."""
    record_request((time.monotonic() - start_ts) * 1000)
    record_error()
