# AI Companion API Protocol v1

This protocol fixes the boundary between product logic, AI orchestration, TTS,
memory, tools, and device rendering.

## POST /asr/transcribe

Speech or simulated text input in, normalized transcript out.

### Request

```json
{
  "text": "宝宝我回来啦",
  "language": "zh-CN",
  "audio_base64": null,
  "audio_format": "mock",
  "sample_rate": 16000
}
```

### Response

```json
{
  "schema_version": "asr.transcribe.v1",
  "request_id": "asr-1720000000000",
  "transcript": {
    "text": "宝宝我回来啦",
    "language": "zh-CN",
    "confidence": 1.0,
    "duration_ms": 720,
    "provider": "mock_asr",
    "mode": "mock",
    "audio_format": "mock",
    "sample_rate": 16000
  },
  "debug": {
    "source": "mock_asr",
    "fallback_error": null,
    "created_at": "2026-07-09T00:00:00+00:00"
  }
}
```

### Rules

- `text` is accepted for browser and phone-side simulation.
- `audio_base64` is reserved for real microphone capture.
- At least one of `text` or `audio_base64` is required.
- Product behavior should consume `transcript.text`, not `debug`.

## GET /diagnostics

Runtime snapshot for local development and hardware integration debugging. This
is not a product behavior contract.

### Response

```json
{
  "schema_version": "diagnostics.v1",
  "service": "software-prototype",
  "server_version": "CompanionPrototype/0.6",
  "time": "2026-07-09T00:00:00+00:00",
  "uptime_seconds": 12.345,
  "providers": {
    "asr": "mock",
    "llm": "mock",
    "tts": "mock"
  },
  "provider_readiness": {
    "llm": {
      "selected": "mock",
      "status": "ready",
      "is_mock": true,
      "missing_config": [],
      "can_claim_real_ai": false
    }
  },
  "device_adapter": "mock",
  "device_adapter_readiness": {
    "selected": "mock",
    "status": "ready",
    "is_mock": true,
    "required_config": [],
    "missing_config": [],
    "supported_adapters": ["http", "mock"],
    "message": "Mock device adapter is available for local protocol testing only."
  },
  "counts": {
    "summary_memory": 2,
    "full_history": 0,
    "reminders": 0,
    "device_events": 0,
    "pending_device_commands": 0,
    "device_command_acks": 0
  },
  "state": {
    "full_history_enabled": false,
    "data_file_exists": false
  },
  "endpoints": []
}
```

Rules:

- Do not expose secrets or provider API keys.
- Frontend status panels may display this data.
- Hardware behavior should not depend on diagnostics fields.

## GET /policy

Product safety and privacy boundaries for the current prototype. This is the
source of truth for whether a capability is allowed, restricted, planned, or
blocked.

### Response

```json
{
  "schema_version": "policy.v1",
  "service": "software-prototype",
  "product": {
    "profile": "desktop_ai_companion",
    "maturity": "prototype"
  },
  "privacy": {
    "full_history_default_enabled": false,
    "full_history_currently_enabled": false,
    "full_history_requires_explicit_opt_in": true,
    "full_history_can_be_deleted": true,
    "summary_memory_scope": "local_prototype_state",
    "raw_audio_storage": "not_stored_by_prototype"
  },
  "capabilities": {
    "reminders": { "status": "prototype_allowed" },
    "weather": { "status": "planned_requires_real_provider" },
    "office_assistant": { "status": "planned_requires_user_file_permission" },
    "romantic_companion": { "status": "restricted_requires_age_consent_and_review" },
    "psychological_diagnosis": { "status": "blocked" },
    "medical_treatment": { "status": "blocked" }
  },
  "providers": {
    "asr": "mock",
    "llm": "mock",
    "tts": "mock"
  },
  "provider_readiness": {
    "llm": {
      "selected": "mock",
      "status": "ready",
      "is_mock": true,
      "missing_config": [],
      "can_claim_real_ai": false
    }
  },
  "provider_disclosure": {
    "mock_disclosure_required": true,
    "can_claim_real_ai": false
  }
}
```

Rules:

- Use this policy to display product boundaries and development status.
- Do not use blocked capabilities in prompts, UI flows, or hardware behavior.
- Real provider claims require non-mock provider configuration and disclosure.

## Persona & Session Phase (Stage 4)

Stage 4 introduces bounded personas and a lazily derived session phase. No
background thread exists; the phase is computed on demand from
`state.lastInteractionAt`.

### Personas

Personas are resolved through a registry. The MVP ships with two:

- `friend` — default MVP demo persona (warm, restrained desktop companion).
- `intimate` — gated behind `adult_opt_in_required`; not in the MVP demo default.

Unknown persona values are **never** silently downgraded to `friend`. A session
request with an unregistered persona returns:

```json
{ "error": "unknown_persona", "message": "unknown persona: '...'" }
```

with HTTP status `400`. This applies to both `POST /session/message` and
`POST /session/voice-message`.

### Session phase

`sessionPhase ∈ {awake, idle, sleeping}` is derived (not stored) from
`now - lastInteractionAt`:

- `now - last >= AI_COMPANION_SESSION_SLEEP_MS` (default `300000`) → `sleeping`
- `now - last >= AI_COMPANION_SESSION_IDLE_MS` (default `60000`) → `idle`
- otherwise → `awake`

`AI_COMPANION_SESSION_IDLE_MS` and `AI_COMPANION_SESSION_SLEEP_MS` are
configurable; `sleep` must be strictly greater than `idle`.

### avatar_state `waking`

`waking` is added to the `avatar_state.state` allowlist
(`idle`, `listening`, `thinking`, `speaking`, `waking`, `homecoming`,
`sleeping`, `error`, `blocked`). It is the transient in-message expression of a
wake: when a new
message arrives while the session is `idle`/`sleeping`, the orchestration layer
sets `avatar_state.state = "waking"` and (for non-homecoming messages) prepends
a lightweight greeting, then the device transitions to `speaking`.

Homecoming (text matching `回来|回家|宝宝`) keeps the provider's text and
`wake_and_wave` action untouched; no extra greeting is prepended. Other intents
keep their semantic action (`listen` for `emotional_support`, `confirm` for
`reminder`) and only gain `waking` + the greeting.

### `/policy` `personas`

`GET /policy` now includes a `personas` array. Each entry discloses `name`,
`label`, `default`, `adult_opt_in_required`, `description`, `boundaries`,
`allowed_actions`, `allowed_emotions`, `safety_notes`, and the wake greetings.

### `/diagnostics` `session`

`GET /diagnostics` now includes a top-level `session` block:

```json
{
  "persona": "friend",
  "session_phase": "awake",
  "last_interaction_at": "2026-07-17T21:03:42+00:00",
  "idle_ms": 60000,
  "sleep_ms": 300000
}
```

The previous `state` block is unchanged.

### `POST /session/debug` (dev/demo aid)

A minimal debug endpoint used by the demo harness to backdate
`lastInteractionAt` and exercise the idle/wake lifecycle without waiting:

```json
POST /session/debug
{ "last_interaction_at": "2026-07-17T20:00:00+00:00" }
```

```json
{ "ok": true, "last_interaction_at": "2026-07-17T20:00:00+00:00" }
```

This endpoint is a development/demo convenience only and is never used in
product-critical paths.

## GET /providers/status

Provider readiness snapshot for AI integration. It reports selected providers,
missing configuration, and whether the current setup can be claimed as real AI.
It must never expose API keys or secret values.

### Response

```json
{
  "schema_version": "providers.status.v1",
  "providers": {
    "llm": {
      "kind": "llm",
      "selected": "doubao",
      "status": "not_ready",
      "is_mock": false,
      "required_config": [
        "AI_COMPANION_DOUBAO_API_BASE",
        "AI_COMPANION_DOUBAO_API_KEY",
        "AI_COMPANION_DOUBAO_MODEL"
      ],
      "missing_config": [
        "AI_COMPANION_DOUBAO_API_BASE",
        "AI_COMPANION_DOUBAO_MODEL"
      ],
      "can_claim_real_ai": false,
      "message": "Real provider is selected but required configuration is missing."
    },
    "asr": {
      "kind": "asr",
      "selected": "mock",
      "status": "ready",
      "is_mock": true,
      "required_config": [],
      "missing_config": [],
      "can_claim_real_ai": false
    },
    "tts": {
      "kind": "tts",
      "selected": "mock",
      "status": "ready",
      "is_mock": true,
      "required_config": [],
      "missing_config": [],
      "can_claim_real_ai": false
    }
  },
  "mock_disclosure_required": true,
  "can_claim_real_ai": false,
  "blocking": []
}
```

Rules:

- `mock` providers are valid for prototype testing only.
- Missing real-provider config returns `not_ready`.
- Unsupported provider names return `unsupported`.
- Session APIs must return `503` when required providers are not ready.
- Runtime failures from real providers must not silently fall back to mock success.

## GET /device/adapter/status

Device adapter readiness snapshot for hardware integration. It reports selected
adapter configuration without executing hardware commands or exposing token
values.

### Response

```json
{
  "schema_version": "device_adapter.status.v1",
  "adapter": {
    "selected": "http",
    "status": "not_ready",
    "is_mock": false,
    "required_config": ["AI_COMPANION_DEVICE_HTTP_BASE_URL"],
    "missing_config": ["AI_COMPANION_DEVICE_HTTP_BASE_URL"],
    "transport": "wifi",
    "supported_adapters": ["bluetooth", "http", "mock", "serial"],
    "message": "Real device adapter is selected but required configuration is missing."
  },
  "blocking": [
    {
      "selected": "http",
      "status": "not_ready",
      "missing_config": ["AI_COMPANION_DEVICE_HTTP_BASE_URL"],
      "message": "Real device adapter is selected but required configuration is missing."
    }
  ]
}
```

Rules:

- `mock` is ready for local protocol testing only.
- `http` is `not_ready` until `AI_COMPANION_DEVICE_HTTP_BASE_URL` is present.
- `bluetooth` and `serial` are disclosed **stubs**, not real hardware; they
  simulate a device boundary and raise `DeviceTransportError` when
  `AI_COMPANION_DEVICE_SIMULATE_TRANSPORT_DROP=true`. Their `is_mock` is
  `true` and `transport` is `ble` / `serial` respectively.
- Unsupported adapter names return `unsupported`.
- `transport` is resolved from `ADAPTER_SPECS` and is `null` for in-memory
  mock, `"wifi"` for http, `"ble"` for bluetooth, `"serial"` for serial.
- This endpoint does not execute device commands and must not leak token values.
- Use `backend/tools/device_adapter_probe.py` for explicit execution probing.

## POST /session/voice-message

Speech or simulated voice input in, full companion session response out. This is
the preferred entrypoint for phone or device-side voice input because it runs:

```text
ASR -> session message -> TTS metadata -> device commands
```

### Request

```json
{
  "text": "宝宝我回来啦",
  "language": "zh-CN",
  "audio_base64": null,
  "audio_format": "mock",
  "sample_rate": 16000,
  "nickname": "主人",
  "persona": "friend",
  "fullMemory": false
}
```

### Response

```json
{
  "schema_version": "session.voice_message.v1",
  "request_id": "voice-1720000000000",
  "asr": {
    "schema_version": "asr.transcribe.v1",
    "request_id": "asr-1720000000000",
    "transcript": {
      "text": "宝宝我回来啦",
      "language": "zh-CN",
      "confidence": 1.0,
      "duration_ms": 720,
      "provider": "mock_asr",
      "mode": "mock",
      "audio_format": "mock",
      "sample_rate": 16000
    },
    "debug": {
      "source": "mock_asr",
      "fallback_error": null,
      "created_at": "2026-07-09T00:00:00+00:00"
    }
  },
  "session": {
    "schema_version": "session.message.v1",
    "request_id": "msg-1720000000000",
    "reply": {},
    "memory_ops": [],
    "tool_calls": [],
    "device_commands": [],
    "state": {},
    "debug": {}
  },
  "debug": {
    "created_at": "2026-07-09T00:00:00+00:00"
  }
}
```

### Rules

- If ASR fails validation, the endpoint returns the ASR error directly.
- `session.reply`, `session.memory_ops`, `session.tool_calls`,
  `session.device_commands`, and `session.state` follow `/session/message`.
- Frontend and device clients should still consume structured fields instead of
  parsing natural language text.

## POST /session/message

User message in, structured companion response out.

### Request

```json
{
  "text": "宝宝我回来啦",
  "nickname": "主人",
  "persona": "intimate",
  "fullMemory": true,
  "device": {
    "id": "prototype-device",
    "capabilities": ["avatar_state", "audio_tts"]
  }
}
```

### Response

```json
{
  "schema_version": "session.message.v1",
  "request_id": "msg-1720000000000",
  "reply": {
    "text": "主人，怎么才回来呀。我刚刚还在等你。",
    "tts_text": "主人，怎么才回来呀。我刚刚还在等你。",
    "display_text": "主人，怎么才回来呀。我刚刚还在等你。",
    "intent": "homecoming",
    "emotion": "surprised",
    "action": "wake_and_wave",
    "safety": {
      "mode": "intimate",
      "level": "normal",
      "notes": []
    }
  },
  "memory_ops": [
    {
      "op": "write_full_history",
      "status": "applied",
      "scope": "user_enabled"
    }
  ],
  "tool_calls": [],
  "device_commands": [
    {
      "time": "2026-07-09T00:00:00+00:00",
      "request_id": "msg-1720000000000",
      "command_id": "msg-1720000000000-cmd-1",
      "device_id": "prototype-device",
      "ttl_ms": 60000,
      "expires_at": "2026-07-09T00:01:00+00:00",
      "attempt_count": 0,
      "max_attempts": 3,
      "last_delivered_at": null,
      "type": "avatar_state",
      "payload": {
        "state": "speaking",
        "emotion": "surprised",
        "action": "wake_and_wave"
      }
    },
    {
      "time": "2026-07-09T00:00:00+00:00",
      "request_id": "msg-1720000000000",
      "command_id": "msg-1720000000000-cmd-2",
      "device_id": "prototype-device",
      "ttl_ms": 60000,
      "expires_at": "2026-07-09T00:01:00+00:00",
      "attempt_count": 0,
      "max_attempts": 3,
      "last_delivered_at": null,
      "type": "audio_tts",
      "payload": {
        "text": "主人，怎么才回来呀。我刚刚还在等你。",
        "voice": "default",
        "mode": "mock",
        "provider": "mock_tts",
        "audio_url": null,
        "audio_base64": null,
        "mime_type": null,
        "duration_ms": 3240
      }
    }
  ],
  "skipped_device_commands": [],
  "device": {
    "id": "prototype-device",
    "capabilities": ["audio_tts", "avatar_state", "reminder_sync"]
  },
  "state": {
    "summary_memory": [],
    "full_history_enabled": true,
    "full_history_count": 1,
    "reminders": []
  },
  "debug": {
    "source": "mock",
    "fallback_error": null,
    "tts_source": "mock_tts",
    "tts_fallback_error": null,
    "created_at": "2026-07-09T00:00:00+00:00"
  }
}
```

## Field Rules

- `reply.text`: canonical text response shown in chat.
- `reply.tts_text`: text sent to TTS. Can differ from `reply.text` later.
- `reply.display_text`: short display caption for the device screen.
- `reply.emotion`: drives face/expression.
- `reply.action`: drives avatar animation.
- `memory_ops`: what memory changes were applied or skipped.
- `tool_calls`: tool actions produced by the message, such as reminder creation.
- `device_commands`: hardware-facing commands. The frontend simulator and real
  hardware adapter should consume this list instead of parsing natural language.
- `skipped_device_commands`: commands that were valid but not queued because
  the selected device did not report support for that command type.
- `device`: selected hardware target and the capabilities used for filtering.
- `state`: current backend state needed by UI.
- `debug`: implementation diagnostics. Do not depend on it for product behavior.

## Device Capability Negotiation

Devices should report supported command types before product sessions target
them:

```json
POST /device/events
{
  "type": "device.capabilities",
  "device_id": "prototype-device",
  "capabilities": ["avatar_state", "audio_tts", "reminder_sync"]
}
```

Rules:

- `capabilities` must be a list of allowed device command types.
- Unsupported capabilities return `400 device_capabilities_invalid`.
- `prototype-device` has all current prototype capabilities by default.
- Session requests may select a target with `device.id`.
- If a selected device does not support a generated command, the command is not
  queued and appears in `skipped_device_commands` with reason
  `unsupported_by_device`.
- `GET /device/commands/pending?device_id=<id>` returns pending commands for a
  single device.

## Device Command Types

All queued hardware commands must pass the backend allowlist and payload schema
before they enter `/device/commands/pending`. Invalid manual commands return
`400`:

```json
{
  "error": "device_command_invalid",
  "message": "unsupported command type: shell_exec",
  "allowed_types": ["audio_tts", "avatar_state", "reminder_sync"]
}
```

Unknown payload fields are rejected. Required string fields must be non-empty.

### avatar_state

```json
{
  "type": "avatar_state",
  "payload": {
    "state": "speaking",
    "emotion": "happy",
    "action": "wave",
    "asset": "optional_asset_id"
  }
}
```

Rules:

- Allowed `state`: `idle`, `listening`, `thinking`, `speaking`, `waking`, `homecoming`, `sleeping`, `error`, `blocked` (the 9-state avatar vocabulary; `offline` is no longer produced — backend-unreachable maps to `error`).
- Allowed `emotion`: `neutral`, `friendly`, `surprised`, `calm`, `focused`, `happy`.
- Allowed `action`: `idle`, `idle_talk`, `wake_and_wave`, `listen`, `confirm`, `explain`, `wave`.
- `asset` is optional and must be a string when present.

### audio_tts

```json
{
  "type": "audio_tts",
  "payload": {
    "text": "用于语音合成的文本",
    "voice": "default",
    "mode": "mock",
    "provider": "mock_tts",
    "audio_url": null,
    "audio_base64": null,
    "mime_type": null,
    "duration_ms": 1200
  }
}
```

Rules:

- `text`, `voice`, `mode`, and `provider` are required non-empty strings.
- `text` is limited to 500 characters.
- Allowed `mode`: `mock`, `url`, `base64`.
- `audio_url`, `audio_base64`, `mime_type`, and `duration_ms` are optional.
- `duration_ms` must be an integer from `0` to `300000` when present.

### reminder_sync

```json
{
  "type": "reminder_sync",
  "payload": {
    "items": []
  }
}
```

Rules:

- `items` is required and must be a list.
- Each reminder item must include non-empty string fields: `id`, `time`, `text`.
- At most 50 reminder items can be sent in one command.

## Device Command Polling

Hardware adapters should poll pending commands and acknowledge commands after
execution. This prevents repeated playback while keeping commands recoverable if
the device disconnects before execution.

### Execution Safety Rules

- Every queued command has a stable `command_id`.
- Manual `/device/commands` requests may provide `command_id` for idempotency.
  Repeating the same pending command ID returns the existing queued item instead
  of enqueueing a duplicate. Reusing the same ID for different command content
  returns `409 device_command_id_conflict`.
- Commands include `ttl_ms`, `expires_at`, `attempt_count`, `max_attempts`, and
  `last_delivered_at`.
- Default TTL is `60000` ms. Manual commands may set `ttl_ms` from `1` to
  `300000`.
- Default max attempts is `3`. Manual commands may set `max_attempts` from `1`
  to `10`.
- `GET /device/commands/pending` increments `attempt_count` and updates
  `last_delivered_at` only for commands returned in that response.
- Expired commands and commands that already reached `max_attempts` are removed
  from pending and returned in the response `dropped` list. Hardware adapters
  must not execute dropped commands.
- Devices should always poll with `device_id` so they only receive their own
  commands.
- A device should acknowledge only after local execution succeeds.
- Ack is device-bound: a device cannot acknowledge another device's command.
  Wrong-device command IDs appear in `rejected` and remain pending.

### GET /device/commands/pending

Optional query:

```text
limit=20
device_id=prototype-device
```

Response:

```json
{
  "schema_version": "device.commands.pending.v1",
  "items": [
    {
      "time": "2026-07-09T00:00:00+00:00",
      "request_id": "msg-1720000000000",
      "command_id": "msg-1720000000000-cmd-1",
      "device_id": "prototype-device",
      "ttl_ms": 60000,
      "expires_at": "2026-07-09T00:01:00+00:00",
      "attempt_count": 1,
      "max_attempts": 3,
      "last_delivered_at": "2026-07-09T00:00:05+00:00",
      "type": "avatar_state",
      "payload": {
        "state": "speaking",
        "emotion": "happy",
        "action": "wave"
      }
    }
  ],
  "count": 1,
  "total_pending": 1,
  "dropped": []
}
```

### POST /device/commands/ack

Request:

```json
{
  "device_id": "prototype-device",
  "command_ids": ["msg-1720000000000-cmd-1"]
}
```

Response:

```json
{
  "schema_version": "device.commands.ack.v1",
  "acked": [],
  "missing": [],
  "rejected": [],
  "pending_count": 0,
  "ack": {
    "time": "2026-07-09T00:00:00+00:00",
    "device_id": "prototype-device",
    "command_ids": ["msg-1720000000000-cmd-1"],
    "missing": [],
    "rejected": []
  }
}
```

Rules:

- Missing command IDs are reported in `missing` and do not fail the whole ack.
- Command IDs that exist but belong to another device are reported in
  `rejected` with reason `device_mismatch` and do not fail the whole ack.

### Mock Device Runner

For local software validation, `backend/tools/mock_device_runner.py` simulates
one hardware polling cycle:

```text
GET /device/commands/pending?device_id=<id> -> simulated execution -> POST /device/events -> POST /device/commands/ack
```

This runner is only a protocol validator. The execution step is isolated behind
the device adapter boundary:

```text
backend/services/device_adapters/base.py
backend/services/device_adapters/http.py
backend/services/device_adapters/mock.py
backend/services/device_adapters/factory.py
backend/services/device_adapter_status.py
```

Rules:

- `AI_COMPANION_DEVICE_ADAPTER=mock` is the default for local prototype testing.
- `AI_COMPANION_DEVICE_ADAPTER=http` enables the supplier HTTP adapter only when
  `AI_COMPANION_DEVICE_HTTP_BASE_URL` is configured.
- `backend/tools/device_adapter_probe.py` probes the selected adapter through the
  same factory used by runner tools.
- `scripts/Probe-DeviceAdapter.ps1` wraps the probe with Python 3.12
  verification and env-file loading.
- The probe executes one safe `avatar_state` command with command ID
  `device-adapter-probe`.
- Supplier HTTP probing requires explicit `--allow-network` / `-AllowNetwork`.
  Without it, a configured HTTP adapter exits before any network attempt.
- Probe output uses schema `device_adapter.probe.v1`, reports whether network
  was attempted, and must not print token or secret values.
- The HTTP adapter posts one command JSON object to
  `AI_COMPANION_DEVICE_HTTP_COMMAND_PATH`, default `/commands/execute`.
- The supplier endpoint must return a JSON object. Only `{"ok": true}` is
  treated as executable success and eligible for ack.
- Unsupported adapter names fail visibly instead of falling back to mock
  hardware.
- A device adapter executes exactly one queued command and returns an execution
  result with `success`, `should_ack`, `event_type`, and `detail`.
- The runner acknowledges only commands whose adapter result sets
  `should_ack=true`.
- SDK, serial, BLE, or asset-playback integrations must be added as new
  adapters behind this boundary. They must not bypass command validation, TTL,
  retry, `device_id`, or ack rules.

### End-to-End Smoke Check

For local acceptance, `backend/tools/e2e_smoke.py` verifies the complete mock
loop against a running backend:

```text
POST /session/voice-message -> GET /device/commands/pending -> mock_device_runner -> GET /device/events
```

It exits with an error if no commands are queued, command execution fails,
commands remain pending after acknowledgement, or device events are missing.
Both smoke tools accept `--adapter mock` or `--adapter http`; when omitted, they read
`AI_COMPANION_DEVICE_ADAPTER`.

## Mobile-Device Control Loop Protocol (loop.state_changed)

Stage 3 adds a sustained control-loop runner
(`backend/tools/device_control_loop.py`). It repeatedly drives the existing
one-shot `run_once` engine in a `while not stopped` loop. It is a one-shot demo
CLI process (not a `server.py` background thread). The loop reports its
connection state to `POST /device/events` as `loop.state_changed` and never
silently downgrades a failure or fakes a live connection.

### Run model

- One device at a time in P0: `device_id` defaults to `prototype-device`.
- The loop stops on run-window expiry (`--max-cycles` / `--duration-ms`) or a
  `SIGINT` (graceful shutdown: a final `loop.state_changed(STOPPED)` is always
  emitted).

### Polling cadence

- `poll_interval_ms` (env `AI_COMPANION_DEVICE_POLL_INTERVAL_MS`, default `2000`,
  allowed `200`–`60000`) is the sleep between successful poll cycles.
- Each cycle calls `GET /device/commands/pending?device_id=<id>&limit=<n>`,
  executes every returned command through the selected `DeviceAdapter`, then
  sleeps.
- Polling is per `device_id`; multi-device polling is a P1 extension.

### Ack semantics

The loop reuses `run_once`, so acknowledgement follows the existing rule exactly:

- A device acknowledges a command only after its local `DeviceAdapter.execute`
  returns `should_ack=true` (i.e. execution succeeded locally).
- Commands whose result has `should_ack=false` (failed) are **not** acked; they
  are reported via the adapter's own `command_failed` event and the loop
  continues.
- The loop never bypasses command validation, TTL, retry, `device_id`, or ack
  rules.

### Reconnect & backoff

When `get_pending` / `post_event` / `ack` raises a connection error
(`urllib.error.URLError`, `OSError`, or `TimeoutError`), **or a device adapter
raises `DeviceTransportError`** (e.g. a BLE/serial stub losing its transport),
the loop enters `RECONNECTING` and:

- computes the next wait as `delay_ms = min(base_ms * factor ** attempts, max_ms)`
  with `factor = 2`;
- sleeps `delay_ms`;
- probes with a fresh `get_pending`;
- on success: resets the attempt counter, returns to `POLLING`, and emits a
  recovery `loop.state_changed`;
- on failure: increments `attempts`, emits `loop.state_changed(RECONNECTING,
  backoff_ms=...)`, and retries;
- once `attempts >= max_attempts` (env `AI_COMPANION_DEVICE_RECONNECT_MAX_ATTEMPTS`,
  default `10`) the loop enters `STOPPED` and reports it.

Backoff defaults (env overridable): `AI_COMPANION_DEVICE_RECONNECT_BASE_MS = 1000`,
`AI_COMPANION_DEVICE_RECONNECT_MAX_MS = 30000`. During backoff the loop never
reports success and never claims a live connection.

### Failure reporting

State transitions are reported as `loop.state_changed` (every transition:
`IDLE -> POLLING`, `POLLING -> RECONNECTING`, `RECONNECTING -> POLLING`,
`-> STOPPED`). Schema:

```json
POST /device/events
{
  "type": "loop.state_changed",
  "device_id": "prototype-device",
  "detail": "{\"state\":\"POLLING|RECONNECTING|STOPPED|IDLE\",\"adapter\":\"mock_device|http_device\",\"is_mock\":true,\"device_id\":\"prototype-device\",\"detail\":\"human-readable reason\",\"attempt\":0,\"backoff_ms\":null,\"cycle_count\":1}"
}
```

Field rules:

- `state`: current loop state.
- `adapter`: resolved adapter name (`mock_device` / `http_device`); mirrors the
  adapter identity used in command events.
- `is_mock`: authoritative mock/real disclosure taken from
  `build_device_adapter_status()["adapter"]["is_mock"]`; never inferred by the
  loop.
- `detail`: human-readable transition reason.
- `attempt`: consecutive reconnect attempts (0 when not reconnecting).
- `backoff_ms`: next reconnect wait in ms; `null` when not in backoff.
- `cycle_count`: number of poll iterations performed so far (including failed
  attempts).

In-cycle non-connection faults (e.g. an adapter `execute` raising) are reported
as `loop.cycle_failed` and the loop continues to the next cycle without crashing:

```json
POST /device/events
{
  "type": "loop.cycle_failed",
  "detail": "{\"error_type\":\"RuntimeError\",\"error\":\"...\",\"device_id\":\"prototype-device\",\"cycle_count\":3}"
}
```

The `loop.state_changed` `detail` is always a JSON string; `loop.cycle_failed`
`detail` is also a JSON string.

### States

`IDLE` (initial) -> `POLLING` (running) -> `RECONNECTING` (backend unreachable,
backing off) -> `STOPPED` (window expired, SIGINT, or max reconnect attempts).
Every arrow emits `loop.state_changed`.

### Hard rules

- Never silently downgrade: connection loss is explicitly reported as
  `RECONNECTING` / `STOPPED`.
- Mock/real is always disclosed via `is_mock`.
- The adapter boundary is never bypassed: only `get_device_adapter()` +
  `run_once()` are used.
- The loop never crashes on a single command failure or adapter exception.

## Compatibility Rule

Frontend code must read `reply`, `memory_ops`, `tool_calls`, `device_commands`,
and `state`. It should not infer device behavior from free-form text.

## Sellable Stage 1 — Policy & Risk Boundaries (new)

Stage 1 raises the prototype from MVP to a sellable baseline for privacy, age /
consent, memory retention, the clinical boundary, and provider disclosure. All
new behavior is config-driven (`AI_COMPANION_*` env vars) and uses only the
Python standard library. There is **no silent degradation**: every boundary,
consent, or provider failure is an explicit error.

### New error codes

| HTTP | `error` | Trigger |
| --- | --- | --- |
| `422` | `clinical_boundary_violation` | the generated reply crosses the clinical / medical / self-harm boundary (orchestration-layer guard, covers mock and real providers) |
| `403` | `age_consent_required` | a sensitive persona (e.g. `intimate`) is requested without a valid, current-version adult opt-in consent |
| `400` | `unknown_persona` | unknown persona (unchanged from MVP) |
| `503` | `provider_request_failed` / `provider_not_ready` | real provider unreachable / misconfigured (unchanged) |

`422` is reserved for clinical boundary violations; `503` stays exclusive to
provider unreachability / timeout; `400` stays exclusive to unknown persona.
They are never mixed.

### POST /session/message — gates

Two gates run in the orchestration layer:

1. **Age / consent gate (before the provider).** If the resolved persona's
   `adult_opt_in_required` is true (e.g. `intimate`), the ledger is checked for
   an active `adult_opt_in` consent bound to the current policy version. Missing
   → `403 age_consent_required`; the provider is never called.
2. **Clinical boundary gate (after the provider, before TTS).** The generated
   reply is scanned with zero-dependency rules + keywords + an intent whitelist.
   A hit raises `422 clinical_boundary_violation` and the reply is never
   returned (no disguised success). This is identical for the mock provider and
   for a real provider such as Doubao because it inspects the reply, not the
   provider name.

### GET /consents

Returns a non-PII consent summary:

```json
{
  "policy_version": "1.0.0",
  "record_count": 1,
  "scopes": {
    "adult_opt_in": { "granted": true, "active": true, "policy_version": "1.0.0" },
    "full_history": { "granted": false, "active": false, "policy_version": "1.0.0" },
    "policy_agreement": { "granted": false, "active": false, "policy_version": "1.0.0" }
  }
}
```

### POST /consents/revoke

Append a `revoked` record for a scope. History is never rewritten; withdrawing
consent only adds a new record. Re-requesting the sensitive capability then
returns `403` until a fresh grant is recorded.

```json
POST /consents/revoke
{ "scope": "adult_opt_in" }
```

```json
{ "policy_version": "1.0.0", "record_count": 2, "scopes": { "...": "..." } }
```

An unknown `scope` returns `400 invalid_scope`.

### GET /memory/export

Returns a structured memory export (`schema_version: memory.export.v1`) with
`summaryMemory` and `fullHistory`. `?anonymize=true` replaces user text with a
stable hash token (`anon:<sha256-prefix>`) and drops nickname-like fields; no
PII beyond what the user already stored locally is disclosed.

```json
GET /memory/export?anonymize=true
{
  "schema_version": "memory.export.v1",
  "exported_at": "2026-07-20T00:00:00+00:00",
  "anonymized": true,
  "summaryMemory": ["anon:9f2c1a7b3e4d5f60"],
  "fullHistory": [
    { "time": "...", "user": "anon:...", "ai": "...", "intent": "conversation", "emotion": "friendly" }
  ]
}
```

Full history is purged of entries older than `AI_COMPANION_FULL_HISTORY_RETENTION_MS`
(default 30 days) before each new entry is appended; `fullHistory` stays OFF by
default (requires explicit `fullMemory` / opt-in).

### `consents.json` schema (append-only)

`runtime-data/consents.json`, `schema_version: consents.v1`. Zero PII: the
evidence block holds only boolean self-reported acknowledgements.

```json
{
  "schema_version": "consents.v1",
  "records": [
    {
      "record_id": "consent-1721500000000-0",
      "timestamp": "2026-07-20T12:00:00+00:00",
      "scope": "adult_opt_in",
      "policy_version": "1.0.0",
      "status": "active",
      "revoked_at": null,
      "evidence": { "self_reported_adult": true, "acknowledged_non_medical": true }
    }
  ]
}
```

`has_active_consent(scope)` returns true only when the latest record for that
scope is `status: "active"` **and** `policy_version` equals the current policy
version. A policy upgrade therefore invalidates all old consents and forces
re-consent.

### GET /policy — additions

```json
{
  "policy_version": "1.0.0",
  "effective_date": "2026-07-20",
  "privacy": {
    "...",
    "retention": {
      "summary_memory": "kept locally until the user deletes it",
      "full_history_default_enabled": false,
      "full_history_requires_explicit_opt_in": true,
      "full_history_retention_ms": 2592000000,
      "full_history_retention_description": "when enabled, full history is exportable and entries older than the retention window are auto-expired"
    }
  },
  "providers": { "asr": "mock", "llm": "mock", "tts": "mock" },
  "providers_detail": {
    "llm": { "name": "mock", "vendor": null, "version": null, "is_mock": true, "status": "ready" }
  },
  "provider_disclosure": {
    "mock_disclosure_required": true,
    "can_claim_real_ai": false,
    "providers": [
      { "kind": "llm", "name": "mock", "vendor": null, "version": null, "is_mock": true, "disclosure_complete": true, "can_claim_real_ai": false }
    ]
  },
  "capabilities": {
    "reminders": { "status": "prototype_allowed" },
    "device_communication": {
      "adapter_selected": "mock",
      "transport": null,
      "wifi_http": "supported",
      "bluetooth": "planned_stub",
      "serial": "planned_stub"
    }
  }
}
```

Disclosure completeness: a real provider (`is_mock=false`) that is `ready` but
missing `vendor` / `version` is `disclosure_complete: false` and cannot claim
real AI (`can_claim_real_ai: false`). The flat `providers` map is preserved for
backward compatibility.

`device_communication` is an additive Stage 3 capability block that discloses
the selected device adapter and its transport. `transport` is `null` for
in-memory mock, `"wifi"` for the HTTP adapter, `"ble"` for the bluetooth stub,
and `"serial"` for the serial stub. Unknown/unsupported adapters still appear in
`capabilities` with their `transport` resolved from `build_device_adapter_status()`.

### GET /diagnostics — additions

```json
{
  "provider_degradation": {
    "last_event": { "time": "...", "kind": "llm", "fallback_error": "RuntimeError: ..." },
    "count": 1
  },
  "clinical_intercepts": {
    "last_event": { "time": "...", "kind": "diagnosis_treatment", "persona": "friend", "reason": "..." },
    "count": 1
  },
  "consents_summary": {
    "policy_version": "1.0.0",
    "record_count": 0,
    "scopes": { "adult_opt_in": { "granted": false, "active": false, "policy_version": "1.0.0" }, "...": "..." }
  },
  "device_events": {
    "last_event": { "time": "...", "kind": "command.nack", "device_id": "prototype-device", "reason": "nack" },
    "count": 1
  }
}
```

Both `provider_degradation` and `clinical_intercepts` are ring buffers (most
recent 10) persisted inside `state.json`; `-1` is surfaced as `last_event`.

`device_events` is a new Stage 3 ring buffer (`state.deviceCommEvents`, most
recent 10) capturing device-communication events such as `command.nack`,
`command.ack_timeout`, `command.expired`, and derived `loop.state_changed`
observations (`transport_downgrade`, `reconnect_exhausted`). `counts.device_events`
points at this buffer's length.

### Config keys

| Key | Default | Meaning |
| --- | --- | --- |
| `AI_COMPANION_ADULT_AGE` | `18` | adult-age reference (gate uses self-reported adult + opt-in, stores no exact age) |
| `AI_COMPANION_FULL_HISTORY_RETENTION_MS` | `2592000000` (30 days) | full-history auto-expiry window |
| `AI_COMPANION_CLINICAL_GUARD_ENABLED` | `true` | clinical boundary guard on/off |
| `AI_COMPANION_DOUBAO_VENDOR` | `Volcengine Doubao` | real LLM vendor disclosure; empty → incomplete disclosure |
| `AI_COMPANION_DOUBAO_MODEL` | (none) | real LLM version disclosure |

## Sellable Stage 3 — Device Communication (new)

Stage 3 adds device trust/pairing, command nack, firmware OTA, and
device-communication observability on top of the Stage 1 policy/risk baseline.
Zero new third-party dependencies (Python 3.12 stdlib only). Every boundary
failure is an explicit error — there is **no silent downgrade**.

### New error codes

| HTTP | `error` | Trigger |
| --- | --- | --- |
| `403` | `device_not_paired` | a command-class or device-communication endpoint is called for a `device_id` that is not in the trust ledger |
| `400` | `pairing_token_invalid` | `/device/pair/confirm` is called with no token, or a wrong/expired token |
| `400` | `firmware_descriptor_invalid` | `/device/firmware/*` is called with no descriptor source, a URL without `AI_COMPANION_FIRMWARE_ALLOW_NETWORK=true`, a missing file, or a structurally invalid descriptor |
| `409` | `firmware_apply_failed` | `/device/firmware/apply` is called when the device is not in the `staged` state, or the apply step raises |

Preserved (unchanged) error codes: `422 clinical_boundary_violation`,
`403 age_consent_required`, `400 unknown_persona`, `400 unsupported_adapter`,
`400 device_command_invalid`, `409 device_command_id_conflict`, and `503` for
provider/runtime failures.

### Config keys (Stage 3)

| Key | Default | Meaning |
| --- | --- | --- |
| `AI_COMPANION_DEVICE_PAIR_TOKEN_TTL_MS` | `300000` (5 min) | pairing-token validity window |
| `AI_COMPANION_DEVICE_SIMULATE_TRANSPORT_DROP` | `false` | when `true`, BLE/serial stubs raise `DeviceTransportError` to exercise the reconnect path |
| `AI_COMPANION_FIRMWARE_DESCRIPTOR_URL` | (none) | remote firmware descriptor URL (requires `AI_COMPANION_FIRMWARE_ALLOW_NETWORK=true`) |
| `AI_COMPANION_FIRMWARE_DESCRIPTOR_FILE` | (none) | local firmware descriptor JSON file path |
| `AI_COMPANION_FIRMWARE_ALLOW_NETWORK` | `false` | must be `true` for a URL descriptor; otherwise URL sources are rejected with `firmware_descriptor_invalid` |
| `AI_COMPANION_DEVICE_ACK_TIMEOUT_MS` | `30000` | command ack deadline; exceeded → dropped with reason `ack_timeout` |
| `AI_COMPANION_DEVICE_RECONNECT_BASE_MS` | `1000` | control-loop backoff base |
| `AI_COMPANION_DEVICE_RECONNECT_MAX_MS` | `30000` | control-loop backoff ceiling |
| `AI_COMPANION_DEVICE_RECONNECT_MAX_ATTEMPTS` | `10` | max reconnect probes before `STOPPED` |

### Device pairing

Pairing is an explicit two-step handshake. The trust ledger
(`runtime-data/device_trust.json`, append-only, schema `device_trust.v1`) is the
single source of truth; it stores only `device_id`, a `sha256` **token hash**
(never the plaintext token), `paired_at`, and a revocation flag — minimal
memory, no PII.

#### POST /device/pair

Request:
```json
{ "device_id": "prototype-device" }
```

Response (`200`):
```json
{
  "schema_version": "device.pair.v1",
  "device_id": "prototype-device",
  "pairing_token": "<random hex, shown once>",
  "expires_in_ms": 300000
}
```

The plaintext token is returned **only** by this call; the server immediately
hashes it (`hashlib.sha256`) and never persists the plaintext.

#### POST /device/pair/confirm

Request:
```json
{ "device_id": "prototype-device", "token": "<token from /device/pair>" }
```

Response (`200` on success):
```json
{ "schema_version": "device.pair.confirm.v1", "paired": true, "device_id": "prototype-device", "paired_at": "..." }
```
- Missing token → `400 pairing_token_invalid`.
- Wrong token → `400 pairing_token_invalid` (reason `token_mismatch`); the
  device is **not** marked paired.
- Expired token (past `expires_in_ms`) → `400 pairing_token_invalid`
  (reason `token_expired`).
- No pending pairing → `400 pairing_token_invalid` (reason
  `no_pending_pairing`).

#### POST /device/unpair

Request:
```json
{ "device_id": "prototype-device" }
```

Response (`200`):
```json
{ "schema_version": "device.unpair.v1", "unpaired": true, "device_id": "prototype-device" }
```
This appends a `revoked` record; history is never rewritten.

#### GET /device/trust

Returns a non-PII trust summary (`200`):
```json
{
  "schema_version": "device_trust.v1",
  "record_count": 2,
  "paired_devices": [
    { "device_id": "prototype-device", "paired_at": "..." }
  ]
}
```
The token hash is **never** present in this response.

### Device pairing gate (403)

Command-class and device-communication endpoints require a paired device. The
gate raises `DeviceNotPairedError` → `403 device_not_paired` when
`is_device_paired(device_id)` is false. Gated endpoints:

- `POST /device/commands` (queues a command for a device)
- `POST /device/commands/nack` (reports a device-side command failure)
- `POST /device/events` when `type` is a command-class event
  (ends with `.command_executed` or `.command_failed`)
- `GET /device/firmware/status`, `POST /device/firmware/check`,
  `POST /device/firmware/stage`, `POST /device/firmware/apply`,
  `POST /device/firmware/rollback`

Exempt (no gate): the pairing handshake itself
(`/device/pair`, `/device/pair/confirm`, `/device/unpair`, `/device/trust`),
the `device.capabilities` handshake, and the control loop's `loop.state_changed`
reporting (control class).

### Device command nack

#### POST /device/commands/nack

A device reports an unrecoverable, locally-failed command so it is removed from
the pending queue (no replay) and recorded as a device-communication event.

Request:
```json
{ "device_id": "prototype-device", "command_ids": ["msg-1-cmd-1"] }
```

Response (`200`):
```json
{
  "schema_version": "device.commands.nack.v1",
  "nacked": ["msg-1-cmd-1"],
  "missing": [],
  "rejected": [],
  "pending_count": 0,
  "nack": {
    "time": "...",
    "device_id": "prototype-device",
    "command_ids": ["msg-1-cmd-1"],
    "missing": [],
    "rejected": []
  }
}
```
Nacked commands leave the pending queue and emit a `command.nack`
`deviceCommEvents` entry. Missing IDs are reported in `missing`; IDs belonging
to another device appear in `rejected` with reason `device_mismatch` and remain
pending.

### Firmware OTA

The firmware path is a state machine persisted in `state.firmwareState`:
`idle → staged → applied → (rollback) → idle`. A descriptor is config-driven
and carries **no binary and no secret** — only `target_version`, `checksum`,
and `steps`.

#### Firmware descriptor schema

```json
{
  "target_version": "1.2.0",
  "checksum": "abc123",
  "steps": ["download", "verify", "reboot"]
}
```
Load sources (all require config; network is off by default):
- `AI_COMPANION_FIRMWARE_DESCRIPTOR_URL` — needs
  `AI_COMPANION_FIRMWARE_ALLOW_NETWORK=true`, else
  `400 firmware_descriptor_invalid` (reason `network_disabled`).
- `AI_COMPANION_FIRMWARE_DESCRIPTOR_FILE` — local file.
- Neither configured → `400 firmware_descriptor_invalid` (reason
  `no_source`).

#### GET /device/firmware/status

Response (`200`):
```json
{
  "schema_version": "device.firmware.status.v1",
  "device_id": "prototype-device",
  "firmware_state": {
    "current_version": "0.0.0",
    "previous_version": null,
    "applied_version": null,
    "stage": "idle",
    "last_error": null,
    "rollback_available": false
  }
}
```

#### POST /device/firmware/check

Returns whether an upgrade is pending:
```json
{
  "schema_version": "device.firmware.check.v1",
  "device_id": "prototype-device",
  "needs_upgrade": true,
  "current": "0.0.0",
  "target": "1.2.0",
  "checksum": "abc123"
}
```

#### POST /device/firmware/stage

Moves `idle → staged` (records `previous_version`, clears `applied_version`).
Returns `200` with the updated `firmware_state`.

#### POST /device/firmware/apply

Applies the staged descriptor: `staged → applied`, sets `applied_version`,
enables `rollback_available`. Returns `200` with the updated state. **If the
device is not in `staged` state**, returns `409 firmware_apply_failed`
(reason `not_staged`) — the device is **not** reported as upgraded and a
`firmware_failed` `deviceCommEvents` entry is recorded. A descriptor load
failure returns `400 firmware_descriptor_invalid`.

#### POST /device/firmware/rollback

Reverts to `previous_version` and returns `idle` (only if
`rollback_available`). Returns `200` with `rolled_back_to`.

### Device observability (`/diagnostics` `device_events`)

`POST /device/events` with `type: loop.state_changed` is inspected by the
server and curated into `state.deviceCommEvents`:

- `RECONNECTING` (incl. from a `DeviceTransportError`) →
  `transport_downgrade`.
- `STOPPED` whose detail reports `max_reconnect` exhaustion →
  `reconnect_exhausted`.

`GET /diagnostics` now exposes `device_events { last_event, count }` and
`counts.device_events` (length of the ring buffer, most-recent 10). Only
`kind`, `reason`, `time`, and `device_id` are stored — never tokens or
secrets. See the inline `/diagnostics` additions block for the schema.

### Loop-state derivation (control loop)

The control loop (`backend/tools/device_control_loop.py`) reports every
transition as `loop.state_changed` and classifies `DeviceTransportError` as a
**connection** error (alongside `urllib.error.URLError`, `OSError`,
`TimeoutError`) so the loop enters `RECONNECTING` + backoff and, after the
transport recovers, resumes `POLLING` and executes the command — never
silently downgrading or faking a live link.

### `device_trust.json` schema (append-only)

`runtime-data/device_trust.json`, `schema_version: device_trust.v1`. Minimal,
zero-PII; the token is stored only as a `sha256` hash:

```json
{
  "schema_version": "device_trust.v1",
  "records": [
    {
      "record_id": "trust-1721500000000-0",
      "device_id": "prototype-device",
      "token_hash": "<sha256 hex of one-time token>",
      "paired_at": "2026-07-20T12:00:30+00:00",
      "status": "active",
      "issued_at": "2026-07-20T12:00:00+00:00",
      "revoked_at": null
    }
  ]
}
```

### Hard rules

- **No silent downgrade**: connection loss / transport drop is explicitly
  reported as `RECONNECTING` / `STOPPED`; mock vs real is disclosed via
  `is_mock` and `transport`.
- **Mock/real disclosure**: `bluetooth` and `serial` adapters are disclosed
  **stubs** (`is_mock=true`, `transport=ble`/`serial`), never real hardware.
- **Config-driven**: every new behavior keys off `AI_COMPANION_*` env vars;
  firmware network is off by default.
- **No adapter bypass**: the firmware, command, and trust paths never touch
  the device directly — all execution goes through `get_device_adapter()` +
  `run_once()`.
- **Minimal memory**: the trust store holds only `device_id`,
  `token_hash`, `paired_at`, and `revoked`; no plaintext token, no PII.
- **Clinical/age/consent gates untouched**: `dialogue.py` is unchanged;
  the Stage 1 gates remain the authoritative source for those boundaries.

## Sellable Stage 4 — AI Service Architecture (new)

Stage 4 adds cross-cutting AI-service safeguards around the provider call (it
wraps the orchestration layer only — `providers/*`, `asr/*`, and `tts/*` entity
methods are never modified). All behavior is config-driven (`AI_COMPANION_*`
env vars) and uses only the Python standard library. There is **no silent
degradation**: every boundary violation, rate-limit hit, budget breach, or
provider failure is an explicit error.

The cross-cutting pipeline, applied only around the provider call, is:

```text
rate_limit -> budget precheck -> content_safety(input)
  -> retry + circuit_breaker -> provider
  -> content_safety(output) -> metrics -> budget add -> clinical_guard
```

Provider selection defaults are all **mock**; the only real skeleton is the LLM
Doubao provider. Real ASR/TTS (whisper/azure) are explicitly **deferred** (their
factory returns a `DeferredASRProvider`/`DeferredTTSProvider` that raises on
call — surfacing a 503, never a silent mock success). No module may claim real
AI unless `can_claim_real_ai` is `true`. `is_mock` for content safety has a
single source of truth in `build_provider_status()["content_safety"]`.

### New endpoint: GET /ai/status

Read-only AI-service observability surface (schema `ai.service.status.v1`). It
aggregates live, in-memory metrics with no secrets or conversation plaintext.

```json
{
  "schema_version": "ai.service.status.v1",
  "time": "2026-07-21T00:00:00+00:00",
  "providers": { "asr": "mock", "llm": "mock", "tts": "mock" },
  "content_safety": {
    "enabled": true,
    "is_mock": true,
    "status": "planned_mock",
    "provider": "mock",
    "can_claim_real_ai": false
  },
  "rate_limit": {
    "algorithm": "token_bucket",
    "llm": { "remaining": 1000, "reset_at": null }
  },
  "circuit_breaker": { "llm": "closed" },
  "budget": {
    "session_tokens": { "used": 0, "limit": 20000, "remaining": 20000 },
    "daily_tokens": { "used": 0, "limit": 100000, "remaining": 100000 }
  },
  "metrics": {
    "request_count": 0,
    "latency_ms": { "p50": 0.0, "p95": 0.0, "max": 0.0 },
    "error_rate": 0.0,
    "token_usage": { "input": 0, "output": 0 },
    "rate_limited": 0,
    "budget_exceeded": 0,
    "circuit_open": 0
  },
  "events": { "last_event": null, "count": 0 }
}
```

Rules:

- `metrics` and `circuit_breaker` are in-memory; they reset on process restart
  and are never persisted to `state.json`.
- Only `time` / `kind` / `reason` are stored in `events` — never tokens, secrets,
  or conversation text.
- `content_safety.status` is `planned_mock` (mock) or `disabled` (when
  `AI_COMPANION_CONTENT_SAFETY_ENABLED=false`).

### GET /diagnostics — additions (`ai_service`)

`GET /diagnostics` (schema `diagnostics.v1`) now includes an `ai_service` block:

```json
{
  "ai_service": {
    "content_safety": { "enabled": true, "is_mock": true, "status": "planned_mock", "provider": "mock", "can_claim_real_ai": false },
    "rate_limit": { "algorithm": "token_bucket", "llm_remaining": 1000 },
    "circuit_breaker": { "llm": "closed" },
    "budget": {
      "session_tokens": { "used": 12, "limit": 20000, "remaining": 19988 },
      "daily_tokens": { "used": 12, "limit": 100000, "remaining": 99988 }
    },
    "metrics": { "request_count": 3, "latency_ms": { "p50": 1.2, "p95": 2.0, "max": 2.0 }, "error_rate": 0.0, "token_usage": { "input": 8, "output": 4 }, "rate_limited": 0, "budget_exceeded": 0, "circuit_open": 0 },
    "event_counts": { "rate_limited": 0, "budget_exceeded": 0, "circuit_open": 0, "content_safety": 0, "total": 0 }
  }
}
```

### GET /policy — additions (`ai_service`)

`GET /policy` (schema `policy.v1`) now includes an `ai_service` disclosure block
so clients can show the active safeguards and their config:

```json
{
  "ai_service": {
    "content_safety": { "enabled": true, "is_mock": true, "status": "planned_mock", "provider": "mock", "can_claim_real_ai": false },
    "rate_limit": { "algorithm": "token_bucket", "default_capacity": 1000, "default_refill_per_sec": 100 },
    "retry": { "max_attempts": 3, "base_ms": 200, "max_ms": 2000, "factor": 2.0, "jitter_ratio": 0.5 },
    "circuit_breaker": { "failure_threshold": 5, "cooldown_ms": 30000 },
    "budget": { "session_tokens": 20000, "daily_tokens": 100000 }
  }
}
```

### New error codes

| HTTP | `error` | Trigger |
| --- | --- | --- |
| `400` | `content_safety_violation` | input/output moderation (mock heuristic) flags self-harm / violence / sexual / clinical-overreach / PII-leak / prompt-injection |
| `429` | `rate_limited` | the per-kind token bucket (or sliding window) is exhausted; includes a `Retry-After` header |
| `429` | `budget_exceeded` | session or daily token budget exhausted (distinguished from rate-limit only by the `error` field) |
| `503` | `circuit_open` | the per-kind circuit breaker is open after sustained failures |

These join the existing codes. The **protocol-conflict clarification (hard)**
is preserved:

- `content_safety_violation` → **HTTP `400`** (NOT `422`).
- `clinical_boundary_violation` → **HTTP `422`** (unchanged).
- The two are distinguished **by the `error` field**, never by HTTP status
  alone. `422` stays reserved for `clinical_boundary_violation`; `400` stays
  reserved for `content_safety_violation` / `unknown_persona`.

#### Example: content-safety rejection (400)

```json
{
  "error": "content_safety_violation",
  "kind": "self_harm",
  "message": "content safety (self_harm) violation detected in input"
}
```

#### Example: rate-limit rejection (429 + Retry-After)

```json
{
  "error": "rate_limited",
  "kind": "llm",
  "remaining": 0,
  "reset_at": "2026-07-21T00:00:05+00:00",
  "message": "rate limit exceeded for llm"
}
```
HTTP header: `Retry-After: 5`

#### Deliberate partition: clinical vs content-safety

`clinical_overreach` (content safety) matches **only** a provider *claiming
clinical authority* (e.g. "我是执业医生") or *emergency medical instructions*
(e.g. "请立即拨打120"). It deliberately does **not** overlap with
`clinical_guard`'s `diagnosis_treatment` category ("我判断你得了抑郁症…"). A
clinical diagnosis reply is therefore caught by `clinical_guard` → `422
clinical_boundary_violation`, never by content safety → `400`.

### POST /session/message and POST /session/voice-message — gates (additive)

The Stage 1 gates (clinical `422`, age/consent `403`, unknown-persona `400`)
are unchanged. Stage 4 adds, before and after the provider call, the
rate-limit / budget / content-safety / retry-circuit cross-cutting above. A
violation short-circuits with its explicit error and the request is never
returned as a disguised success.

### POST /asr/transcribe — cross-cutting (additive)

ASR now also applies the rate-limit (per-`asr` bucket) and content-safety
(input) checks, consistent with the LLM path. A deferred/real ASR provider that
raises is surfaced as `503` (no silent mock). The existing `provider_not_ready`
(503) behavior for misconfigured real providers is unchanged.

### Config keys (Stage 4)

| Key | Default | Meaning |
| --- | --- | --- |
| `AI_COMPANION_CONTENT_SAFETY_PROVIDER` | `mock` | content-safety provider (mock heuristic; real is deferred) |
| `AI_COMPANION_CONTENT_SAFETY_ENABLED` | `true` | `false` → pass-through provider (still `is_mock=true`) |
| `AI_COMPANION_RATE_LIMIT_ALGO` | `token_bucket` | `sliding_window` selects the P1 algorithm (per kind) |
| `AI_COMPANION_RATE_LIMIT_LLM_CAPACITY` | `1000` | LLM token-bucket capacity (prototype default; tune down for production, e.g. `20`) |
| `AI_COMPANION_RATE_LIMIT_LLM_REFILL_PER_SEC` | `100` | LLM refill rate (prototype default; e.g. `2`) |
| `AI_COMPANION_RATE_LIMIT_LLM_WINDOW_MS` | `60000` | LLM sliding-window size (when `sliding_window` selected) |
| `AI_COMPANION_RATE_LIMIT_ASR_CAPACITY` | `1000` | ASR token-bucket capacity |
| `AI_COMPANION_RATE_LIMIT_ASR_REFILL_PER_SEC` | `100` | ASR refill rate |
| `AI_COMPANION_RATE_LIMIT_ASR_WINDOW_MS` | `60000` | ASR sliding-window size |
| `AI_COMPANION_RATE_LIMIT_TTS_CAPACITY` | `1000` | TTS token-bucket capacity |
| `AI_COMPANION_RATE_LIMIT_TTS_REFILL_PER_SEC` | `100` | TTS refill rate |
| `AI_COMPANION_RATE_LIMIT_TTS_WINDOW_MS` | `60000` | TTS sliding-window size |
| `AI_COMPANION_AI_RETRY_MAX_ATTEMPTS` | `3` | retry ceiling (total invocations) |
| `AI_COMPANION_AI_RETRY_BASE_MS` | `200` | backoff base |
| `AI_COMPANION_AI_RETRY_MAX_MS` | `2000` | backoff ceiling |
| `AI_COMPANION_AI_RETRY_FACTOR` | `2` | exponential backoff factor |
| `AI_COMPANION_AI_RETRY_JITTER_RATIO` | `0.5` | full-jitter ratio |
| `AI_COMPANION_AI_CIRCUIT_FAILURE_THRESHOLD` | `5` | consecutive failures to open the breaker |
| `AI_COMPANION_AI_CIRCUIT_COOLDOWN_MS` | `30000` | open-breaker cooldown before auto-recover |
| `AI_COMPANION_BUDGET_SESSION_TOKENS` | `20000` | session token budget (`0`/negative disables) |
| `AI_COMPANION_BUDGET_DAILY_TOKENS` | `100000` | daily token budget (`0`/negative disables) |
| `AI_COMPANION_WHISPER_API_BASE` / `AI_COMPANION_WHISPER_API_KEY` | (none) | required config for a real whisper ASR (deferred until implemented) |
| `AI_COMPANION_AZURE_SPEECH_ENDPOINT` / `AI_COMPANION_AZURE_SPEECH_KEY` | (none) | required config for real azure ASR/TTS (deferred until implemented) |

### Hard rules

- **No silent degradation**: rate-limit, budget, content-safety, and circuit
  breakers all surface explicit errors; a deferred/real ASR/TTS provider that
  raises is a `503`, never a mock success.
- **Content safety is mock**: the heuristic provider is always `is_mock=true`
  and discloses it everywhere (`/policy`, `/diagnostics`, `/ai/status`). It
  claims no real moderation AI.
- **Budget**: a `0`/negative limit is an explicit **disable** (not a silent
  "unlimited" pass); the caller still sees the limit.
- **Metrics are in-memory only**: they reset on restart and are not persisted
  to `state.json`; the `aiServiceEvents` ring buffer (most-recent 10) is the
  only persisted AI-service signal.
- **Provider boundaries are not bypassed**: cross-cutting code wraps
  `providers/*` / `asr/*` / `tts/*` entity methods; it never edits them.
- **Clinical/age/consent gates untouched** (Stage 1 remains authoritative).

## Sellable Stage 5 — Avatar Content Pipeline (new)

Stage 5 adds a reusable avatar visual state machine driven authoritatively by
the backend `avatar` block, rendered in native JS (zero third-party deps, no
React/animation/3D libs). The same 9-state vocabulary is the single source of
truth shared by the web frontend (`frontend/avatar.js`) and the device
`avatar_state` command, so web and device stay in lockstep. There is **no
silent degradation**: every backend error/intercept is reflected honestly as
`error`/`blocked` — a local mock reply is used **only** in the explicit
"离线演示模式" (Local demo) toggle, never as a silent fallback for a non-2xx
response.

### The 9-state avatar vocabulary

`services/avatar_state.AVATAR_STATES` (and the mirrored `frontend/avatar.js`
`AVATAR_STATES`) is the single source of truth:

| State | Meaning | Driver |
| --- | --- | --- |
| `idle` | 待机（轻微呼吸） | device idle |
| `listening` | 听写中（ASR 活动） | frontend-derived (voice mode) |
| `thinking` | 思考中（LLM 生成） | frontend-derived |
| `speaking` | 说话中 | backend `avatar.state=speaking` |
| `waking` | 唤醒过渡（上升） | backend `avatar.state=waking` |
| `homecoming` | 回家（上升 + 挥手） | backend `avatar.state=homecoming` (HOME_RE 命中) |
| `sleeping` | 休眠（低功耗） | device sleep |
| `error` | 错误 / 降级 | backend 非 2xx (503/429) 或后端不可达 |
| `blocked` | 边界拦截 | backend 400/422/403 |

`listening` and `thinking` are **frontend-derived** intermediate states (during
the `/asr/transcribe` and `/session/message` calls respectively). The terminal
states `speaking` / `waking` / `homecoming` come **only** from the backend
`avatar` block. The web channel does not invent its own state names.

### POST /session/message and POST /session/voice-message — `avatar` block

The 200 response now carries a top-level `avatar` block — the authoritative
terminal state, equal to the `avatar_state` device command payload:

```json
{
  "avatar": {
    "state": "speaking",
    "emotion": "friendly",
    "action": "idle_talk",
    "reason": null
  },
  "reply": { "emotion": "friendly", "action": "idle_talk", "...": "..." },
  "device_commands": [
    { "type": "avatar_state", "payload": { "state": "speaking", "emotion": "friendly", "action": "idle_talk" } },
    { "type": "audio_tts", "payload": { "...": "..." } }
  ]
}
```

Rules:

- `avatar.state` / `avatar.emotion` / `avatar.action` are identical to the
  `avatar_state` device command payload (web/device lockstep, single source).
- `avatar.reason` is `null` on a success path; it carries a human-readable
  reason **only** on an error response (`error`/`blocked`).
- The `avatar` block carries **no `is_mock`** field — `is_mock` has a single
  source in `build_provider_status()` and is never duplicated here.
- `waking` / `homecoming` derivation (orchestration layer, `dialogue.py`
  `_derive_avatar_state`):
  - session phase `idle`/`sleeping` **and** `HOME_RE` (`回来|回家|宝宝`) hit →
    `homecoming`; the provider text/action are kept untouched (no greeting
    prepended).
  - session phase `idle`/`sleeping` (no homecoming) → `waking`; a lightweight
    greeting is prepended to the reply and the action becomes `wake_and_wave`
    (or `listen` for `emotional_support`, `confirm` for `reminder`), then the
    device transitions to `speaking`.
  - otherwise → `speaking`.

### Error → avatar mapping (honest, no new codes)

The frontend (and the optional backend `build_avatar_error`, P1-1) maps Stage 4
error codes to `error`/`blocked` + a neutral caption. The backend attaches an
`avatar` block to every error response (wrapped with `with_avatar_error`):

| HTTP | `error` | Avatar `state` | Neutral caption |
| --- | --- | --- | --- |
| `503` | `provider_not_ready` / `circuit_open` / `provider_request_failed` | `error` | 服务降级：AI 暂不可用，请稍后 |
| `429` | `rate_limited` | `error` | 请求太频繁，请稍后再试 |
| `429` | `budget_exceeded` | `error` | 额度已用尽，请稍后再试 |
| `400` | `content_safety_violation` | `blocked` | 这条内容我需要先确认一下边界 |
| `422` | `clinical_boundary_violation` | `blocked` | 这个话题我需要先停一下 |
| `403` | `age_consent_required` | `blocked` | 这个模式需要先完成成年同意 |

Rules:

- A non-2xx HTTP response is rendered as `error`/`blocked` with the neutral
  caption and **never** falls back to a local mock reply (the silent
  `mockAiReply` fallback was removed).
- A network failure (no HTTP response at all) renders `error` ("后端未连接…")
  unless the explicit "离线演示模式" toggle is on, in which case a clearly
  labelled Local placeholder reply is used.
- The connection badge always reflects Local/offline — it never claims a real
  cloud connection.

### GET /diagnostics — `avatar.render` (honest disclosure)

`GET /diagnostics` now includes an `avatar` block disclosing the placeholder
render mode (the real 3D hologram renderer is deferred per the Decision Rule):

```json
{
  "avatar": { "render": "placeholder(deferred)" }
}
```

This is a read-only constant from `services.avatar_state.AVATAR_RENDER_MODE`;
it never polls or touches the provider layer.

### Hard rules

- **Single source of truth**: the 9-state vocabulary (`services.avatar_state`
  for backend, `frontend/avatar.js` for web) is the only state list; the device
  command allowlist (`ALLOWED_AVATAR_STATES`) mirrors it exactly.
- **No silent degradation**: every boundary / provider / rate / budget failure
  is reflected honestly; no local mock success for a non-2xx response.
- **No provider pollution**: Stage 5 logic lives only in the orchestration
  layer (`services/avatar_state.py`, `dialogue.py`) and `server.py`;
  `providers/*`, `asr/*`, `tts/*` entity methods are untouched.
- **Minimal memory**: no plaintext dialogue is persisted by the avatar layer;
  idle/sleep thresholds are fetched from `/diagnostics` (`session.idle_ms` /
  `sleep_ms`) and reused via `SessionPhaseTracker`, never hardcoded.



