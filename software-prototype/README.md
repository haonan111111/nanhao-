# 3D AI Companion Software Prototype

This is a hardware-independent test console for the desktop AI companion device.
It lets us validate product behavior before the final hologram/display module is selected.

## What It Tests

- Device state flow: boot, wake, sleep, reconnect, low battery, overheating.
- AI interaction flow: user input -> simulated ASR -> simulated LLM -> simulated TTS -> avatar action.
- Memory policy: summary memory by default, full history only when explicitly enabled.
- Product policy: visible privacy, provider disclosure, and high-risk capability boundaries.
- Reminder tools: reminders, todo, alarm-like entries, weather placeholder.
- Hardware adapter boundary: all device-facing behavior is isolated behind a mock adapter.

## How To Run

Recommended Windows one-command startup:

```powershell
& "C:\Users\Administrator\Documents\New project\software-prototype\scripts\Start-Prototype.ps1"
```

Or double-click:

```text
Start-Prototype.cmd
```

Recommended demo-mode startup:

```powershell
& "C:\Users\Administrator\Documents\New project\software-prototype\scripts\Start-MvpDemo.ps1" -OpenBrowser
```

Or double-click:

```text
Start-MvpDemo.cmd
```

Demo mode starts the backend, runs the MVP demo acceptance check, and opens the
frontend only after the scripted demo scenarios pass.
It also writes a JSON result report to `runtime-data\mvp-demo-report.json` by
default. Pass `-ReportFile "C:\path\to\mvp-demo-report.json"` to choose a
different report location.

The startup script first runs the readiness gate, launches the backend, waits
for `/health` and `/diagnostics`, runs the end-to-end smoke check, and prints
the frontend URL.

Run the MVP demo acceptance check against a running backend:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "C:\Users\Administrator\Documents\New project\software-prototype\scripts\Run-MvpDemo.ps1"
```

It verifies five repeatable demo scenarios: readiness visibility, homecoming
wake, companion chat, reminder creation, and memory privacy. The script exits
non-zero if any scenario fails, and prints structured JSON for the result.
The JSON includes an `evaluation` summary with pass/blocked status, scenario
counts, pass rate, and failed-scenario errors for review.
Use `-ReportFile "C:\path\to\mvp-demo-report.json"` to save the same result as a
reviewable artifact.
`Run-MvpDemo.ps1` is a non-formal lower-level entrypoint for checking a running
backend. It does not require formal sample-test context, so a supplier report
created through it without that context must be classified as `needs_review`,
even when the automatic MVP evaluation passes. Use `Run-MvpSample.ps1` and
`-TestOperator` for formal supplier sample runs.

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "C:\Users\Administrator\Documents\New project\software-prototype\scripts\Run-MvpDemo.ps1" -SupplierName "Vendor A" -HardwareSampleId "sample-001" -FirmwareVersion "fw-0.3.1" -HardwareNotes "first bench sample"
```

Recommended supplier-sample run with automatic report naming:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "C:\Users\Administrator\Documents\New project\software-prototype\scripts\Run-MvpSample.ps1" -SupplierName "Vendor A" -HardwareSampleId "sample-001" -FirmwareVersion "fw-0.3.1" -TestBatchId "batch-202607" -TestOperator "QA One" -TestLocation "Bench 3" -TestPurpose "supplier_sample" -TestNotes "room light, first run" -UpdateComparison
```

The sample runner requires supplier, sample, and test-operator identifiers. It writes `hardware_sample` identity separately from `sample_test_record` context, including a timezone-aware test timestamp. Use `-ReviewStatus "needs_review"` together with `-ReviewNotes` when a physical or experience issue needs human review.

Add `-UpdateComparison` to refresh `runtime-data\mvp-report-comparison.csv`
after the sample run, or pass `-ComparisonFile "C:\path\to\comparison.csv"` to
choose the comparison output path.

Compare multiple saved MVP demo reports:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "C:\Users\Administrator\Documents\New project\software-prototype\scripts\Compare-MvpReports.ps1" -ReportsDir "C:\path\to\mvp-reports" -Format csv -OutputFile "C:\path\to\mvp-report-comparison.csv"
```

The comparison output can be `csv`, `json`, or `jsonl`. It includes `sample_run_status`, test timestamp/operator/location/purpose/notes, review fields, supplier/sample/firmware fields, pass rate, adapter state, and scenario failures. A passing sample-run status is not a procurement acceptance decision. See `docs/MVP_SAMPLE_ACCEPTANCE.md` before testing supplier hardware.

Open `index.html` directly in a browser.

No Node, build tool, or network access is required. A local Python 3.12 runtime
is required for the backend. On Windows, the startup script first checks for the
workspace Python runtime, then tries Python Manager with `pymanager exec -3.12`.
If Python 3.12 cannot be verified, startup fails instead of falling back to a
lower-confidence runtime.

To run the readiness gate directly:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "C:\Users\Administrator\Documents\New project\software-prototype\scripts\Check-Readiness.ps1"
```

For API-mode testing, run:

```powershell
pymanager exec -3.12 "C:\Users\Administrator\Documents\New project\software-prototype\backend\server.py"
```

Then open:

```text
http://127.0.0.1:8787
```

## Replacement Points Later

- Replace `MockDeviceAdapter` with Wi-Fi / serial / BLE / HTTP hardware integration.
- Add a real LLM provider under `backend/services/providers/` and select it with `AI_COMPANION_LLM_PROVIDER`.
- Add a real ASR provider under `backend/services/asr/` and select it with `AI_COMPANION_ASR_PROVIDER`.
- Replace browser speech simulation with real microphone capture on the target device.
- Replace CSS avatar with Unity/video/rendered asset output once the display module is known.

## LLM Provider

Current provider:

```text
AI_COMPANION_LLM_PROVIDER=mock
```

Local provider configuration template:

```text
.env.example
```

Copy it to `.env` before filling local provider settings. Real `.env` files are
ignored by Git; `.env.example` is intentionally safe to commit.

Run the provider self-check without making any external AI calls:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "C:\Users\Administrator\Documents\New project\software-prototype\scripts\Check-Providers.ps1" -EnvFile "C:\Users\Administrator\Documents\New project\software-prototype\.env"
```

Exit code `0` means the selected providers are locally ready for the current
prototype mode. Exit code `2` means at least one selected real provider is
missing configuration or unsupported. The output lists missing config names
only and must not print secret values.

Run the LLM provider probe:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "C:\Users\Administrator\Documents\New project\software-prototype\scripts\Probe-Provider.ps1" -EnvFile "C:\Users\Administrator\Documents\New project\software-prototype\.env"
```

The probe does not call a real provider by default. When `doubao` is configured,
it exits `3` until network probing is explicitly allowed:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "C:\Users\Administrator\Documents\New project\software-prototype\scripts\Probe-Provider.ps1" -EnvFile "C:\Users\Administrator\Documents\New project\software-prototype\.env" -AllowNetwork
```

Provider probe exit codes:

- `0`: selected LLM provider responded through the expected provider boundary.
- `2`: selected LLM provider is missing required config or unsupported.
- `3`: a real provider is configured, but network probing was not explicitly allowed.
- `4`: a real provider call was attempted and failed visibly.

Probe output is structured JSON and must not print secret values.

Real LLM provider responses must return valid JSON content with these non-empty
string fields:

```text
text, tts_text, display_text, intent, emotion, action
```

Malformed content, missing fields, empty fields, or non-string fields fail the
probe and session call visibly instead of being normalized into a successful
reply.

Optional Doubao skeleton:

```powershell
$env:AI_COMPANION_LLM_PROVIDER="doubao"
$env:AI_COMPANION_DOUBAO_API_BASE="<your-openai-compatible-base-url>"
$env:AI_COMPANION_DOUBAO_API_KEY="<your-api-key>"
$env:AI_COMPANION_DOUBAO_MODEL="<your-model-id>"
```

If Doubao is selected but required config is missing, provider status reports
`not_ready` and session calls return `503` instead of silently falling back to
`mock`. If a real provider is configured but the runtime request fails, the
request fails visibly; it must not be presented as a successful mock response.

Provider readiness:

```text
GET /providers/status
```

Provider boundary:

```text
backend/services/providers/base.py
backend/services/providers/mock.py
backend/services/providers/doubao.py
backend/services/providers/factory.py
```

The HTTP server should not call model APIs directly.

## ASR Provider

Current provider:

```text
AI_COMPANION_ASR_PROVIDER=mock
```

Provider boundary:

```text
backend/services/asr/base.py
backend/services/asr/mock.py
backend/services/asr/factory.py
```

The `/asr/transcribe` endpoint currently supports text-based simulation. The
frontend API mode uses `/session/voice-message`, which runs:

```text
mock ASR -> session message -> mock TTS metadata -> device commands
```

This keeps the phone/device recording pipeline testable before real microphone
input or cloud speech recognition is connected.

## TTS Provider

Current provider:

```text
AI_COMPANION_TTS_PROVIDER=mock
```

Provider boundary:

```text
backend/services/tts/base.py
backend/services/tts/mock.py
backend/services/tts/factory.py
```

The `audio_tts` device command already includes placeholder audio metadata:

- `mode`
- `provider`
- `audio_url`
- `audio_base64`
- `mime_type`
- `duration_ms`

## API Contract

The current response contract is documented in:

```text
docs/API_PROTOCOL.md
```

The key rule is that product behavior should read structured fields:

- `reply`
- `memory_ops`
- `tool_calls`
- `device_commands`
- `state`

Do not parse free-form chat text to drive hardware behavior.

For local debugging, the backend exposes:

```text
GET /diagnostics
GET /policy
GET /providers/status
GET /device/adapter/status
```

The frontend shows these in the diagnostics and safety policy panels. Use them
to inspect selected providers, queue counts, event counts, memory state, uptime,
available endpoints, mock disclosure, provider readiness, device adapter
readiness, and capability boundaries. Do not use diagnostics fields to drive
hardware behavior.

The product roadmap is tracked in:

```text
docs/PRODUCT_ROADMAP.md
```

Voice input clients should prefer:

```text
POST /session/voice-message
```

Hardware adapters should consume commands with:

```text
GET /device/commands/pending
POST /device/commands/ack
```

Each queued command includes `command_id`. The adapter should acknowledge a
command only after the local device action succeeds.

## Device Adapter

Current adapter:

```text
AI_COMPANION_DEVICE_ADAPTER=mock
```

Adapter boundary:

```text
backend/services/device_adapters/base.py
backend/services/device_adapters/http.py
backend/services/device_adapters/mock.py
backend/services/device_adapters/factory.py
backend/services/device_adapter_status.py
```

The backend server owns queueing, validation, TTL, retry limits, and ack
tracking. The device adapter owns only local command execution. A real supplier
integration should add a new adapter behind this boundary, for example:

- HTTP/Wi-Fi adapter: translate each command to the vendor's local HTTP API.
- SDK adapter: call a vendor SDK from `execute(command)`.
- Serial adapter: serialize commands to a whitelisted serial protocol.
- Asset playback adapter: map commands to pre-rendered asset playback.

Unsupported adapter names fail visibly instead of falling back to mock hardware.

Device adapter readiness:

```text
GET /device/adapter/status
```

This reports the selected adapter, required config, missing config, and
supported adapter names without exposing token values. It checks configuration
readiness only; use the probe command below for execution validation.

HTTP supplier adapter skeleton:

```powershell
$env:AI_COMPANION_DEVICE_ADAPTER="http"
$env:AI_COMPANION_DEVICE_HTTP_BASE_URL="http://127.0.0.1:9000"
$env:AI_COMPANION_DEVICE_HTTP_COMMAND_PATH="/commands/execute"
$env:AI_COMPANION_DEVICE_HTTP_TOKEN="<optional-local-token>"
```

The HTTP adapter posts one command as JSON and acknowledges it only when the
supplier endpoint returns JSON with `ok: true`. Missing base URL or unsupported
adapter names fail visibly. Serial and SDK adapters are intentionally not
enabled until a supplier protocol or SDK is available.

Run the device adapter probe before connecting a supplier sample:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "C:\Users\Administrator\Documents\New project\software-prototype\scripts\Probe-DeviceAdapter.ps1" -EnvFile "C:\Users\Administrator\Documents\New project\software-prototype\.env"
```

The probe does not contact a supplier endpoint by default. When `http` is
configured, it exits `3` until network probing is explicitly allowed:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "C:\Users\Administrator\Documents\New project\software-prototype\scripts\Probe-DeviceAdapter.ps1" -EnvFile "C:\Users\Administrator\Documents\New project\software-prototype\.env" -AllowNetwork
```

Device adapter probe exit codes:

- `0`: selected adapter executed the safe probe command and returned an ackable result.
- `2`: selected adapter is missing required config or unsupported.
- `3`: HTTP supplier probing was not explicitly allowed.
- `4`: adapter execution was attempted and failed visibly.

Probe output is structured JSON and must not print token or secret values.

For local hardware-loop simulation, run one polling cycle with:

```powershell
pymanager exec -3.12 "C:\Users\Administrator\Documents\New project\software-prototype\backend\tools\mock_device_runner.py"
```

The mock runner polls pending commands, posts simulated device events, and
acknowledges successfully executed commands.

Select the adapter explicitly when needed:

```powershell
pymanager exec -3.12 "C:\Users\Administrator\Documents\New project\software-prototype\backend\tools\mock_device_runner.py" --adapter mock
```

To validate the full local software loop against a running backend:

```powershell
pymanager exec -3.12 "C:\Users\Administrator\Documents\New project\software-prototype\backend\tools\e2e_smoke.py"
```

This sends a mock voice message, verifies device commands were queued, runs the
mock device runner, checks that pending commands are acknowledged, and confirms
device events were written.

To validate the fuller MVP demo script against a running backend:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "C:\Users\Administrator\Documents\New project\software-prototype\scripts\Run-MvpDemo.ps1"
```

Add `-ReportFile "C:\path\to\mvp-demo-report.json"` when you need a saved JSON
record for supplier or internal review.

## Current Assumptions

- Device is standalone and Wi-Fi connected.
- AI processing is cloud-based.
- Display hardware is not fixed yet, so avatar rendering is simulated.
- First software goal is behavior validation, not final visual fidelity.
