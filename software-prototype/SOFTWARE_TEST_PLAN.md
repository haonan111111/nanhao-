# 软件测试开发计划

## 目标

在硬件模组未定前，先验证产品核心软件闭环：

1. 用户唤醒设备。
2. 设备进入数字人醒来状态。
3. 用户发起语音/文本输入。
4. 云端 AI 生成回复。
5. 设备播放语音并驱动口型、表情、动作。
6. 根据用户授权保存摘要记忆或完整历史。
7. 支持基础生活提醒工具。

## 当前阶段：本地模拟

交付物：`index.html` 静态测试台。

当前只模拟：

- 设备连接、唤醒、休眠、异常。
- ASR/LLM/TTS 的链路状态。
- AI 回复策略。
- 摘要记忆与完整历史开关。
- 提醒创建。
- 事件日志。

当前不做：

- 真实麦克风录音。
- 真实 ASR/TTS/LLM API 调用。
- 真实硬件通信。
- 最终数字人视觉质量。
- 支付、会员、账号体系。

## 后端 API 骨架

已提供无依赖 Python 服务：`backend/server.py`。

对话服务已拆分：

- `backend/services/dialogue.py`：会话编排、记忆操作、工具调用、设备指令。
- `backend/services/providers/base.py`：LLM Provider 接口。
- `backend/services/providers/mock.py`：当前规则模拟 Provider。
- `backend/services/providers/doubao.py`：豆包 OpenAI-compatible Provider 骨架。
- `backend/services/providers/factory.py`：Provider 选择入口。
- `backend/services/tts/base.py`：TTS Provider 接口。
- `backend/services/tts/mock.py`：当前 TTS 占位 Provider。
- `backend/services/tts/factory.py`：TTS Provider 选择入口。

Provider 环境变量：

```powershell
$env:AI_COMPANION_LLM_PROVIDER="mock"
```

豆包骨架启用方式：

```powershell
$env:AI_COMPANION_LLM_PROVIDER="doubao"
$env:AI_COMPANION_DOUBAO_API_BASE="<your-openai-compatible-base-url>"
$env:AI_COMPANION_DOUBAO_API_KEY="<your-api-key>"
$env:AI_COMPANION_DOUBAO_MODEL="<your-model-id>"
```

配置不完整时，`/providers/status` 必须返回 `not_ready`，会话接口必须返回 `503`，不能静默降级到 `mock`。
真实 Provider 运行时调用失败也必须显式失败，不能被展示成一次成功的 mock 回复。

TTS 环境变量：

```powershell
$env:AI_COMPANION_TTS_PROVIDER="mock"
```

当前 `audio_tts` 指令会返回占位音频元数据，供前端和硬件适配层提前验证调度字段。

当前接口：

- `/session/message`：发送用户文本，返回回复、情绪、动作。
- `/memory/summary`：读取和更新摘要记忆。
- `/memory/full-history`：完整历史开关与删除。
- `/reminders`：创建、查询、删除提醒。
- `/device/events`：接收设备状态事件。
- `/device/commands`：读取或写入设备指令队列。

接口协议：

```text
docs/API_PROTOCOL.md
```

运行方式：

```powershell
pymanager exec -3.12 "C:\Users\Administrator\Documents\New project\software-prototype\backend\server.py"
```

打开：

```text
http://127.0.0.1:8787
```

## 硬件确定后的替换点

根据供应商接口替换 `MockDeviceAdapter`：

- SDK 接口：封装成 `SdkDeviceAdapter`。
- HTTP/Wi-Fi 接口：封装成 `HttpDeviceAdapter`。
- 串口接口：封装成 `SerialDeviceAdapter`。
- 只支持素材播放：增加 `AssetPlaybackAdapter`，把实时互动降级为预渲染素材切换。

## 第一版验收标准

- 用户输入“宝宝我回来啦”，设备进入醒来状态并回复。
- 用户输入“今天有点累”，AI 进入情绪支持话术。
- 用户输入“明晚 8 点提醒我运动”，提醒列表产生记录。
- 完整历史默认关闭，开启后才保存完整对话。
- 设备异常能显示错误状态并写入日志。

## Current ASR Test Scope

- `/asr/transcribe` accepts text-based simulation input and returns a normalized transcript.
- `/session/voice-message` runs ASR output through the session reply and device-command protocol.
- `/device/commands/pending` and `/device/commands/ack` support hardware-side command polling and execution acknowledgement.
- `backend/tools/mock_device_runner.py` simulates one hardware polling cycle and verifies command acknowledgement behavior.
- `backend/tools/e2e_smoke.py` validates the full voice-message to device-ack software loop against a running backend.
- `backend/tools/mvp_demo_check.py` validates the repeatable MVP demo scenarios against a running backend: readiness visibility, homecoming wake, companion chat, reminder creation, and memory privacy.
- `scripts/Check-Readiness.ps1` verifies Python 3.12, required files, port 8787, `/diagnostics`, diagnostics schema, and backend version before startup proceeds.
- `scripts/Start-Prototype.ps1` runs the readiness gate, starts the backend, waits for health and diagnostics, and runs the end-to-end smoke check.
- `scripts/Run-MvpDemo.ps1` is a non-formal lower-level entrypoint that wraps the MVP demo check with Python 3.12 verification, no fallback runtime, and optional JSON report output. Supplier reports created without formal sample-test context must be classified as `needs_review`.
- `scripts/Start-MvpDemo.ps1` starts the backend with readiness checks, runs the MVP demo check, writes the demo report, and only then opens the frontend when requested.
- `scripts/Run-MvpSample.ps1` is the formal supplier-sample entrypoint: it requires supplier/sample identifiers and `TestOperator`, writes a timestamped report under `runtime-data\mvp-reports`, and can refresh the comparison CSV when requested.
- `scripts/Compare-MvpReports.ps1` compares saved MVP demo reports as CSV, JSON, or JSONL for supplier/sample review.
- `Start-MvpDemo.cmd` is the double-click entrypoint for a local demo session.
- `/diagnostics` and the frontend diagnostics panel expose provider, device adapter, queue, event, memory, and uptime status for local debugging.
- `/policy` and the frontend safety policy panel expose privacy defaults, provider disclosure, and blocked/restricted capability boundaries.
- `/providers/status` and the frontend provider readiness panel expose mock/real provider status, missing config, and real-AI claim readiness.
- `/device/adapter/status` exposes selected hardware adapter readiness, missing config, and unsupported adapter names without executing hardware commands.
- Startup checks require both `/health` and `/diagnostics`, so an older backend on port 8787 is not mistaken for the current prototype.
- Empty ASR input is rejected with `400`.
- Real microphone recording and real speech recognition are still replacement points.
- ASR provider selection is isolated behind `AI_COMPANION_ASR_PROVIDER`.

## Provider Configuration Self-Check

- `software-prototype/.env.example` documents selectable provider environment variables without real secret values.
- Real `.env` files stay ignored by Git, while `software-prototype/.env.example` remains trackable.
- `scripts/Check-Providers.ps1` loads a local env file into the current process only, calculates provider readiness, and exits without calling external AI services.
- The provider check exits `0` for the default mock prototype configuration.
- The provider check exits `2` when a selected real provider is missing required config or is unsupported.
- The provider check output may list missing config names, but must not print secret values such as API keys.
- `backend/tools/provider_probe.py` probes the selected LLM provider through the same provider factory used by session calls.
- `scripts/Probe-Provider.ps1` wraps the provider probe with Python 3.12 verification and env-file loading.
- Provider probing does not call real vendor APIs unless `--allow-network` / `-AllowNetwork` is explicitly passed.
- Provider probing exits `3` when a real provider is configured but network probing is not explicitly allowed.
- Provider probing exits `4` when a real provider call fails, and error output must redact secret values.
- Tests use a local OpenAI-compatible HTTP server to validate network behavior without contacting external vendors.
- Real LLM provider content must be valid JSON with non-empty string fields: `text`, `tts_text`, `display_text`, `intent`, `emotion`, and `action`.
- Non-JSON content, missing required fields, empty required fields, or non-string required fields must fail visibly instead of being normalized into a successful reply.

## Device Command Safety Gate

- Hardware-facing commands must pass `services/device_commands.py` before entering the pending command queue.
- Allowed command types are `avatar_state`, `audio_tts`, and `reminder_sync`.
- Unsupported command types return `400 device_command_invalid`.
- Command payloads reject missing required fields, unknown fields, unsafe enum values, and oversized TTS text.
- Session-generated commands and manual `/device/commands` posts use the same validator.
- Devices report supported command types with a `device.capabilities` event.
- Unsupported reported capabilities return `400 device_capabilities_invalid`.
- Sessions targeting a registered device only queue commands supported by that device and report skipped commands with `unsupported_by_device`.
- `/device/commands/pending?device_id=<id>` supports device-specific polling.
- Queued commands include stable `command_id`, `ttl_ms`, `expires_at`, `attempt_count`, `max_attempts`, and `last_delivered_at`.
- Expired commands and commands that reach `max_attempts` are dropped from pending and reported in the pending response.
- Manual device commands may use caller-provided `command_id` for idempotent retry without duplicate queue entries.
- `/device/commands/ack` rejects wrong-device acknowledgements without removing the other device's command.
- `backend/tools/mock_device_runner.py` polls pending commands with its own `device_id`.
- `backend/services/device_adapters/` defines the hardware adapter contract used by runner tools.
- `backend/services/device_adapter_status.py` defines non-executing adapter readiness status used by diagnostics and `/device/adapter/status`.
- `AI_COMPANION_DEVICE_ADAPTER=mock` selects the current mock adapter; unsupported adapter names fail visibly.
- `AI_COMPANION_DEVICE_ADAPTER=http` requires `AI_COMPANION_DEVICE_HTTP_BASE_URL` before it can execute commands.
- `/diagnostics` includes `device_adapter` and `device_adapter_readiness`, and the frontend diagnostics panel displays the selected adapter status.
- `backend/tools/device_adapter_probe.py` probes the selected adapter through the same adapter factory.
- `scripts/Probe-DeviceAdapter.ps1` wraps the probe with Python 3.12 verification and env-file loading.
- Device adapter probing exits `0` for default mock, `2` for missing or unsupported adapter config, `3` when HTTP network probing is not explicitly allowed, and `4` for visible execution failure.
- Device adapter probing must not contact a supplier HTTP endpoint unless `--allow-network` / `-AllowNetwork` is explicitly passed.
- The HTTP supplier adapter posts structured command JSON and only acknowledges when the supplier endpoint returns `ok: true`.
- HTTP adapter transport errors, vendor failure responses, and unsupported adapter names must not leak token values.
- Device runners acknowledge only commands whose adapter execution result sets `should_ack=true`.
- Future SDK, serial, BLE, or asset-playback hardware integrations must be added behind the adapter boundary.

## MVP Demo Acceptance

- The MVP demo check must pass before presenting the software as a repeatable demo build.
- `readiness_visibility` requires `/health`, `/diagnostics`, `/policy`, `/providers/status`, and `/device/adapter/status` to be reachable and non-blocking.
- `homecoming_wake` requires the homecoming prompt to produce `intent=homecoming`, `action=wake_and_wave`, and executable avatar/TTS commands.
- `companion_chat` requires the emotional-support prompt to produce `intent=emotional_support`, `action=listen`, and executable avatar/TTS commands.
- `reminder_creation` requires a reminder tool call, persisted reminder state, a `reminder_sync` command, and successful command acknowledgement.
- `memory_privacy` requires full history to stay empty while disabled and to write only after explicit opt-in.
- Demo report output must preserve the same structured `mvp.demo_check.v1` result that is printed to the console, include an `mvp.demo_evaluation.v1` pass-rate and failure summary, and default to `runtime-data\mvp-demo-report.json` in the startup flow.
- Supplier/sample metadata must be recorded under `mvp.hardware_sample.v1` for traceability, but must not change the MVP pass/fail decision.
- Test batch metadata must be recorded as optional traceability data and must appear in report comparison output when supplied.
- Sample-run report filenames must include a timestamp plus sanitized supplier/sample identifiers so repeated runs do not overwrite earlier evidence.
- Sample-run comparison refresh must reuse `Compare-MvpReports.ps1` and write a CSV only when explicitly requested.
- Report comparison output must use saved MVP demo reports only and flatten supplier/sample, firmware, adapter, pass-rate, and failure fields without changing the source report files.
- Formal supplier sample runs require supplier name, hardware sample ID, and test operator before startup.
- Test context must be recorded under `mvp.sample_test_record.v1` with a timezone-aware timestamp; blank optional text is stored as null.
- `review_status=needs_review` requires review notes and must not change automatic `ok`, `evaluation.status`, or process exit-code behavior.
- Comparison output must classify automatic runs whose `evaluation.status` is not `pass` as `blocked`; classify as `pass` only reports with a complete, semantically valid, unflagged `mvp.sample_test_record.v1`; and classify as `needs_review` manually flagged reports or records that are missing, incomplete, schema-invalid, timestamp-format/timezone-invalid, missing an operator, use an invalid purpose, contain invalid optional text, or violate conditional notes rules.
- Sample reports and operator notes must not include credentials, Tokens, Wi-Fi passwords, or complete user conversations.
