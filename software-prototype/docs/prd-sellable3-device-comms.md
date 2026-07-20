# 增量 PRD：可售产品阶段 3 — 设备通信架构（Device Communication Architecture）

> 产品经理：许清楚（Xu / Alice）
> 团队：`software-sellable-p3-device-comms`
> 关联路线：Sellable Product Finish Line → Stage 3（Wi-Fi/BLE/serial/HTTP decision；pairing, reconnect, firmware update path, command acknowledgement）
> 本文档为「可售产品」阶段 3 的权威 PRD。**默认简单 PRD 格式**：不写代码、不做架构设计，仅定义产品目标、用户故事、需求池（含验收标准）、UI/披露字段要点与待确认决策点。工程实现由后续架构文档分解。

---

## 1. 项目信息

| 项 | 值 |
| --- | --- |
| Language | 中文 |
| Programming Language（约束） | Python 3.12 标准库（后端）；零新增运行时依赖（沿用既有 `services` 结构） |
| Project Name | `sellable3_device_comms` |
| 原始需求 | 为 3D Hologram AI Companion「可售产品」阶段 3 产出 PRD：定义设备通信架构——传输层决策（Wi-Fi/BLE/serial/HTTP 抽象）、配对（pair/unpair、令牌、信任存储）、重连（断线检测、退避重试、状态恢复）、固件升级路径（版本检查、OTA 描述符、分阶段应用、回滚）、命令确认强化（在已有 TTL/attempts 基础上强化 ack/nack、幂等、TTL 过期语义）。 |
| 软件原型位置 | `F:\New project\software-prototype\`（`backend/` Python 标准库 `http.server`，前端 vanilla JS，mock/real 显式披露） |
| 本阶段前端范围 | **不引入 React**；沿用现有后端披露 + 现有前端诊断面板读取，仅补充字段（见第 6 章）。 |

### 1.1 范围说明（关键决策背景，务必已知）

> **用户已明确决定：跳过路线图的字面 Stage 2（硬件样品验证：显示/扬声器/麦克风/散热/电源/耐久）。** 原因是当前只有零依赖的 Python 软件原型、**无真实硬件与测量设备**，阶段 2 无法执行任何物理测量。按路线图「决策规则」（缺失工具/SDK/硬件能力影响安全或可靠性时**不得静默降级，必须停下来显式记录缺口并决定**），本次**直接进入路线图 Stage 3（设备通信架构）**——这是能在现有软件原型里真正落地的下一阶段。

- Stage 3 的所有「真实硬件链路」（BLE / serial / Wi-Fi 物理连接）在原型里以**清晰披露的 stub/adapter** 实现（带 `is_mock` 标记，**不假装物理连接**）；传输决策模块可在配置下选择 transport；真实链路待硬件到位再接。
- **不得静默降级、不得假装已连真实硬件**。这与阶段 1 的「mock/real 显式披露」硬约束完全一致。
- 本 PRD 的范围、需求与验收标准均建立在这一「软件可落地、硬件以披露 stub 占位」的前提下。

### 1.2 评审基线（本 PRD 建立在以下真实代码现状上）

> 已读完：`docs/PRODUCT_ROADMAP.md`、`docs/prd-sellable1-policy-risk.md`、`docs/architecture-sellable1-policy-risk.md`、`docs/API_PROTOCOL.md`、`backend/services/device_commands.py`、`backend/services/device_adapter_status.py`、`backend/services/device_adapters/{base,mock,http,factory}.py`、`backend/tools/{device_control_loop,mock_device_runner,device_adapter_probe}.py`、`backend/tests/{test_device_control_loop,test_device_adapters,test_device_adapter_probe,test_api_device_commands,test_api_device_adapter_status}.py`。

| 维度 | 现状（已实现） | 阶段 3 缺口（本阶段须补） |
| --- | --- | --- |
| 传输层/adapter | `device_adapters/`：`base.py`(Protocol+`DeviceExecutionResult`)、`mock.py`、`http.py`、`factory.py`；`device_adapter_status.py`(含 `is_mock` 披露)。仅 `http`+`mock` 两种 adapter。 | **无 BLE / serial / Wi-Fi 抽象**；缺统一 transport 决策/选择模块（配置驱动）；`supported_adapters` 仅 `['http','mock']`。 |
| 配对 | 无。设备以 `device_id` 明文选择，无 pair/unpair、无令牌、无信任存储。 | 缺配对流程、配对令牌、信任存储（trust store）；当前任何设备 id 都可被默默接受——违反「无静默信任」。 |
| 重连 | **已实现于 `device_control_loop.py`**：`LoopState`(IDLE/POLLING/RECONNECTING/STOPPED)、`BackoffController`(base 1000/max 30000/factor 2/max 10)、`is_connection_error`、`loop.state_changed`/`loop.cycle_failed` 事件上报，全部由 `AI_COMPANION_DEVICE_*` 配置驱动。 | 退避/状态机已在 MVP 控制环落地；缺口为：**扩展到传输层断线检测**（不只在后端不可达时）、会话/状态恢复、把重连/配对/固件失败事件**聚合进 `/diagnostics`**。 |
| 固件升级 | 无。无版本检查、无 OTA 描述符、无分阶段应用、无回滚。 | 缺完整路径模型（版本检查→OTA 描述符→分阶段应用→回滚），以 stub adapter 可执行、真实源待硬件。 |
| 命令确认 | `device_commands.py`：TTL(默认 60000/最大 300000)、attempts(默认 3/最大 10)、`command_id` 幂等(重复 ID 返回既有项、冲突 409)、`GET /device/commands/pending` 增量 attempts、`POST /device/commands/ack` 按 device 绑定 ack。 | 有 ack/idempotency/TTL 基础；缺**显式 nack**、**ack 超时检测**、**TTL 过期语义在状态面可见**（expired/dropped 当前只在 pending 响应里，未聚合）。 |
| 阶段 1 衔接 | `event_log.py` 环形缓冲(`providerDegradation`/`clinicalIntercepts`)、`consents.json` ledger、`policy_version` 常量均已落地；`/diagnostics` 已聚合两类事件。 | 设备通信事件（配对/重连/固件失败/传输降级）应可记入 `event_log` 环形缓冲并在 `/diagnostics` 暴露；保持 `policy_version` 兼容；临床/年龄/同意门禁不受本阶段影响。 |

### 1.3 贯穿全产品的硬约束（本阶段不得削弱，继承自阶段 1 + 全局）

- **无静默降级**：配对失败 / 重连耗尽 / 固件失败 / 传输降级必须**显式报错或状态可见**，绝不回退宽松默认（如绝不把未配对设备当可信、绝不把 BLE/serial stub 当真实硬件）。
- **mock/real 显式披露**：transport/adapter 的 `is_mock` 与名称必须如实；降级显式可见。BLE/serial/Wi-Fi stub 必须标注「非真实硬件」。
- **配置驱动**：所有新行为（transport 选择、退避参数、固件源、配对超时、信任存储路径等）由 `AI_COMPANION_*` 环境变量驱动。
- **零新增第三方依赖**：仅 Python 标准库。
- **不绕过 adapter 边界**：设备通信一律走 `device_adapters` + `device_commands.validate_device_command`；新 transport 仅作为新 adapter 接入，不得绕过命令校验/TTL/attempts/`device_id`/ack 规则。
- **记忆最小化优先**：本阶段不新增持久化用户内容；信任存储仅存设备 id、令牌哈希、配对时间等最小字段，不存对话。

---

## 2. 产品目标（Product Goals）

1. **定义可扩展、可披露的传输层抽象**：在既有 `device_adapters` 框架上扩展统一的 transport 决策/选择模块（配置驱动），新增 BLE / serial 的**清晰披露 stub**，使真实硬件到位后即可作为新 adapter 接入，而非重造。
2. **把「信任」从默认接受变为显式配对**：引入 pair/unpair、配对令牌、信任存储；未配对/配对失败的设备**显式拒绝**，绝不静默信任。
3. **强化命令确认的可靠性语义**：在已有 ack/幂等/TTL 基础上补 nack、ack 超时检测、TTL 过期在状态面可见，确保断线/超时不导致重复播放或静默丢失。
4. **建立可回滚的固件升级路径模型**：版本检查 → OTA 描述符 → 分阶段应用 → 回滚，全部以 stub 可执行、真实源待硬件；失败显式可见。
5. **把重连/配对/固件事件纳入可观测面**：复用阶段 1 的 `event_log` 环形缓冲模式，把设备通信事件记入 `/diagnostics`，与临床/降级事件同口径，便于运营/硬件集成排障——且不削弱已有的 MVP 重连状态机。

---

## 3. 用户故事（User Stories）

- **作为硬件集成工程师**，我希望在原型里用 BLE/serial 的披露 stub 跑通配对/重连/固件/确认全流程，并在 `/device/adapter/status` 看到 `is_mock=true` 与「非真实硬件」提示，这样我不会被误导以为已连真实板子。
- **作为产品运营**，我希望未配对设备被显式拒绝、配对失败可见，这样不存在「悄悄信任陌生设备」的安全盲区。
- **作为控制环运维**，我希望重连耗尽/固件失败/传输降级都在 `/diagnostics` 看到最近事件，这样问题可追、不静默。
- **作为终端用户**（未来），我希望设备断线后命令不重复播放、不静默丢失，重连后状态能恢复。
- **作为合规/审计**，我希望所有 transport/adapter 的 mock/real 如实披露、所有降级与失败显式记录，这样出问题可追溯、可对外证明合规。
- **作为固件负责人**（未来），我希望升级有描述符、可分批应用、失败可回滚，这样不会把设备刷成砖且不告知。

---

## 4. 需求池（Requirements Pool）

优先级：P0 = 可售必备/硬合规线；P1 = 强推荐；P2 = 后续。每条含**验收标准（AC）**。

### P0（必须）

- **P0-1 传输层决策模块 + BLE/serial 披露 stub（扩展既有 adapter 框架）**
  - 在 `device_adapters` 框架上新增**统一的 transport 决策/选择模块**（配置驱动）：`AI_COMPANION_DEVICE_ADAPTER` 可取值扩展到 `mock` / `http` / `bluetooth` / `serial`（Wi-Fi 物理链路即 `http` 走 Wi-Fi）。新增 `BluetoothStubAdapter` / `SerialStubAdapter`（实现 `DeviceAdapter` Protocol，`is_mock=True`，命令以 mock 语义执行但标注 transport）。`device_adapter_status.py` 的 `supported_adapters` 与 `ADAPTER_SPECS` 同步扩展；`is_mock` 如实。
  - AC1：设 `AI_COMPANION_DEVICE_ADAPTER=bluetooth`（或 `serial`）→ `/device/adapter/status` 返回 `is_mock=true` 且 `message` 明确「disclosed stub, not real hardware」；`supported_adapters` 含 `bluetooth`/`serial`。
  - AC2：设一个不存在的 adapter 名 → 显式 `unsupported` 状态，**绝不静默回退到 mock**（沿用 `DeviceAdapterConfigError` 既有行为）。
  - AC3：既有 `http`/`mock` 行为完全不变（回归 `test_device_adapters.py`、`test_api_device_adapter_status.py` 不破）；新增 adapter 仍走 `validate_device_command` + ack 规则（不绕边界）。
  - AC4：`loop.state_changed` 的 `adapter` 字段如实反映 `bluetooth_stub`/`serial_stub`/`http_device`/`mock_device`，`is_mock` 来自 `build_device_adapter_status()`，绝不由循环推断。

- **P0-2 配对（pair / unpair / 令牌 / 信任存储）**
  - 新增配对流程：`POST /device/pair` 下发**配对令牌**（仅一次性、不泄露密钥值于状态面）、设备显式确认后进入「已配对」；`POST /device/unpair` 移除信任项；信任存储以 append-only ledger 落盘（仅存 `device_id`、令牌哈希、配对时间等最小字段）。未配对设备发起命令/事件**显式拒绝**，绝不静默信任。mock adapter 也走配对流程以保证协议完整，但 `is_mock` 如实。
  - AC1：`POST /device/pair` 返回配对令牌；未确认前该设备被视为未配对。
  - AC2：对未配对设备发命令/事件 → 显式错误（建议 `403 device_not_paired`），不执行、不静默接受。
  - AC3：`POST /device/unpair` 生效；之后该设备再次被要求重新配对。
  - AC4：配对失败（令牌不匹配/超时）→ 显式错误并记录事件，**不**把设备标记为已配对。
  - AC5：信任存储落盘且可被 `/device/adapter/status`（或新增 `/device/trust` 只读）查询配对状态；令牌以哈希存储（标准库 `hashlib`），不存明文令牌。

- **P0-3 命令确认强化（nack / ack 超时 / TTL 过期语义，建立在已有 ack/幂等/TTL 之上）**
  - 在 `device_commands.py` 既有 TTL/attempts/幂等(409)/ack 基础上强化：新增**显式 nack**（设备执行失败返回 nack，区别于「未 ack」）；新增 **ack 超时检测**（超过 `AI_COMPANION_DEVICE_ACK_TIMEOUT_MS` 未 ack 的命令进入可见的超时态）；**TTL 过期语义在状态面可见**（expired/dropped 进入事件与计数，而非只在 pending 响应里一次性出现）。保持既有幂等与 `device_id` 绑定 ack 不削弱。
  - AC1：构造执行失败的命令 → 设备返回 nack，命令不被重复播放、计入 `commands_failed`，且事件含 `nack`（非 `ack`）。
  - AC2：构造一个超过 ack 超时窗口未 ack 的命令 → 状态面可见其为「ack 超时」（非静默消失）。
  - AC3：构造一个超过 TTL 的命令 → 被标记 expired/dropped，出现在 `/diagnostics` 的 `device_events`（或 `pending_dropped`）计数与最近事件里，`/device/commands/pending` 不再返回。
  - AC4：幂等(重复 `command_id` 返回既有项、冲突 409)与既有 `device_id` 绑定 ack 行为保持不变（回归 `test_api_device_commands.py`）。

- **P0-4 固件升级路径（版本检查 → OTA 描述符 → 分阶段应用 → 回滚）**
  - 定义完整的固件升级路径模型（以 stub adapter 可执行，真实源待硬件）：① 版本检查（读取设备当前固件版本，与描述符比对）；② OTA 描述符（配置驱动来源：`AI_COMPANION_FIRMWARE_DESCRIPTOR_URL` 或本地文件；含目标版本、校验和、分阶段步骤）；③ 分阶段应用（先 `staged` 再 `applied`，每步显式状态）；④ 回滚（保留上一版本 id，失败可 `rollback_to`）。所有执行走 adapter 边界；真实刷写待硬件，stub 仅模拟状态流转。
  - AC1：版本检查能比对「当前版本 vs 描述符目标版本」并报告是否需要升级（不依赖真实硬件）。
  - AC2：OTA 描述符可从配置来源加载并校验结构（含 checksum 字段）；来源缺失/结构非法 → 显式错误，不静默跳过升级。
  - AC3：分阶段应用状态机 `staged → applied` 每步可见；任一阶段失败 → 显式失败事件 + 进入 `rollback` 可用态。
  - AC4：回滚能把版本恢复到上一已知版本 id，且过程显式记录（不假装成功）。
  - AC5：固件相关端点/状态**不泄露固件二进制或密钥**，仅暴露版本/状态/校验和摘要。

- **P0-5 设备通信事件纳入可观测面（复用阶段 1 event_log + /diagnostics）**
  - 配对（成功/失败）、重连（RECONNECTING/STOPPED/恢复）、固件失败、传输降级等事件记入 `event_log` 环形缓冲（新增 `device_events` 缓冲，沿用 `providerDegradation`/`clinicalIntercepts` 同口径，保留最近 N 条），并在 `/diagnostics` 暴露 `last_event` + `count`。保持 `policy_version` 兼容；临床/年龄/同意门禁**不受本阶段影响**。
  - AC1：`GET /diagnostics` 含 `device_events.last_event`（时间+类型+原因）与 `count`，数据来自 `event_log` 环形缓冲。
  - AC2：模拟一次配对失败 / 重连耗尽 / 固件失败 → 对应事件出现在 `device_events.last_event`。
  - AC3：`/policy` 的 `policy_version` 与 `provider_disclosure` 不受本阶段改动影响（回归 `test_api_policy.py`、`test_gates_invariant.py`）。
  - AC4：`/diagnostics` 不泄露令牌/密钥（`device_events` 仅含类型与时间，不含 token 值）。

### P1（应当）

- **P1-1 重连形式化/扩展（建立在已有 MVP 控制环之上，非重造）**
  - 既有 `device_control_loop.py` 的 `LoopState`/`BackoffController`/`loop.state_changed` 已落地；本阶段将其**扩展到传输层断线检测**（不仅后端 `URLLIB`/`OSError`/`TimeoutError` 不可达，也覆盖 adapter 执行层连接异常），并补**会话/状态恢复**（重连成功后恢复轮询窗口与计数，不重置业务态）。退避默认值保持配置驱动（`AI_COMPANION_DEVICE_RECONNECT_*`）。
  - AC1：注入 adapter 执行层连接异常 → 控制环进入 `RECONNECTING` 并退避，行为与原后端不可达路径一致。
  - AC2：重连成功后恢复 `POLLING` 并发送恢复 `loop.state_changed`，业务计数不丢失。
  - AC3：退避默认值（`base 1000 / max 30000 / factor 2 / max_attempts 10`）可由环境变量覆盖，且耗尽后显式 `STOPPED`（不静默）。
- **P1-2 固件真实源与分阶段门禁（硬件到位前不实现真实刷写）**
  - 真实 OTA 拉取/刷写仅在 `AI_COMPANION_FIRMWARE_DESCRIPTOR_URL` 配置且显式 `--allow-network` 类开关时启用；否则仅本地/描述符校验。固件分阶段应用对真实硬件的「staged→applied」门禁逻辑在此定义，stub 模拟。
- **P1-3 信任存储本地静态保护**
  - 信任存储（`runtime-data/device_trust.json`）明文落盘时标注「本地明文 + 可选加密开关」说明；与阶段 1 P1-4 一致，本阶段仅说明不加密。
- **P1-4 多设备配对（控制环当前单设备）**
  - 配对/信任存储支持多 `device_id`；控制环多设备轮询作为后续，本阶段先确保信任存储与配对接口不假设单设备。

### P2（后续）

- **P2-1** 真实 BLE / serial / Wi-Fi adapter 实现（硬件依赖，作为新 adapter 接入，不绕边界）。
- **P2-2** 固件签名/校验（真实校验和之外加压签名验证）。
- **P2-3** 控制环多设备并发轮询。
- **P2-4** 配对/固件前端 UI（React，后续 sellable 阶段）。
- **P2-5** 传输层按 transport 配置差异化退避 profile。

---

## 5. UI / 披露设计稿（字段与文案要点）

> 本阶段前端不引入 React；沿用现有后端披露 + 现有前端诊断面板读取，仅补充字段。以下为字段/文案规格（非实现）。

### 5.1 `/device/adapter/status` 应呈现字段（增量）

| 字段 | 说明 | 来源 |
| --- | --- | --- |
| `adapter.selected` | 所选 adapter（`mock`/`http`/`bluetooth`/`serial`） | 已有 + 扩展 |
| `adapter.transport` | 新增：传输类别（`wifi`/`ble`/`serial`/`mock`） | 新增（P0-1） |
| `adapter.is_mock` | 如实（stub 必为 true） | 已有 |
| `adapter.message` | stub 须含「disclosed stub, not real hardware」 | 强化（P0-1） |
| `adapter.supported_adapters` | 含 `bluetooth`/`serial` | 扩展（P0-1） |
| `device.paired` / `device.trust_status` | 配对状态（paired/unpaired） | 新增（P0-2） |

### 5.2 `/diagnostics` 应呈现字段（增量）

| 字段 | 说明 |
| --- | --- |
| `device_events.last_event` | 最近设备通信事件（时间+类型+原因：pairing_failed / reconnect_exhausted / firmware_failed / transport_downgrade），新增（P0-5） |
| `device_events.count` | 环形缓冲计数，新增（P0-5） |
| `counts.device_events` | 已存在计数项，本阶段开始真正累加 |
| `device_command_acks` / `pending_device_commands` | 已存在；本阶段 nack/ack 超时使其语义更完整（P0-3） |

### 5.3 配对流程（字段/文案要点，前端本阶段仅定义）

```
[POST /device/pair] -> 返回 pairing_token（一次性）
[设备/用户确认] -> 信任存储追加 device_id + token_hash + paired_at
[POST /device/unpair] -> 移除信任项
[未配对设备命令] -> 显式 403 device_not_paired（不静默接受）
```

### 5.4 关键状态/流程（Mermaid，产品行为，非代码）

**配对（pairing，无静默信任）：**

```mermaid
stateDiagram-v2
    [*] --> 未配对
    未配对 --> 申请配对: POST /device/pair
    申请配对 --> 待确认: 下发 pairing_token
    待确认 --> 已配对: 令牌确认成功
    待确认 --> 未配对: 令牌失败/超时(显式错误)
    已配对 --> 未配对: POST /device/unpair
    未配对 --> 命令被拒: 发命令/事件
    命令被拒 --> 返回 403 device_not_paired
```

**命令确认（ack/nack/超时，不重复播放不静默丢失）：**

```mermaid
flowchart TD
    A[命令入队 TTL/attempts] --> B{设备执行}
    B -- 成功 --> C[ack -> 移出 pending]
    B -- 失败 --> D[nack -> commands_failed 事件]
    B -- 无响应 --> E{超 ack 超时?}
    E -- 否 --> B
    E -- 是 --> F[ack 超时态可见]
    A --> G{超 TTL?}
    G -- 是 --> H[expired/dropped 事件 + /diagnostics 计数]
```

**固件升级（版本→描述符→分阶段→回滚）：**

```mermaid
stateDiagram-v2
    [*] --> 版本检查
    版本检查 --> 无需升级: 当前=目标
    版本检查 --> 需升级: 当前<目标
    需升级 --> staged: 加载 OTA 描述符
    staged --> applied: 分阶段应用成功
    staged --> rollback: 任阶段失败(显式)
    applied --> [*]
    rollback --> 恢复上一版本: rollback_to
```

---

## 6. 待确认问题（Open Questions）

> 下列决策点需主理人（齐活林）拍板；每条给 2–3 选项 + **推荐（★）**。不要自行卡住。

1. **传输决策默认 transport 与可选项**
   - (a) ★ 默认 `mock`（本地）；可选项 `mock` / `http`（Wi-Fi 物理链路）/ `bluetooth`(stub) / `serial`(stub)；选择由 `AI_COMPANION_DEVICE_ADAPTER` 配置驱动，Wi-Fi 即 `http` over Wi-Fi。
   - (b) 默认 `http`（假设硬件就绪）——但当前无硬件、不可运行，违背「不假装已连真实硬件」。
   - (c) 引入独立的 `AI_COMPANION_DEVICE_TRANSPORT` 与 `AI_COMPANION_DEVICE_ADAPTER` 双层开关（更细但更复杂）。
   - **推荐 (a)**：保持 `mock` 默认可运行，新增 BLE/serial 为披露 stub，真实硬件到位再切 `http`/真实 adapter。

2. **BLE/serial stub 的披露粒度**
   - (a) adapter 级：`/device/adapter/status` 中 `is_mock=true` + `message` 明确「disclosed stub, not real hardware」。
   - (b) 设备级：`/policy` 增加 `device_communication` 能力状态（如 `bluetooth: planned_stub` / `serial: planned_stub`）对外披露。
   - (c) ★ 两者都做：adapter 级如实 + `/policy` 能力状态行。
   - **推荐 (c)**：与阶段 1「providers 扁平映射保留 + providers_detail 结构化」的披露口径一致，最不易误导。

3. **配对信任存储落盘方式**
   - (a) ★ append-only `runtime-data/device_trust.json`（零依赖，复用 `consents.json` ledger 模式），仅存 `device_id` + `token_hash`(`hashlib`) + `paired_at` + 撤回状态。
   - (b) 仅随 `state.json` 内存/落盘（与 `event_log` 同口径）。
   - (c) 外部存储/数据库（后续）。
   - **推荐 (a)**：可审计、不绕零依赖、`unpair`=追加 `revoked` 记录，与 consents 模式一致。

4. **固件 OTA 源与回滚策略**
   - (a) ★ OTA 描述符来源 `AI_COMPANION_FIRMWARE_DESCRIPTOR_URL`（或本地文件），含目标版本/校验和/分阶段步骤；分阶段 `staged→applied`；保留上一版本 id 支持 `rollback_to`；真实拉取仅在显式 `--allow-network` 类开关时启用，否则仅描述符校验。stub 模拟状态流转。
   - (b) 固件源仅本地文件（不支持 URL）。
   - (c) 不做回滚（仅 staged），失败即停。
   - **推荐 (a)**：完整路径可建模、回滚安全是核心，真实源/刷写待硬件。

5. **重连退避参数默认值**
   - (a) ★ 沿用既有 MVP 控制环默认（`base 1000ms` / `max 30000ms` / `factor 2` / `max_attempts 10`），由 `AI_COMPANION_DEVICE_RECONNECT_*` 配置覆盖。
   - (b) 更激进（`base 500` / `max 10000`）。
   - (c) 按 transport 差异化退避 profile（BLE 短、serial 长）。
   - **推荐 (a)**：已在 MVP 验证、配置驱动；按 transport 差异化留作 P2-5。

6. **设备通信事件是否纳入 `/diagnostics` 聚合**
   - (a) ★ 是——复用阶段 1 `event_log` 环形缓冲（新增 `device_events`），`/diagnostics` 暴露 `last_event` + `count`；配对/重连/固件失败/传输降级均记录。
   - (b) 否——仅保留 `loop.state_changed` 进 `/device/events`，不在 `/diagnostics` 聚合。
   - (c) 仅聚合失败事件（不含配对成功）。
   - **推荐 (a)**：与 `provider_degradation`/`clinical_intercepts` 同口径，给运维/硬件集成统一可观测面，不泄露令牌。

---

## 7. 验收总览（Definition of Done，本阶段）

- [ ] 传输决策模块可配置选择 `mock`/`http`/`bluetooth`/`serial`；BLE/serial 为披露 stub（`is_mock=true` + 「非真实硬件」提示）；不支持的 adapter 名显式 `unsupported`，绝不静默回退 mock（回归既有 adapter 测试）。
- [ ] 配对流程落地：pair/unpair、令牌、信任存储；未配对设备显式 `403 device_not_paired`，绝不静默信任；令牌以哈希落盘。
- [ ] 命令确认强化：显式 nack、ack 超时检测、TTL 过期在 `/diagnostics` 可见；既有幂等(409)/`device_id` 绑定 ack/TTL/attempts 不削弱（回归 `test_api_device_commands.py`）。
- [ ] 固件升级路径：版本检查→OTA 描述符→分阶段应用→回滚，以 stub 可执行、真实源待硬件；失败显式、不泄露二进制/密钥。
- [ ] 重连/配对/固件事件记入 `event_log` 环形缓冲并在 `/diagnostics` 暴露；保持 `policy_version` 兼容；临床/年龄/同意门禁不受影响（回归 `test_gates_invariant.py`、`test_api_policy.py`）。
- [ ] 硬约束（无降级 / mock 如实 / 配置驱动 / 零依赖 / 不绕 adapter / 记忆最小化）未被削弱；无新增第三方依赖。
