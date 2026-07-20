# 架构设计：可售产品阶段 3 — 设备通信架构（Architecture: Sellable Stage 3 — Device Communication）

> 架构师：高见远（Bob / software-architect）
> 团队：`software-sellable-p3-device-comms`
> 上游 PRD：`docs/prd-sellable3-device-comms.md`（增量 PRD，384 行）
> 代码基线：`F:\New project\software-prototype\`（Python 3.12 标准库后端 + vanilla JS 前端，零新增第三方依赖）
> 本文档**只做架构设计 + 任务分解，不含实现代码**。结构/风格对齐 `docs/architecture-sellable1-policy-risk.md`。
> 主理人（齐活林）已拍板的 6 个待确认问题：**全部采纳 PM 推荐 ★**，设计中不再变更（见 §8）。

---

## 1. 实现方案 + 框架选型

### 1.1 技术约束（与阶段 1 + 全局硬约束一致，不可削弱）

| 约束 | 本阶段落点 |
| --- | --- |
| 零新增第三方依赖 | 全部用 `json` / `os` / `hashlib` / `secrets` / `datetime` / `enum` / `pathlib` / `typing` / `urllib`（均在用）等标准库 |
| 配置驱动（`AI_COMPANION_*`） | transport 选择、退避、配对 TTL、ack 超时、固件源、传输掉线模拟均由环境变量驱动 |
| 无静默降级 | 配对失败 / 重连耗尽 / 固件失败 / 传输降级必须显式报错或状态可见；绝不回退宽松默认 |
| mock/real 显式披露 | `is_mock` 来自 `build_device_adapter_status()`（spec 驱动），绝不循环推断；BLE/serial/stub 必 `is_mock=true` 并标注「非真实硬件」 |
| 不绕过 adapter 边界 | 一切设备通信走 `device_adapters` + `device_commands.validate_device_command` + `run_once`/`ack`；新 transport 仅作为新 adapter 接入 |
| 记忆最小化优先 | 信任存储仅存 `device_id` + `token_hash` + `paired_at` + `revoked` 状态；不存对话/令牌明文 |
| 临床/年龄/同意门禁不受影响 | 不碰 `dialogue.py` 门禁；回归 `test_gates_invariant.py` / `test_api_policy.py` 必须保持通过 |

### 1.2 关键设计决策

1. **统一 transport 决策模块 = 扩展既有 `factory.py` + `device_adapter_status.py`，不重造**
   - `AI_COMPANION_DEVICE_ADAPTER` 可取值扩展到 `mock` / `http`（Wi-Fi 物理链路）/`bluetooth`(stub) / `serial`(stub)；默认 `mock`（可本地运行）。
   - `SUPPORTED_ADAPTERS` 扩展为 `["http","mock","bluetooth","serial"]`；`get_device_adapter()` 新增 `bluetooth`/`serial` 分支返回 `BluetoothStubAdapter` / `SerialStubAdapter`；未知名仍 `raise DeviceAdapterConfigError`（绝不静默回退 mock）。
   - `ADAPTER_SPECS` 新增 `bluetooth`/`serial` 条目：`is_mock=True`、`required_config=[]`、`transport` 字段（`ble`/`serial`）；`http`→`transport="wifi"`、`mock`→`transport="mock"`。`/device/adapter/status` 的 `adapter` 块新增 `transport` 字段，`supported_adapters` 含新项。

2. **新 adapter 作为 stub 接入 `DeviceAdapter` Protocol（不绕边界）**
   - `BluetoothStubAdapter`（`name="bluetooth_stub"`）、`SerialStubAdapter`（`name="serial_stub"`）实现 `DeviceAdapter`：`capabilities()` 复用 `default_device_capabilities()`，`execute()` 以 mock 语义执行命令但 `event_type`/`detail` 标注 transport（如 `bluetooth_stub.command_executed`）。
   - stub **不假装物理连接**：`execute()` 在 `AI_COMPANION_DEVICE_SIMULATE_TRANSPORT_DROP=true` 时主动 `raise DeviceTransportError`（新增于 `device_adapters/base.py`）。
   - `loop.state_changed` 的 `adapter` 字段如实反映 `bluetooth_stub`/`serial_stub`/`http_device`/`mock_device`（沿用既有 `self.adapter.name`）；`is_mock` 取自 `build_device_adapter_status()`，循环绝不推断。

3. **配对 + 信任存储 = append-only `runtime-data/device_trust.json`（复用 `consents.json` 账本模式）**
   - 与 `ConsentLedger` 同口径：不编辑历史，撤回/失效 = 追加一条新记录；"是否已配对"以**该 device_id 最新一条记录**的 `status` 为准（`active`=已配对；`pending`/`revoked`=未配对）。
   - 流程：`POST /device/pair` → 生成**一次性**配对令牌（仅返回明文一次，永不落盘）→ 落一条 `status="pending"` 记录（仅存 `token_hash=sha256(token)`）；`POST /device/pair/confirm {device_id, token}` → 比对 `pending` 记录的 `token_hash`，匹配则追加一条 `status="active"`（`paired_at` 写入）；`POST /device/unpair` → 追加 `status="revoked"`（`revoked_at` 写入）。
   - 令牌哈希用 `hashlib.sha256`，明文令牌只在 `POST /device/pair` 响应里出现一次；`/device/trust` 只读摘要**不暴露 `token_hash`**，仅 `device_id` + `paired` + `paired_at`。
   - 门禁：向**未配对设备** `POST /device/commands` 或发命令执行类 `device_events` → 显式 `403 device_not_paired`，不执行、不静默接受。注意：配对端点自身、`loop.state_changed` 等控制类事件**不受门禁**（避免鸡生蛋问题）；能力协商 `device.capabilities` 也不受门禁（是配对前的握手）。

4. **命令确认强化 = 扩展既有 `device_commands.py` + `run_once` + 新 `nack` 端点（建立在 TTL/attempts/幂等/ack 之上）**
   - `DeviceExecutionResult` 新增 `nack: bool = False` 字段（向后兼容，默认 `False`）。
   - `drop_undeliverable_device_commands()` 扩展：新增 `ack_timeout` 掉线原因——命令已被投递（`last_delivered_at` 非空）且 `now - last_delivered_at > AI_COMPANION_DEVICE_ACK_TIMEOUT_MS` 且仍未 ack → `reason="ack_timeout"`，移出 pending 并记入 `deviceCommandDrops`。
   - 新增 `nack_device_commands(state, body)`：设备执行失败（`result.success=False` 且 `result.nack=True`）时，`run_once` 调用 `client.nack_commands(...)` → 服务器移除该命令（不重播）、记入 `deviceCommandDrops`（`reason="nack"`）、计 `commands_failed` 且事件含 `nack`（非 `ack`）。既有 `success=False` 且 `nack=False` 维持原"留在 pending 重试直到 max_attempts"语义（不破坏既有 runner/控制环测试）。
   - TTL 过期（`reason="expired"`）沿用既有逻辑，确保进 `deviceCommandDrops` 且触发一条 `command.expired` 设备通信事件。
   - **既有幂等(409)/`device_id` 绑定 ack/不削弱**；新端点 `POST /device/commands/nack` 与既有 `ack` 对称。

5. **固件升级路径 = 状态机 `FirmwareManager`（stub 可执行、真实源待硬件）**
   - `FirmwareDescriptor`：来源 `AI_COMPANION_FIRMWARE_DESCRIPTOR_URL`（URL）或 `AI_COMPANION_FIRMWARE_DESCRIPTOR_FILE`（本地文件）；含 `target_version` / `checksum` / `steps[]`。真实网络拉取**仅当** `AI_COMPANION_FIRMWARE_ALLOW_NETWORK=true` 才启用；否则仅本地/描述符校验。结构非法/缺失 → `400 firmware_descriptor_invalid`。
   - 状态机：`check_version`（当前 vs 目标）→ `stage`（写 `previous_version=current`，`stage="staged"`）→ `apply`（成功后 `current=target`、`stage="applied"`、`rollback_available=true`）→ `rollback_to`（恢复 `previous_version`）。任一阶段失败 → 显式失败事件 + `rollback` 可用态。状态持久化于 `state["firmwareState"]`，**不泄露固件二进制或密钥**，仅暴露版本/状态/校验和摘要。
   - 固件端点同样要求目标设备已配对（走 §1.2-3 门禁）。

6. **设备通信事件纳入可观测面 = 扩展 `event_log.py` 新增 `deviceCommEvents` 环形缓冲（复用 `providerDegradation`/`clinicalIntercepts` 同口径）**
   - 新增 `record_device_event(state, kind, reason, device_id=None)` → 追加到 `state["deviceCommEvents"]`（最近 `MAX_EVENTS=10`），`latest_device_event(state)` / `device_event_count(state)` 读取。
   - `/diagnostics` 新增 `device_events:{last_event, count}`（来自 `deviceCommEvents`）；`counts.device_events` 本阶段**改指**该缓冲（开始真正累加通信事件——详见 §8 设计取舍）。
   - 事件来源（均在服务端落盘，不泄露令牌）：`pairing_failed`（令牌非法/超时）、`reconnect_exhausted`（控制环 `loop.state_changed STOPPED` 且原因为耗尽）、`transport_downgrade`（`RECONNECTING` 或 stub 状态）、`firmware_failed`、`command.nack`/`command.expired`/`command.ack_timeout`。`/diagnostics` 不泄露 `token_hash`/密钥（事件仅含 kind + reason + time + 可选 device_id）。

7. **重连扩展（P1-1）= 扩展传输层断线检测，非重造**
   - `device_adapters/base.py` 新增 `DeviceTransportError(Exception)`；stub adapter 在 `AI_COMPANION_DEVICE_SIMULATE_TRANSPORT_DROP=true` 时抛出。
   - `device_control_loop.py` 的 `is_connection_error(exc)` 扩展为**同时**捕获 `urllib.error.URLError`/`OSError`/`TimeoutError`/`DeviceTransportError`。注入 adapter 执行层连接异常 → 控制环进入 `RECONNECTING` 并退避，行为与原后端不可达路径一致。
   - 重连成功后恢复 `POLLING` 并发送恢复 `loop.state_changed`，业务计数（`commands_executed`/`commands_failed`/`cycle_count`）不重置（循环本就只 reset `backoff`，不碰业务计数）。退避默认值（`base 1000 / max 30000 / factor 2 / max_attempts 10`）由 `AI_COMPANION_DEVICE_RECONNECT_*` 覆盖，耗尽显式 `STOPPED`（不静默）。

### 1.3 新增错误码映射（硬约束：显式报错，绝不静默降级）

| HTTP | `error` 字段 | 触发点 | 来源/异常 |
| --- | --- | --- | --- |
| `400` | `device_command_invalid` | 命令类型/载荷非法（**既有，语义不变**） | `DeviceCommandValidationError` |
| `400` | `device_capabilities_invalid` | 能力列表非法（**既有，语义不变**） | `DeviceCapabilityValidationError` |
| `400` | `unknown_persona` 等策略类（**既有，语义不变**） | 未知 persona 等（**既有**） | `PersonaNotFoundError` |
| `400` | `unsupported_adapter` | adapter 名不在 `SUPPORTED_ADAPTERS`（**新增**） | `DeviceAdapterConfigError`（factory 抛出；`/device/adapter/status` 已以 `status:"unsupported"` 显式披露，绝不静默回退 mock） |
| `400` | `pairing_token_invalid` | 配对令牌不匹配/过期/无 pending（**新增**） | `PairingError`（新增于 `exceptions.py`） |
| `400` | `firmware_descriptor_invalid` | 描述符缺失/结构非法（**新增**） | `FirmwareDescriptorError`（新增） |
| `403` | `age_consent_required` | 敏感 persona 缺有效同意（**既有，语义不变**） | `AgeConsentRequired` |
| `403` | `device_not_paired` | 向未配对设备发命令/命令事件（**新增，门禁类**） | `DeviceNotPairedError`（新增） |
| `409` | `device_command_id_conflict` | 同 ID 不同内容（**既有，语义不变**） | server 既有逻辑 |
| `409` | `firmware_apply_failed` | 分阶段 `staged→applied` 失败（**新增，Conflict 家族**） | `FirmwareApplyError`（新增） |
| `422` | `clinical_boundary_violation` | 临床/医疗越界（**既有，保留专用，不被本阶段复用**） | `ClinicalBoundaryViolation` |
| `503` | `provider_request_failed` / `provider_not_ready` | provider 不可达/超时（**既有，专属，语义不变**） | 既有逻辑 |

> **取舍说明（固件 apply 失败用 409 而非 422）**：阶段 1 硬规则约定 `422` **专属保留给临床越界**，且主理人要求"不要改动 422/503/已有 400 语义"。故固件 apply 失败归入 `409 Conflict` 家族——语义上"请求的操作与设备当前状态冲突（staged→applied 转换失败）"与既有的 `device_command_id_conflict` 同源，靠 `error` 字段区分，不污染 422。

---

## 2. 文件列表（区分【新建】/【修改】）

### 【新建】

| 文件（相对 `software-prototype/`） | 职责 |
| --- | --- |
| `backend/services/device_adapters/bluetooth.py` | `BluetoothStubAdapter`（实现 `DeviceAdapter`，`name="bluetooth_stub"`，`is_mock` 经 spec 披露；`execute` 模拟 + `AI_COMPANION_DEVICE_SIMULATE_TRANSPORT_DROP` 抛 `DeviceTransportError`） |
| `backend/services/device_adapters/serial.py` | `SerialStubAdapter`（`name="serial_stub"`，同上） |
| `backend/services/device_pairing.py` | `PairingSession`、`DeviceTrustRecord`、`DeviceTrustLedger`（append-only `runtime-data/device_trust.json`）；`issue_pairing`/`confirm_pairing`/`unpair`/`is_device_paired`/`trust_summary` |
| `backend/services/firmware_update.py` | `FirmwareDescriptor`、`FirmwareState`、`FirmwareManager`（`check_version`/`stage`/`apply`/`rollback_to`；描述符加载与校验；状态落 `state["firmwareState"]`） |
| `backend/services/exceptions.py`【扩展，阶段1已建】 | 新增 `DeviceNotPairedError(ValueError)`、`PairingError(ValueError)`、`FirmwareDescriptorError(ValueError)`、`FirmwareApplyError(ValueError)`（与既有 `ClinicalBoundaryViolation`/`AgeConsentRequired` 同文件） |
| `backend/tests/test_device_transports.py` | 传输层：bluetooth/serial stub 接入 + `/device/adapter/status` 披露（`is_mock=true` + transport + supported_adapters）；未知名 `unsupported` 不回退；`DeviceTransportError` 触发重连 |
| `backend/tests/test_device_pairing.py` | `DeviceTrustLedger`：issue/confirm/unpair/is_paired/版本无关、哈希不存明文、撤回留 revoked 记录；`403 device_not_paired` 门禁 |
| `backend/tests/test_device_commands_ack.py` | nack / ack 超时 / TTL 过期：命令不重播、计 `commands_failed`、事件含 `nack`；`ack_timeout`/`expired` 在状态面可见；既有 409/`device_id` 绑定 ack 不削弱 |
| `backend/tests/test_firmware_update.py` | 描述符加载/校验、版本检查、`staged→applied`、失败显式（409）、`rollback_to`、不泄露二进制 |
| `backend/tests/test_device_events_diagnostics.py` | `deviceCommEvents` 环形缓冲、`/diagnostics` `device_events.last_event/count`、`/policy` `device_communication` 披露、不泄露令牌 |

### 【修改】

| 文件 | 改动要点 |
| --- | --- |
| `backend/services/device_adapters/base.py` | 新增 `DeviceTransportError(Exception)`；`DeviceExecutionResult` 增加 `nack: bool = False` 字段（向后兼容） |
| `backend/services/device_adapters/factory.py` | `SUPPORTED_ADAPTERS` 扩展为 `["http","mock","bluetooth","serial"]`；`get_device_adapter` 新增 `bluetooth`/`serial` 分支返回新 stub；保持 `DeviceAdapterConfigError` 行为 |
| `backend/services/device_adapter_status.py` | `ADAPTER_SPECS` 新增 `bluetooth`/`serial`（`is_mock=True` + `transport`）；`adapter_detail` 增加 `transport` 字段；`supported_adapters` 含新项 |
| `backend/services/device_commands.py` | 新增 `DEFAULT_ACK_TIMEOUT_MS`/`MAX_ACK_TIMEOUT_MS`；`drop_undeliverable_device_commands` 增加 `ack_timeout` 原因；新增 `nack_device_commands()`；掉线/过期时调用 `event_log.record_device_event` 记录通信事件 |
| `backend/services/event_log.py` | 新增 `deviceCommEvents` 环形缓冲：`record_device_event` / `latest_device_event` / `device_event_count`（复用 `MAX_EVENTS=10`） |
| `backend/tools/mock_device_runner.py` | `DeviceCommandClient` Protocol 增加 `nack_commands`；`HttpDeviceCommandClient` 实现之；`run_once` 在 `result.nack=True` 时调用 `nack_commands`（其余保持原语义，避免回归） |
| `backend/tools/device_control_loop.py` | `is_connection_error` 扩展为同时捕获 `DeviceTransportError`（P1-1 传输层断线检测）；其余状态机/退避不变 |
| `backend/server.py` | ① import 新模块/异常；② `build_device_adapter_status` 已含 transport；③ 新增端点 `POST /device/pair`、`POST /device/pair/confirm`、`POST /device/unpair`、`GET /device/trust`、`POST /device/commands/nack`、`GET /device/firmware/status`、`POST /device/firmware/check`、`POST /device/firmware/stage`、`POST /device/firmware/apply`、`POST /device/firmware/rollback`；④ `POST /device/commands` 与命令类 `device_events` 加 `403 device_not_paired` 门禁；⑤ `build_diagnostics` 加 `device_events:{last_event,count}`，`counts.device_events` 改指通信缓冲；⑥ `POST /device/events` 解析 `loop.state_changed` 派生 `reconnect_exhausted`/`transport_downgrade` 通信事件；⑦ `build_policy` 加 `device_communication` 能力状态；⑧ `ENDPOINTS` 补 10 条；⑨ `DEFAULT_STATE` 加 `deviceCommEvents:[]` 与 `firmwareState` |
| `docs/API_PROTOCOL.md` | 文档化全部新增端点、错误码（403 `device_not_paired`、400 三新码、409 `firmware_apply_failed`）、`/policy` `device_communication`、`/diagnostics` `device_events`、`/device/adapter/status` `transport` 字段、`device_trust.json` schema |
| `backend/tests/test_api_device_commands.py` | 回归：既有 409/幂等/`device_id` 绑定 ack 不变；新增配对前置（setup 中 pair `prototype-device`）以通过 `403` 门禁 |
| `backend/tests/test_e2e_smoke.py` | 回归：e2e 流程前先 pair `prototype-device`（否则命令被 `403` 拒） |
| `backend/tests/test_device_control_loop.py` | 回归：注入 `DeviceTransportError` 验证 `RECONNECTING`+退避；配对前置 |
| `backend/tests/test_api_diagnostics.py` | 回归：`device_events` 块与 `counts.device_events` 指向新缓冲；不泄露令牌 |
| `backend/tests/test_gates_invariant.py` | 不变量：阶段1 临床/年龄/同意门禁与 `/policy` 行为**不受影响**；本阶段仅追加设备通信类事件，不改动既有 422/403/400/503 断言 |
| `backend/tests/test_api_policy.py` | 不变量：`/policy` 既有字段不变；新增 `device_communication` 为附加字段，不破坏扁平 `providers` 映射 |

> 说明：`server.py` 在 T3–T6 中被多次【修改】，所有改动均为**累加式、互不冲突**（新增端点/字段/import）。工程师按 T3→T6 顺序应用即可，不存在对同一代码块的互斥改写。

---

## 3. 数据结构与接口（类图，Mermaid）

```mermaid
classDiagram
    class DeviceExecutionResult {
        +command_id: str
        +success: bool
        +should_ack: bool
        +nack: bool = False
        +event_type: str
        +detail: str
    }
    class DeviceAdapter {
        <<Protocol>>
        +name: str
        +capabilities() list~str~
        +execute(command: dict) DeviceExecutionResult
    }
    class DeviceTransportError {
        <<Exception>>
    }
    class MockDeviceAdapter {
        +name = "mock_device"
        +capabilities() list~str~
        +execute(command) DeviceExecutionResult
    }
    class HttpDeviceAdapter {
        +name = "http_device"
        +execute(command) DeviceExecutionResult
    }
    class BluetoothStubAdapter {
        +name = "bluetooth_stub"
        +capabilities() list~str~
        +execute(command) DeviceExecutionResult
    }
    class SerialStubAdapter {
        +name = "serial_stub"
        +capabilities() list~str~
        +execute(command) DeviceExecutionResult
    }
    class DeviceTrustRecord {
        +record_id: str
        +device_id: str
        +token_hash: str
        +paired_at: str|null
        +status: str
        +issued_at: str
        +revoked_at: str|null
        +to_dict() dict
        +from_dict(data) DeviceTrustRecord
    }
    class DeviceTrustLedger {
        -_records: list~DeviceTrustRecord~
        -_path: Path
        +load(path) DeviceTrustLedger
        +get_default() DeviceTrustLedger
        +issue_pairing(device_id) str
        +confirm_pairing(device_id, token) DeviceTrustRecord
        +unpair(device_id) DeviceTrustRecord
        +is_device_paired(device_id) bool
        +trust_summary() dict
        -_persist() void
    }
    class FirmwareDescriptor {
        +source: str
        +target_version: str
        +checksum: str
        +steps: list~str~
        +from_dict(data) FirmwareDescriptor
        +validate() void
    }
    class FirmwareState {
        +current_version: str
        +previous_version: str|null
        +applied_version: str|null
        +stage: str
        +last_error: str|null
        +rollback_available: bool
    }
    class FirmwareManager {
        -_state: FirmwareState
        +from_state(state) FirmwareManager
        +check_version(descriptor) dict
        +stage(descriptor) FirmwareState
        +apply() FirmwareState
        +rollback_to() FirmwareState
        -_persist(state) void
    }
    class DeviceEvent {
        +time: str
        +kind: str
        +reason: str
        +device_id: str|null
    }
    class EventLog {
        +record_device_event(state, kind, reason, device_id) void
        +latest_device_event(state) dict|null
        +device_event_count(state) int
        +record_clinical_intercept(state, kind, persona) void
        +record_provider_degradation(state, kind, fallback_error) void
    }
    class ServerEndpoints {
        +POST /device/pair
        +POST /device/pair/confirm
        +POST /device/unpair
        +GET /device/trust
        +POST /device/commands/nack
        +GET /device/firmware/status
        +POST /device/firmware/check
        +POST /device/firmware/stage
        +POST /device/firmware/apply
        +POST /device/firmware/rollback
    }

    DeviceExecutionResult <.. DeviceAdapter : returns
    MockDeviceAdapter ..|> DeviceAdapter
    HttpDeviceAdapter ..|> DeviceAdapter
    BluetoothStubAdapter ..|> DeviceAdapter
    SerialStubAdapter ..|> DeviceAdapter
    DeviceTransportError <.. BluetoothStubAdapter : raises
    DeviceTransportError <.. SerialStubAdapter : raises
    DeviceTrustLedger ..> DeviceTrustRecord : contains
    FirmwareManager ..> FirmwareState : owns
    FirmwareManager ..> FirmwareDescriptor : consumes
    DeviceEvent <.. EventLog : appends to state["deviceCommEvents"]
    ServerEndpoints ..> DeviceTrustLedger : gates / commands
    ServerEndpoints ..> FirmwareManager : drives upgrade
    ServerEndpoints ..> EventLog : records device_comm
    DeviceAdapter <.. ServerEndpoints : via factory (run_once)
```

### 3.1 `device_trust.json` schema（append-only 落盘约定）

路径：`runtime-data/device_trust.json`（与 `consents.json` 同目录；`device_pairing.py` 用 `Path(__file__).resolve().parents[2] / "runtime-data" / "device_trust.json"` 解析，与 `server.DATA_DIR` 一致）。

```json
{
  "schema_version": "device_trust.v1",
  "records": [
    {
      "record_id": "trust-1721500000000-0",
      "device_id": "prototype-device",
      "token_hash": "9f2c1a7b3e4d5f60...",
      "paired_at": null,
      "status": "pending",
      "issued_at": "2026-07-20T12:00:00+00:00",
      "revoked_at": null
    },
    {
      "record_id": "trust-1721500000123-1",
      "device_id": "prototype-device",
      "token_hash": "9f2c1a7b3e4d5f60...",
      "paired_at": "2026-07-20T12:00:01+00:00",
      "status": "active",
      "issued_at": "2026-07-20T12:00:00+00:00",
      "revoked_at": null
    }
  ]
}
```

- **零明文令牌**：仅存 `token_hash=sha256(token)`，原始配对令牌只在 `POST /device/pair` 响应返回一次；`unpair` = 追加一条 `status:"revoked"`（含 `revoked_at`），不修改历史。
- **`is_device_paired(device_id)`** = 该 device_id 的**最新一条**记录 `status == "active"`；`pending`/`revoked` → 未配对。
- **多设备**：记录以 `device_id` 为键，信任存储与配对接口不假设单设备（满足 P1-4）。

### 3.2 `state.json` 新增/改动字段

```jsonc
{
  "deviceCommEvents": [ { "time":"...", "kind":"pairing_failed", "reason":"token mismatch", "device_id":"prototype-device" } ], // 最近 10 条（新增）
  "firmwareState": {                                                                           // 新增（单对象，非环形）
    "current_version": "0.0.0",
    "previous_version": null,
    "applied_version": null,
    "stage": "idle",
    "last_error": null,
    "rollback_available": false
  }
}
```

### 3.3 `DeviceExecutionResult.nack` 语义

| `success` | `nack` | `should_ack` | 处理方（`run_once`） |
| --- | --- | --- | --- |
| `True` | 任意 | `True` | ack（正常成功，移出 pending） |
| `False` | `True` | `False` | **nack**：调用 `nack_commands` 移出 pending（不重播），计 `commands_failed`，事件含 `nack`（**P0-3 AC1**） |
| `False` | `False` | `False` | 留 pending 重试，直到 `max_attempts` 或 `ack_timeout`（保持既有 runner/控制环语义，不破坏回归） |

---

## 4. 程序调用流程（时序图，Mermaid）

### 4.1 配对（POST /device/pair → token → 确认 → trust 落盘 → 已配对）

```mermaid
sequenceDiagram
    participant C as Client
    participant S as server (POST /device/pair)
    participant L as DeviceTrustLedger
    participant F as hashlib(sha256)

    C->>S: POST /device/pair {device_id}
    S->>F: token = secrets.token_hex(16)
    F-->>S: token (一次性明文)
    S->>L: issue_pairing(device_id, token_hash=sha256(token))
    L->>L: append record(status="pending", token_hash, issued_at)
    L->>L: _persist() -> device_trust.json
    S-->>C: 200 {pairing_token: token, device_id, expires_in_ms}
    Note over C: 设备/用户持 token 确认
    C->>S: POST /device/pair/confirm {device_id, token}
    S->>L: confirm_pairing(device_id, token)
    L->>L: 取最新 pending 记录, 比对 sha256(token)==token_hash
    alt 匹配
        L->>L: append record(status="active", paired_at=now)
        L->>L: _persist()
        S-->>C: 200 {paired: true, paired_at: ...}
    else 不匹配/过期/无 pending
        L-->>S: raise PairingError
        S->>E: record_device_event(kind="pairing_failed", reason=...)
        S-->>C: 400 pairing_token_invalid （不标记为已配对）
    end
```

### 4.2 命令确认强化（入队 → 执行 → ack/nack/ack 超时/TTL 过期 → 事件 → /diagnostics）

```mermaid
sequenceDiagram
    participant C as Client
    participant S as server (POST /device/commands)
    participant P as DeviceTrustLedger
    participant R as Runner(run_once)
    participant A as Adapter
    participant E as EventLog(deviceCommEvents)

    C->>S: POST /device/commands {device_id, type, payload}
    S->>P: is_device_paired(device_id)
    alt 未配对
        P-->>S: False
        S-->>C: 403 device_not_paired （不执行、不静默接受）
    else 已配对
        P-->>S: True
        S->>S: validate_device_command + 入队 deviceCommands
        S-->>C: 200 {item}
        Note over R,A: 控制环/runner 轮询执行
        R->>S: GET /device/commands/pending?device_id=...
        S->>S: drop_undeliverable (expired / ack_timeout 原因)
        S-->>R: items (attempt_count++, last_delivered_at=now)
        R->>A: execute(command)
        alt 成功
            A-->>R: DeviceExecutionResult(success=True, should_ack=True)
            R->>S: POST /device/commands/ack
        else 显式失败 (nack=True)
            A-->>R: DeviceExecutionResult(success=False, nack=True)
            R->>S: POST /device/commands/nack
            S->>E: record_device_event(kind="command.nack")
            S-->>R: 200 (命令移出 pending, 不重播, commands_failed++)
        else 无响应/超时
            Note over S: 超 AI_COMPANION_DEVICE_ACK_TIMEOUT_MS 未 ack
            S->>E: record_device_event(kind="command.ack_timeout")
            S-->>R: 该命令在下次 pending 被标记 ack_timeout 并移出
        end
        Note over S: TTL 过期 -> reason="expired" -> record_device_event(kind="command.expired")
        C->>S: GET /diagnostics
        S->>E: latest_device_event / count
        S-->>C: device_events.{last_event, count} （含 nack/ack_timeout/expired）
    end
```

### 4.3 固件升级（版本检查 → 描述符 → staged → applied → rollback）

```mermaid
sequenceDiagram
    participant C as Client
    participant S as server (firmware/*)
    participant P as DeviceTrustLedger
    participant M as FirmwareManager
    participant D as FirmwareDescriptor
    participant E as EventLog(deviceCommEvents)

    C->>S: POST /device/firmware/check {device_id}
    S->>P: is_device_paired(device_id)
    alt 未配对
        S-->>C: 403 device_not_paired
    else 已配对
        S->>D: load_descriptor(AI_COMPANION_FIRMWARE_DESCRIPTOR_URL|FILE, allow_network)
        alt 结构非法/缺失
            D-->>S: raise FirmwareDescriptorError
            S-->>C: 400 firmware_descriptor_invalid （不静默跳过）
        else 合法
            D-->>S: descriptor(target_version, checksum, steps)
            S->>M: check_version(descriptor)
            M-->>S: {needs_upgrade, current, target}
            S-->>C: 200
            C->>S: POST /device/firmware/stage
            S->>M: stage(descriptor)  %% previous_version=current, stage="staged"
            M-->>S: state(stage="staged")
            C->>S: POST /device/firmware/apply
            alt 应用成功 (stub 模拟)
                S->>M: apply()  %% current=target, stage="applied", rollback_available=true
                M-->>S: state(stage="applied")
                S-->>C: 200 {stage:"applied", current_version: target}
            else 应用失败
                S->>E: record_device_event(kind="firmware_failed")
                S-->>C: 409 firmware_apply_failed （显式, 不假装成功）
            end
            C->>S: POST /device/firmware/rollback {device_id}
            S->>M: rollback_to()  %% 恢复 previous_version
            M-->>S: state(current=previous, rollback_available=false)
            S-->>C: 200 {rolled_back_to: previous_version}
        end
    end
```

### 4.4（附）重连传输层断线检测（P1-1，扩展非重造）

```mermaid
sequenceDiagram
    participant R as DeviceControlLoop
    participant A as StubAdapter(bluetooth/serial)
    participant S as server (loop.state_changed)
    participant E as EventLog(deviceCommEvents)

    R->>R: _poll_once() -> run_once -> adapter.execute
    alt AI_COMPANION_DEVICE_SIMULATE_TRANSPORT_DROP=true
        A-->>R: raise DeviceTransportError
        R->>R: is_connection_error(exc)  %% 扩展后含 DeviceTransportError
        R->>R: _on_connection_error -> RECONNECTING + backoff
        R->>S: POST /device/events {type:"loop.state_changed", detail:{state:"RECONNECTING"...}}
        S->>E: record_device_event(kind="transport_downgrade")
    else 重连耗尽 (attempts>=max)
        R->>S: POST /device/events {type:"loop.state_changed", state:"STOPPED", reason:"max_reconnect_attempts"}
        S->>E: record_device_event(kind="reconnect_exhausted")
    end
```

---

## 5. 任务列表（T1–T7，按实现顺序，覆盖 P0-1~P0-5、P1-1）

> 分组原则：按功能模块聚合；首个任务为基础设施；每个任务 ≥3 个相关文件；T3–T6 累积修改 `server.py`（累加式、互不冲突）。测试任务覆盖回归与不变量。

### T1 — 基础层：异常定义 + 设备通信事件缓冲 + 传输错误基类（Foundation）
- **源文件**：
  - `backend/services/exceptions.py`【改，新增 `DeviceNotPairedError` / `PairingError` / `FirmwareDescriptorError` / `FirmwareApplyError`】
  - `backend/services/event_log.py`【改，新增 `deviceCommEvents` 环形缓冲：`record_device_event` / `latest_device_event` / `device_event_count`】
  - `backend/services/device_adapters/base.py`【改，新增 `DeviceTransportError` + `DeviceExecutionResult.nack` 字段】
- **依赖**：无
- **优先级**：P0
- **验收点**：
  - 四个新异常均可实例化且 `isinstance(..., ValueError)` 为真（`DeviceNotPairedError`/`PairingError`/`FirmwareDescriptorError`/`FirmwareApplyError`）；
  - `DeviceTransportError` 为 `Exception` 子类；`DeviceExecutionResult` 构造默认 `nack=False` 向后兼容；
  - `event_log.record_device_event` 可向 `state["deviceCommEvents"]` 追加并 `latest_*` 取最近一条、计数正确、环形截断到 10。

### T2 — 传输层：BLE/serial stub + factory 选择 + status 披露 + 重连传输断线检测（P0-1 / P1-1）
- **源文件**：
  - `backend/services/device_adapters/bluetooth.py`【新，`BluetoothStubAdapter`】
  - `backend/services/device_adapters/serial.py`【新，`SerialStubAdapter`】
  - `backend/services/device_adapters/factory.py`【改，`SUPPORTED_ADAPTERS` + bluetooth/serial 分支】
  - `backend/services/device_adapter_status.py`【改，`ADAPTER_SPECS` + `transport` 字段 + `supported_adapters`】
  - `backend/tools/device_control_loop.py`【改，`is_connection_error` 含 `DeviceTransportError`】
  - `backend/tests/test_device_transports.py`【新】
- **依赖**：T1
- **优先级**：P0（P0-1）/ P1（P1-1 部分）
- **验收点**：
  - `AI_COMPANION_DEVICE_ADAPTER=bluetooth|serial` → `/device/adapter/status` 返回 `is_mock=true` + `transport="ble"|"serial"` + `message` 含「disclosed stub, not real hardware」+ `supported_adapters` 含新项；
  - 未知 adapter 名 → `status:"unsupported"`，`DeviceAdapterConfigError` 显式抛出，绝不静默回退 mock（回归 `test_api_device_adapter_status.py` / `test_device_adapters.py` 不破）；
  - 注入 adapter `DeviceTransportError` → 控制环进入 `RECONNECTING` 并退避，行为与原后端不可达路径一致（P1-1 AC1）；
  - `loop.state_changed` 的 `adapter` 字段如实为 `bluetooth_stub`/`serial_stub`；`is_mock` 来自 `build_device_adapter_status()`。

### T3 — 配对：device_pairing + 信任存储 + server 端点 + 403 门禁（P0-2）
- **源文件**：
  - `backend/services/device_pairing.py`【新，`DeviceTrustLedger` + `issue/confirm/unpair/is_paired/summary`】
  - `backend/server.py`【改，pair/confirm/unpair/trust 端点 + `POST /device/commands` 与命令类 `device_events` 的 `403 device_not_paired` 门禁 + `DEFAULT_STATE` 加 `deviceCommEvents`】
  - `backend/tests/test_device_pairing.py`【新】
  - `docs/API_PROTOCOL.md`【改，配对端点 + `device_not_paired` + `device_trust.json` schema】
- **依赖**：T1
- **优先级**：P0
- **验收点**：
  - `POST /device/pair` 返回一次性 `pairing_token`；未确认前 `is_device_paired=False`；
  - 向未配对设备 `POST /device/commands` → `403 device_not_paired`，不执行；`POST /device/unpair` 后需重新配对；
  - 令牌不匹配/过期 → `400 pairing_token_invalid`，不标记为已配对，并记录 `pairing_failed` 事件；
  - `device_trust.json` append-only 落盘、`token_hash` 仅存哈希（不存明文令牌）；`/device/trust` 只读摘要不暴露 `token_hash`。

### T4 — 命令确认强化：nack / ack 超时 / TTL 过期 + 状态可见（P0-3）
- **源文件**：
  - `backend/services/device_commands.py`【改，`ack_timeout` 原因 + `nack_device_commands` + 掉线/过期时记通信事件】
  - `backend/tools/mock_device_runner.py`【改，`DeviceCommandClient.nack_commands` + `run_once` 在 `result.nack=True` 时调用】
  - `backend/server.py`【改，`POST /device/commands/nack` 端点；`pending` 响应标记 `ack_timeout`】
  - `backend/tests/test_device_commands_ack.py`【新】
- **依赖**：T1（共享 `event_log` 与异常基类）
- **优先级**：P0
- **验收点**：
  - 构造执行失败（`nack=True`）命令 → 设备返回 nack，命令不重播、计 `commands_failed`、事件含 `nack`（非 `ack`）；
  - 超 `AI_COMPANION_DEVICE_ACK_TIMEOUT_MS` 未 ack → 状态面可见 `ack_timeout`（非静默消失）；
  - 超 TTL → 标记 `expired`/`dropped`，出现在 `/diagnostics` `device_events` + 计数，`/device/commands/pending` 不再返回；
  - 既有幂等(409)/`device_id` 绑定 ack/TTL/attempts **不削弱**（回归 `test_api_device_commands.py`）。

### T5 — 固件升级路径：版本 → 描述符 → staged → applied → rollback（P0-4 / P1-2）
- **源文件**：
  - `backend/services/firmware_update.py`【新，`FirmwareDescriptor` / `FirmwareState` / `FirmwareManager`】
  - `backend/server.py`【改，firmware/* 端点 + 403 门禁 + `DEFAULT_STATE.firmwareState`】
  - `backend/tests/test_firmware_update.py`【新】
  - `docs/API_PROTOCOL.md`【改，固件端点 + `409 firmware_apply_failed`】
- **依赖**：T1
- **优先级**：P0（P1-2 真实网络开关内嵌）
- **验收点**：
  - `check_version` 能比对当前 vs 目标并报告是否需升级（不依赖真实硬件）；
  - 描述符加载/校验结构（含 `checksum`）；来源缺失/结构非法 → `400 firmware_descriptor_invalid`，不静默跳过；真实网络拉取仅当 `AI_COMPANION_FIRMWARE_ALLOW_NETWORK=true`；
  - `staged→applied` 每步可见；失败 → `409 firmware_apply_failed` + `firmware_failed` 事件 + 进入 rollback 可用态；
  - `rollback_to` 恢复上一版本 id，过程显式记录；端点不泄露固件二进制/密钥（仅版本/状态/校验和摘要）。

### T6 — 设备事件可观测：/diagnostics 聚合 + /policy 能力披露（P0-5）
- **源文件**：
  - `backend/server.py`【改，`build_diagnostics` 加 `device_events:{last_event,count}`，`counts.device_events` 改指通信缓冲；`POST /device/events` 解析 `loop.state_changed` 派生 `reconnect_exhausted`/`transport_downgrade`；`build_policy` 加 `device_communication` 能力状态；`ENDPOINTS` 补全】
  - `backend/tests/test_device_events_diagnostics.py`【新】
  - `docs/API_PROTOCOL.md`【改，`/diagnostics` `device_events`、`/policy` `device_communication`】
- **依赖**：T1、T2、T3、T4、T5（聚合全部设备通信事件）
- **优先级**：P0
- **验收点**：
  - `GET /diagnostics` 含 `device_events.last_event`（时间+类型+原因）+ `count`，数据来自 `deviceCommEvents` 环形缓冲；
  - 模拟配对失败 / 重连耗尽 / 固件失败 → 对应事件出现在 `device_events.last_event`；
  - `/policy` 新增 `device_communication`（`bluetooth: planned_stub` / `serial: planned_stub` / `wifi_http: supported`），`policy_version` 与 `provider_disclosure` **不受影响**（回归 `test_api_policy.py` / `test_gates_invariant.py`）；
  - `/diagnostics` 不泄露令牌/密钥（事件仅含 kind + reason + time + 可选 device_id）。

### T7 — 回归 / 不变量测试（P0 全量 + 阶段1 门禁不变量）
- **源文件**：
  - `backend/tests/test_api_device_commands.py`【改，配对前置 + 409/幂等/绑定 ack 不削弱】
  - `backend/tests/test_e2e_smoke.py`【改，e2e 前 pair `prototype-device`】
  - `backend/tests/test_device_control_loop.py`【改，注入 `DeviceTransportError` + 配对前置】
  - `backend/tests/test_api_diagnostics.py`【改，`device_events` 块 + `counts.device_events` 指向新缓冲】
  - `backend/tests/test_gates_invariant.py`【改/确认，阶段1 临床/年龄/同意门禁与 `/policy` 不受本阶段影响】
  - `backend/tests/test_api_policy.py`【改/确认，新增 `device_communication` 为附加字段，不破坏扁平 `providers` 映射】
- **依赖**：T1、T2、T3、T4、T5、T6
- **优先级**：P0
- **验收点**：
  - `python -S -m unittest` 全绿（含 T1–T6 新增测试与既有套件）；
  - 不变量断言覆盖：临床越界→422、敏感 persona 未同意→403、`unknown_persona`→400、provider 不可达→503、本阶段新增 `device_not_paired`→403 与既有门禁**互不混用**、`/policy` `policy_version`/`provider_disclosure` 不变；
  - 无新增第三方依赖；无静默降级；mock/real 如实披露。

---

## 6. 依赖包列表（应为空）

| 包 | 用途 | 状态 |
| --- | --- | --- |
| （无） | 仅 Python 3.12 标准库：`json`、`os`、`hashlib`、`secrets`、`datetime`、`enum`、`pathlib`、`typing`、`urllib`、`argparse`、`signal` | 零新增第三方依赖 |

---

## 7. 共享知识（跨文件约定，供工程师实现）

1. **信任存储路径与 schema**：`runtime-data/device_trust.json`，`{schema_version:"device_trust.v1", records:[...]}`；`DeviceTrustLedger.get_default()` 解析路径（同 `consents.json` 模式），避免与 `server.DATA_DIR` 重复定义。
2. **令牌哈希约定**：配对令牌用 `secrets.token_hex(16)` 生成（标准库），`token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()`；明文令牌只在 `POST /device/pair` 响应返回一次，**永不落盘、永不进事件**；`/device/trust` 只读摘要不含 `token_hash`。
3. **`is_mock` 唯一来源**：`build_device_adapter_status()` 依据 `ADAPTER_SPECS[selected]["is_mock"]`；adapter 实例与循环**绝不自行推断**；新增 bluetooth/serial 在 spec 中标 `is_mock=True`。
4. **错误码映射（新增异常 → server 捕获）**：
   - `DeviceNotPairedError(ValueError)` → `json_response({"error":"device_not_paired","device_id":...}, 403)`。
   - `PairingError(ValueError)` → `json_response({"error":"pairing_token_invalid","message":...}, 400)`。
   - `FirmwareDescriptorError(ValueError)` → `json_response({"error":"firmware_descriptor_invalid","message":...}, 400)`。
   - `FirmwareApplyError(ValueError)` → `json_response({"error":"firmware_apply_failed","message":...}, 409)`。
   - 既有 `DeviceAdapterConfigError` → 在 `/device/adapter/status` 以 `status:"unsupported"` 披露 + 调用方映射 `400 unsupported_adapter`；`ClinicalBoundaryViolation`→422、`AgeConsentRequired`→403、`PersonaNotFoundError`→400、`Exception`→503 全部不变。
5. **`/diagnostics` 新增 `device_events` 数据来源**：`device_events.last_event` ← `event_log.latest_device_event(state)` ← `state["deviceCommEvents"]`；`counts.device_events` 本阶段**改指** `len(state["deviceCommEvents"])`（让其"真正累加"通信事件，详见 §8 取舍）。事件写入点：配对失败（server/gate）、`command.nack`/`command.expired`/`command.ack_timeout`（`device_commands.py`）、`reconnect_exhausted`/`transport_downgrade`（`server.POST /device/events` 解析 `loop.state_changed`）、`firmware_failed`（`server.firmware/apply`）。**事件对象不含 token/secret**。
6. **配置键约定（`AI_COMPANION_*`）**：
   - `AI_COMPANION_DEVICE_ADAPTER`（默认 `mock`；可 `http`/`bluetooth`/`serial`）
   - `AI_COMPANION_DEVICE_HTTP_*`（既有）
   - `AI_COMPANION_DEVICE_RECONNECT_*`（既有，base 1000 / max 30000 / factor 2 / max_attempts 10）
   - `AI_COMPANION_DEVICE_POLL_INTERVAL_MS` 等（既有）
   - `AI_COMPANION_DEVICE_PAIR_TOKEN_TTL_MS`（**新**，默认 `300000`）
   - `AI_COMPANION_DEVICE_ACK_TIMEOUT_MS`（**新**，默认 `30000`）
   - `AI_COMPANION_FIRMWARE_DESCRIPTOR_URL`（**新**，URL 源）
   - `AI_COMPANION_FIRMWARE_DESCRIPTOR_FILE`（**新**，本地文件源）
   - `AI_COMPANION_FIRMWARE_ALLOW_NETWORK`（**新**，默认 `false`，仅 true 时真实网络拉取描述符）
   - `AI_COMPANION_DEVICE_SIMULATE_TRANSPORT_DROP`（**新**，默认 `false`，stub 模拟传输掉线以验证重连）
7. **固件状态位置**：`state["firmwareState"]`（单对象，随 `save_state` 持久化）；描述符真实二进制/密钥**绝不**进入响应，仅暴露 `target_version`/`checksum`(摘要)/`stage`/`current_version`。
8. **`/policy` `device_communication` 形状**（决策 #2(c) 同口径于 `provider_disclosure`）：
   ```json
   "device_communication": {
     "adapter_selected": "mock",
     "transport": "mock",
     "wifi_http": "supported",
     "bluetooth": "planned_stub",
     "serial": "planned_stub"
   }
   ```
   由 `build_device_adapter_status()` 派生；既有 `providers` 扁平映射与 `provider_disclosure` **不改动**。
9. **测试双路径/桩约定**：控制环与 runner 用 `HttpDeviceCommandClient` + 注入 `FailingClient`/`RecordingAdapter`/`RaisingAdapter`；真实路径不触发真实网络（`AI_COMPANION_FIRMWARE_ALLOW_NETWORK=false` 默认）；`DeviceTransportError` 由 fixture 注入以验证重连，离线可重复。

---

## 8. 待明确事项（设计中发现的新取舍）

> 主理人已拍板的 6 个待确认问题（默认 transport / BLE·serial 披露粒度 / 信任存储 / 固件 OTA / 重连退避 / 设备事件可观测）**全部采纳 PM 推荐 ★**，本设计不再变更、不再追问。以下为架构师在集成中做出的**设计级取舍**（无需主理人重新决策，仅记录备案）：

1. **`counts.device_events` 语义重定向**：PRD §5.2 将 `counts.device_events` 标注为"已存在计数项，本阶段开始真正累加"，同时新增 `/diagnostics` `device_events:{last_event,count}` 缓冲。为避免与既有 `state["deviceEvents"]`（POST `/device/events` 原始事件流，供 `GET /device/events` 使用）混淆，本设计**新增独立环形缓冲 `state["deviceCommEvents"]`** 承载 curated 通信事件，并将 `counts.device_events` **改指**该缓冲（既满足"真正累加"，又不破坏 `GET /device/events` 原始流）。`test_api_diagnostics.py` 需在 T7 同步更新该字段断言。

2. **配对确认端点形状**：PRD §5.3 用「设备/用户确认」文字描述，本设计落地为显式 `POST /device/pair/confirm {device_id, token}`（与 `issue`/`confirm` 两阶段一致，便于自动化测试与真实硬件握手）。若主理人更倾向单端点带 `confirm=true` 标志，可在实现时调整，不影响门禁语义。

3. **`nack` 通过独立端点而非 `ack` 载荷**：runner 在 `result.nack=True` 时调用新增 `POST /device/commands/nack`（与既有 `ack` 对称），保证"不重播 + 计失败 + 事件含 nack"全部落在服务器边界内、可被 `/diagnostics` 聚合；既有 `success=False & nack=False` 维持原重试语义（不破坏 T7 回归）。

4. **固件 apply 失败用 `409` 而非 `422`**：阶段1 硬规则保留 `422` 专属临床越界，故归入 `409 Conflict` 家族（靠 `error:"firmware_apply_failed"` 区分），不污染 422/503/既存 400 语义。

5. **P1-2/P1-3/P1-4 落点**：真实固件网络开关（`AI_COMPANION_FIRMWARE_ALLOW_NETWORK`）已内嵌 T5；信任存储本地明文 + 可选加密说明随 T3 的 `device_trust.json` 注释给出（加密实现留 P1-3，不削弱零依赖）；多设备配对由 `device_id` 键化天然支持（P1-4，无需额外改动）。P2-1~P2-5（真实 BLE/serial/Wi-Fi adapter、固件签名、多设备并发轮询、配对/固件前端 UI、按 transport 差异化退避）按路线图后续阶段推进，本设计已为其预留 adapter 接入点与配置键。

6. **`server.py` 累积修改**：T3–T6 均修改 `server.py`，但全部为累加式（新增端点/字段/import），无对同一代码块的互斥改写；工程师按序应用即可。如担心合并冲突，建议 T3 先落地门禁与配对端点，T4–T6 在其基础上追加。

> 结论：**所有需主理人拍板的开放问题已由主理人决策覆盖**；上述 6 条为架构师实现级取舍，已在 §1/§3/§7 固化，无需再次升级决策。
