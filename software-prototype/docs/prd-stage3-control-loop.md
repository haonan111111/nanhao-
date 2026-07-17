# 增量 PRD：Stage 3 手机-设备控制环 (Mobile-Device Control Loop)

> 产品经理：许清楚（Xu）
> 关联路线：Software MVP Demo → Stage 3
> 本文档为**增量 PRD**，建立在已交付的本地 mock 控制环之上，仅定义**新增能力**。

## 1. 项目信息

- **Language**: 中文
- **Programming Language**: Python 3.12 标准库（后端）+ 原生 JavaScript（前端）；零新增运行时依赖（覆盖默认 Vite+React 技术栈假定，因为本仓库是既有 Python stdlib `http.server` 原型）
- **Project Name**: `stage3_control_loop`
- **原始需求复述**: 为 3D Hologram AI Companion 软件原型产出 Stage 3「手机-设备控制环」增量 PRD。现状：命令轮询、确认、适配器状态、适配器探针、可重复 MVP demo 检查已在**本地 mock 环**实现。但 MVP demo 完成线还要求：① 连续控制环（带轮询间隔的持续 loop runner）；② 重连与退避（不可达时检测、等待、退避重连、上报连接状态）；③ 失败注入与校验（模拟命令执行失败、适配器错误，验证环记录失败、发事件、继续运行不崩溃）；④ 正式定义手机-设备控制协议（轮询节奏、ack 语义、重连/退避、失败上报）；⑤ 以本地 mock runner 作为控制环（loop + 重连 + 失败场景）的回归测试夹具。

## 2. 基线（已具备，本增量不重复造）

- 后端端点：`/device/commands`(POST 入队)、`/device/commands/pending`(GET 轮询)、`/device/commands/ack`(POST 确认)、`/device/events`(POST 事件)、`/device/adapter/status`。
- 命令校验：`services/device_commands.py` —— `avatar_state`/`audio_tts`/`reminder_sync` 白名单、payload schema、TTL、`max_attempts`、`attempt_count`、`expires_at`、`last_delivered_at`、`command_id` 幂等。
- 适配器边界：`services/device_adapters/`（`base.py` 的 `DeviceAdapter` Protocol 与 `DeviceExecutionResult(success, should_ack, event_type, detail)`；`factory.py` 的 `get_device_adapter()`、`DeviceAdapterConfigError`；`mock.py`/`http.py`）。
- one-shot 工具：`tools/mock_device_runner.py` 的 `run_once()`、`DeviceCommandClient` Protocol、`HttpDeviceCommandClient`；`tools/device_adapter_probe.py`。
- 测试底座：`tests/test_mock_device_runner.py` 已有 `FakeDeviceClient` 与可注入失败的 `RecordingAdapter(fail_command_ids)`，可直接作为本增量回归测试夹具。

## 3. 沿用 Stage 1&2 的硬约束（非功能需求，强制）

本增量必须继承既有约束，不得削弱：

- **不静默降级**：后端/设备不可达、适配器执行失败时，控制环必须**显式上报**连接或执行失败状态；绝不允许把失败包装成成功的 mock 响应，或把"已断线"谎报为"已连接"。
- **mock/real 显式披露**：`/device/adapter/status` 的 `is_mock` 必须如实反映；控制环若新增连接状态字段，必须携带 adapter 选择与 `is_mock` 信息，供前端诊断面板如实展示。
- **配置驱动**：所有新行为由环境变量驱动，沿用 `AI_COMPANION_DEVICE_ADAPTER`、`AI_COMPANION_DEVICE_HTTP_*`；新增轮询间隔、退避、最大重连次数等变量（见需求 P0-1/P0-3）。
- **零新增运行时依赖**：仅使用 Python 标准库（`urllib`、`time`、`threading` 等）与既有 `services` 结构，不引入第三方包。
- **适配器边界不可绕过**：新增 loop 必须复用 `DeviceAdapter` Protocol 与 `get_device_adapter()`，不得绕过命令校验、TTL、retry、`device_id`、ack 规则。
- **保持 mock runner 作为回归测试**：`run_once()` 与 `tools/mock_device_runner.py` 保持不变，作为本增量控制环回归测试的底层夹具。
- **测试运行方式**：`python -S -m unittest`（跳过 WorkBuddy 安全删除 shim）。全量套件中已有 13 个与本次无关的 env 依赖错误，**不计入本增量**。

## 4. 产品目标

1. **建立可重复的持续控制环**：以可配置轮询间隔持续驱动"手机→设备"闭环（轮询→执行→确认→状态上报），在长时间/多轮运行下命令可靠执行且不重复播放。
2. **健壮的重连与状态可见性**：后端或设备不可达时，控制环能检测、按指数退避重连，并显式上报连接状态（绝不静默假死或崩溃）。
3. **以失败注入验证健壮性并固化回归**：提供失败注入通道，验证环会记录失败、发事件、继续运行；并将本地 mock runner 固化为覆盖 loop + 重连 + 失败场景的回归测试夹具。

## 5. 用户故事

- 作为**本地开发者**，我希望控制环以可配置间隔持续轮询，以便验证"手机反复驱动设备"的闭环在长时间运行下稳定。
- 作为**测试人员**，我希望后端不可达时能看到环进入重连态并上报状态，而不是假死或崩溃。
- 作为**测试人员**，我希望能注入命令执行失败/适配器异常，验证环记录失败、发事件、继续下一轮而不退出。
- 作为**硬件集成工程师**，我希望有正式的「手机-设备控制协议」（轮询节奏、ack 语义、重连/退避、失败上报），作为后续真实设备对接契约。
- 作为**质量工程师**，我希望 mock runner 成为回归测试夹具，覆盖 loop + 重连 + 失败，使每次改动都跑回归。

## 6. 需求池

优先级：P0=Must have，P1=Should have，P2=Nice to have。

### P0（必须）

- **P0-1 持续控制环运行器**：在 `tools/device_control_loop.py`（新建，复用 `mock_device_runner` 的 `run_once`/`DeviceCommandClient`/`HttpDeviceCommandClient`）提供带轮询间隔的持续 loop。轮询间隔由 `AI_COMPANION_DEVICE_POLL_INTERVAL_MS`（默认 2000ms，范围建议 200–60000）驱动；支持可配置运行窗口（最大轮次 `AI_COMPANION_DEVICE_LOOP_MAX_CYCLES` 或最长时长，供 demo 与测试停止）。每轮调用现有 `run_once()`，保持既有"执行→`post_event`→仅 `should_ack` 才 `ack`"语义不变。
- **P0-2 连接状态机**：定义控制环状态 `IDLE / POLLING / RECONNECTING / STOPPED`。每次轮询后向 `/device/events` 上报 `loop.state_changed` 类事件（携带 `state`、`adapter`、`is_mock`、`detail`）；状态变更必须显式、可追溯，不得静默吞掉。
- **P0-3 重连与退避**：当 `get_pending` / `ack` / `post_event` 抛连接错误（`urllib.error.URLError`、超时、读写异常）时，环进入 `RECONNECTING`，按指数退避重试，退避由 `AI_COMPANION_DEVICE_RECONNECT_BASE_MS`（默认 1000）、`AI_COMPANION_DEVICE_RECONNECT_MAX_MS`（默认 30000）、系数 2 驱动；重连成功回到 `POLLING` 并上报恢复事件；退避期间不上报成功、不误报已连接。
- **P0-4 失败语义保持且不崩溃**：单条命令执行失败（`should_ack=False`）时，环记录失败事件、不 ack、继续下一轮；每轮用 `try/except` 包裹，环**不因**单条/多条失败或适配器异常而崩溃退出（除非达到 P1-2 的致命阈值）。
- **P0-5 失败注入通道**：控制环运行器接受可注入的 client/adapter（依赖注入），支持模拟三类故障——① 命令执行失败（`should_ack=False`）；② 适配器抛异常；③ 后端不可达（client 抛连接错误）。不得改动已上线的命令校验/TTL/ack 规则。
- **P0-6 回归测试夹具**：新增 `tests/test_device_control_loop.py`，以 `mock_device_runner` 的 `FakeDeviceClient` + 故障注入适配器为夹具，至少覆盖：a) 正常持续 loop 在多轮后清空队列并自然停止；b) 后端不可达时进入 `RECONNECTING` 并按退避重试、成功后恢复 `POLLING`；c) 命令执行失败时记录失败事件、继续运行不崩溃。使用 `python -S -m unittest` 运行通过。
- **P0-7 控制环协议文档化**：在本 PRD 或 `docs/API_PROTOCOL.md` 正式定义「手机-设备控制协议」：轮询节奏（间隔、device_id 维度）、ack 语义（仅本地执行成功后 ack）、重连/退避（错误类型、退避公式、恢复条件）、失败上报字段（`event_type`、`detail`、`attempt`、连接状态）。建议作为 `API_PROTOCOL.md` 新增一节。

### P1（应当）

- **P1-1 状态可观测**：在 `/diagnostics` 与 `/device/adapter/status` 聚合控制环运行态（`state`、`last_poll_at`、`consecutive_failures`、`cycle_count`、`adapter`、`is_mock`），前端诊断面板新增"控制环状态"区块展示。
- **P1-2 致命阈值 STOPPED**：可配置最大连续重连次数 `AI_COMPANION_DEVICE_RECONNECT_MAX_ATTEMPTS`（默认 10），超过则进入 `STOPPED` 并显式上报；仍不崩溃，主进程可按需退出或等待人工干预。
- **P1-3 MVP demo 钩子**：新增/复用脚本（如 `Start-Stage3Demo` 思路），自动启动后端、跑控制环回归、产出 `runtime-data/stage3-control-loop-report.json`（沿用既有 `mvp-demo-report.json` 约定），demo 通过后才视为 Stage 3 完成。
- **P1-4 多设备轮询**：控制环支持按 `device_id` 列表轮询（当前默认 `prototype-device`）；各设备独立轮询与 ack，互不影响。

### P2（可选）

- **P2-1 运行指标聚合**：累计轮询次数、成功/失败计数、平均轮询延迟，供诊断面板展示。
- **P2-2 优雅停机**：响应停止信号/运行窗口结束时，写最终 `loop.state_changed`(STOPPED) 事件。
- **P2-3 真实 HTTP 适配器一致性**：验证 `http.py` 在不可达/超时路径下与 mock 环走同一退避逻辑，`ok:true` 之外一律不 ack、不静默成功。

## 7. UI/交互设计稿

### 7.1 控制环状态机（Mermaid）

```mermaid
stateDiagram-v2
    [*] --> IDLE
    IDLE --> POLLING: 配置就绪/启动
    POLLING --> POLLING: get_pending 成功 → 执行 → ack
    POLLING --> RECONNECTING: 连接错误(URLError/timeout)
    RECONNECTING --> POLLING: 退避后重连成功
    RECONNECTING --> RECONNECTING: 重连仍失败 → 延长退避
    RECONNECTING --> STOPPED: 超过最大连续重连次数(P1-2)
    POLLING --> STOPPED: 收到停止信号/达到运行窗口
    STOPPED --> [*]: 写最终状态事件并退出
```

> 每次状态跃迁向 `/device/events` 发 `loop.state_changed`，携带 `state`、`adapter`、`is_mock`、`detail`。

### 7.2 单轮 + 重连流程（Mermaid flowchart）

```mermaid
flowchart TD
    A[每轮: get_pending device_id] --> B{连接可用?}
    B -- 是 --> C[逐条执行命令]
    C --> D[post_event 执行结果]
    D --> E{should_ack?}
    E -- 是 --> F[ack_commands]
    E -- 否 --> G[记录失败事件/不ack]
    F --> H{还有命令?}
    G --> H
    H -- 是 --> A
    H -- 否 --> I[等待 poll_interval]
    I --> A
    B -- 否 URLError/timeout --> J[进入 RECONNECTING]
    J --> K[等待 backoff=min(base*2^n, max)]
    K --> L[重试 get_pending]
    L --> B
```

### 7.3 前端诊断面板新增区块（文字稿）

在既有「设备适配器」面板下方新增「控制环状态」卡片：

```
┌─ 控制环状态 (Control Loop) ───────────────┐
│ 适配器: mock_device  [mock]               │
│ 状态:   POLLING  ●                       │
│ 轮询间隔: 2000 ms                        │
│ 已执行轮次: 42                           │
│ 连接失败(连续): 0                        │
│ 最后轮询: 2026-07-15 12:03:21            │
│ 退避(若重连中): —                        │
└──────────────────────────────────────────┘
```

所有字段来自 `/diagnostics` 新增的 `control_loop` 对象；`is_mock` 与 adapter 选择如实展示，满足显式披露硬约束。

## 8. 待确认问题（Open Questions）

1. **运行模型**：持续 loop 是作为「一次性 demo 进程（限定轮次/时长）」还是「常驻守护进程」？建议默认限定运行窗口 + 可选常驻，需主理人/架构确认进程模型（独立进程 vs `server.py` 后台线程）。
2. **退避默认值**：base=1000ms、max=30000ms、系数 2、最大连续重连 10 次后 STOPPED——这组默认值是否接受？
3. **状态上报通道**：新增 `/diagnostics` 字段 vs 仅 `/device/events`？建议两者都上（events 保真、diagnostics 聚合），是否同意？
4. **协议落点**：「手机-设备控制协议」正式章节放在 `docs/API_PROTOCOL.md` 还是仅本 PRD？建议写入 `API_PROTOCOL.md` 作为对接契约。
5. **多设备范围**：多设备轮询（P1-4）是否纳入本增量 P0？建议先单设备 `prototype-device` 跑通，多设备列 P1。
6. **停止信号来源**：常驻模式下，停止信号由谁发出（脚本、前端按钮、还是仅运行窗口）？影响 P2-2 优雅停机设计。
