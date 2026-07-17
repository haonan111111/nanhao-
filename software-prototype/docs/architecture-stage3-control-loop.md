# 增量架构设计：Stage 3 手机-设备控制环 (Control Loop)

> 架构师：高见远（Gao）
> 关联文档：`docs/prd-stage3-control-loop.md`
> 目标：在既有「单次 mock 轮询」之上，以**零新增运行时依赖、零改动 `server.py` / `mock_device_runner.py`** 的方式，升级为「连续、可重连、失败感知的控制环」。

---

## 1. 实现方案 + 框架选型

### 1.1 核心困难点

| 困难点 | 说明 | 选型 / 策略 |
|---|---|---|
| 连续轮询驱动 | 需要可配置间隔、可配置运行窗口的持续 loop，而非一次性 `run_once` | 新建独立 CLI 进程 `tools/device_control_loop.py`，主循环 `while not stopped` 驱动既有 `run_once()`，间隔由 `AI_COMPANION_DEVICE_POLL_INTERVAL_MS` 驱动 |
| 重连与退避 | 后端不可达时必须检测、按指数退避重连、显式上报，绝不静默假死 | `BackoffController`（base=1000ms、max=30000ms、系数 2）；连接错误判定 `urllib.error.URLError / OSError / TimeoutError`；连续重连达 `AI_COMPANION_DEVICE_RECONNECT_MAX_ATTEMPTS`(10) 进入 `STOPPED` |
| 状态机可见性 | `IDLE / POLLING / RECONNECTING / STOPPED` 每次跃迁必须显式、可追溯 | 状态跃迁时经 `client.post_event` 向 `/device/events` 发 `loop.state_changed`（P0 通道；`/diagnostics` 聚合列为 P1 预留扩展点） |
| 失败不崩溃 | 单条命令失败 / 适配器异常不得使环退出 | 每轮用 `try/except` 包裹 `run_once`：连接错误→`RECONNECTING`；其余异常→记 `loop.cycle_failed` 事件后继续 |
| 失败注入（测试夹具） | 需模拟「命令失败 / 适配器抛异常 / 后端不可达」三类故障 | 依赖注入：构造函数接受任意 `DeviceCommandClient` 与 `DeviceAdapter`；测试用 `FakeDeviceClient` / `FailingClient` / `RaisingAdapter` 注入 |

### 1.2 框架与库选型

- **仅使用 Python 3.12 标准库**：`argparse`、`json`、`os`、`signal`、`time`、`enum`、`dataclasses`、`typing`、`urllib.error`。**零新增第三方依赖**（硬约束）。
- **复用既有模块（不重复造）**：
  - `tools.mock_device_runner.run_once` —— 每轮执行逻辑完全复用，保持「执行 → `post_event` → 仅 `should_ack` 才 `ack`」语义不变。
  - `tools.mock_device_runner.DeviceCommandClient`（Protocol）、`HttpDeviceCommandClient` —— 作为 client 抽象与默认真实实现。
  - `services.device_adapters.get_device_adapter` / `DeviceAdapter` / `DeviceExecutionResult` —— 适配器边界原样复用，不绕过校验/TTL/retry/`device_id`/ack 规则。
  - `services.device_adapter_status.build_device_adapter_status` —— 权威获取 `is_mock`（显式披露硬约束）。
- **架构模式**：「注入式控制环」—— `DeviceControlLoop` 持有可注入的 `client` 与 `adapter`，内部由 `BackoffController` + `LoopState` 状态机驱动；CLI 层负责配置加载与信号控制。职责单一、可单测。

### 1.3 运行模型（主理人已拍板）

- 新建 CLI 工具 `tools/device_control_loop.py` 作为**一次性 demo 进程**，支持可配置运行窗口：`--poll-interval-ms`(默认2000)、`--max-cycles`、`--duration-ms`、`--adapter`。
- **不**接入 `server.py` 后台线程，保持零耦合、可重复、易测。
- 停止信号：运行窗口到期（`--max-cycles`/`--duration-ms`）或 `SIGINT` → `STOPPED`（优雅停机，写最终 `loop.state_changed` 事件）；CLI 进程退出即停止。

---

## 2. 文件列表及相对路径

| 操作 | 相对路径（相对项目根 `F:\New project\software-prototype\`） | 说明 |
|---|---|---|
| **新建** | `backend/tools/device_control_loop.py` | 控制环运行器、状态机、退避控制器、配置加载、CLI 入口 |
| **新建** | `backend/tests/test_device_control_loop.py` | 回归测试夹具（正常 loop / 重连恢复 / 命令失败继续），用 `python -S -m unittest` 运行 |
| **修改** | `docs/API_PROTOCOL.md` | 新增「手机-设备控制协议」一节（轮询节奏、ack 语义、重连/退避、失败上报字段） |
| 不改 | `backend/server.py` | `loop.state_changed` 复用现有 `POST /device/events`，无需改动 |
| 不改 | `backend/tools/mock_device_runner.py` | 仅 `import` 其 `run_once` / `DeviceCommandClient` / `HttpDeviceCommandClient`，不改动 |
| 不改 | `backend/services/device_adapters/*`、`device_commands.py`、`device_adapter_status.py` | 全部复用 |

> **为何不改 `server.py` 与 `mock_device_runner.py`**：状态上报复用既有的 `POST /device/events`（接受 `{type, detail, device_id}`），新事件类型 `loop.state_changed` 仅是 `type` 的一个新值，后端无需逻辑变更；`run_once` 作为每轮执行引擎被直接复用，其「执行→事件→选择性 ack」语义正是控制环所需。`is_mock` 通过 `build_device_adapter_status()` 读取，不触碰适配器选择代码。

`device_control_loop.py` 内部模块划分（单文件、stdlib）：

```
device_control_loop.py
├─ LoopState(Enum)                  # IDLE / POLLING / RECONNECTING / STOPPED
├─ LoopConfig(dataclass)            # 轮询间隔/窗口/device_id/adapter/limit/base_url
├─ LoopReport(dataclass)            # 运行结束后的可观测汇总
├─ BackoffController                # 指数退避 + 最大重连次数
├─ DeviceControlLoop                # 状态机 + 驱动 run_once + 事件上报 + 优雅停机
├─ load_loop_config_from_env()      # 环境变量 → LoopConfig（配置驱动）
├─ build_state_changed_detail()     # 构造 loop.state_changed 的 JSON detail
├─ is_connection_error()            # 判定连接错误类型
└─ build_parser() / main()          # CLI 入口 + SIGINT 处理
```

---

## 3. 数据结构与接口（Mermaid classDiagram）

```mermaid
classDiagram
    class LoopState {
        <<Enum>>
        IDLE
        POLLING
        RECONNECTING
        STOPPED
    }

    class LoopConfig {
        +int poll_interval_ms
        +int? max_cycles
        +int? duration_ms
        +str device_id
        +str? adapter_name
        +int limit
        +str base_url
    }

    class BackoffController {
        +int base_ms
        +int max_ms
        +int factor
        +int max_attempts
        +int attempts
        +current_delay_ms() int
        +register_attempt() void
        +has_exceeded() bool
        +reset() void
    }

    class LoopReport {
        +str state
        +int cycles
        +int commands_executed
        +int commands_failed
        +int reconnects
        +str stopped_reason
        +int events_emitted
    }

    class DeviceControlLoop {
        -DeviceCommandClient client
        -DeviceAdapter adapter
        -LoopConfig config
        -BackoffController backoff
        -LoopState state
        -int cycle_count
        -int consecutive_failures
        -bool stopped
        -str stopped_reason
        +run() LoopReport
        -_poll_once() dict
        -_reconnect() void
        -_emit_state_changed(state, detail) void
        -_on_connection_error(exc) void
        -_on_cycle_error(exc) void
        +stop() void
        -_snapshot() dict
    }

    class DeviceCommandClient {
        <<Protocol>>
        +get_pending(device_id, limit) dict
        +post_event(event_type, detail) dict
        +ack_commands(command_ids, device_id) dict
    }

    class DeviceAdapter {
        <<Protocol>>
        +str name
        +capabilities() list~str~
        +execute(command) DeviceExecutionResult
    }

    class HttpDeviceCommandClient {
        +str base_url
        +get_pending(device_id, limit) dict
        +post_event(event_type, detail) dict
        +ack_commands(command_ids, device_id) dict
    }

    class DeviceExecutionResult {
        +str command_id
        +bool success
        +bool should_ack
        +str event_type
        +str detail
    }

    class get_device_adapter {
        <<function>>
        +__call__(name) DeviceAdapter
    }

    DeviceControlLoop --> DeviceCommandClient : uses (injected)
    DeviceControlLoop --> DeviceAdapter : uses (injected)
    DeviceControlLoop *-- BackoffController : owns
    DeviceControlLoop ..> LoopConfig : configured by
    DeviceControlLoop ..> LoopReport : returns
    DeviceControlLoop ..> run_once : calls each cycle
    DeviceControlLoop ..> get_device_adapter : resolves adapter
    HttpDeviceCommandClient ..|> DeviceCommandClient : implements
    DeviceControlLoop ..> DeviceExecutionResult : consumes
    note for DeviceControlLoop "复用 run_once / get_device_adapter\n零改动 server.py 与 mock_device_runner.py"
```

> 测试夹具（位于 `test_device_control_loop.py`，不污染生产代码）：`FakeDeviceClient`(实现 `DeviceCommandClient`)、`FailingClient`(get_pending 抛 `URLError`)、`RaisingAdapter`(execute 抛异常)、`RecordingAdapter`(可注入 `fail_command_ids`)。

---

## 4. 程序调用流程（Mermaid sequenceDiagram）

### ① 正常持续轮询周期

```mermaid
sequenceDiagram
    participant Main as CLI main()
    participant Loop as DeviceControlLoop
    participant Client as HttpDeviceCommandClient
    participant Adapter as DeviceAdapter
    participant Evt as POST /device/events

    Main->>Loop: run()
    Loop->>Loop: state = IDLE -> _emit_state_changed(POLLING)
    Loop->>Evt: loop.state_changed(POLLING)
    loop 每个运行窗口内的轮次
        Loop->>Client: get_pending(device_id, limit)
        Client-->>Loop: pending items (dict)
        loop 逐条命令
            Loop->>Adapter: execute(command)
            Adapter-->>Loop: DeviceExecutionResult
            Loop->>Evt: POST <adapter>.command_executed/failed (post_event)
        end
        Loop->>Client: ack_commands(acked_ids) 仅 should_ack 的命令
        Loop->>Loop: cycle_count++ ; consecutive_failures=0
        Loop->>Loop: sleep(poll_interval_ms)
        Note over Loop: 检查 max_cycles / duration_ms / SIGINT
    end
    Loop->>Evt: loop.state_changed(STOPPED, stopped_reason)
    Loop-->>Main: LoopReport
```

### ② 后端不可达 → RECONNECTING → 退避 → 恢复（或 STOPPED）

```mermaid
sequenceDiagram
    participant Loop as DeviceControlLoop
    participant Backoff as BackoffController
    participant Client as HttpDeviceCommandClient
    participant Evt as POST /device/events

    Loop->>Client: get_pending(device_id, limit)
    Client--xLoop: URLError / TimeoutError (连接错误)
    Loop->>Loop: _on_connection_error -> state RECONNECTING
    Loop->>Evt: loop.state_changed(RECONNECTING, detail=backend unreachable)
    loop 退避重连，直到恢复或达上限
        Loop->>Backoff: current_delay_ms() = min(base*2^attempts, max)
        Loop->>Loop: sleep(backoff_ms)
        Loop->>Client: get_pending(...)  [重连探针]
        alt 仍失败
            Client--xLoop: URLError
            Loop->>Backoff: register_attempt()
            Loop->>Evt: loop.state_changed(RECONNECTING, detail=attempt failed, backoff_ms)
        else 探针成功（恢复）
            Client-->>Loop: items
            Loop->>Backoff: reset()
            Loop->>Loop: state -> POLLING
            Loop->>Evt: loop.state_changed(POLLING, detail=recovered)
            Loop->>Loop: 恢复正常轮询 (回到图①)
        end
    end
    Note over Loop,Backoff: 若 Backoff.has_exceeded() -> loop.state_changed(STOPPED, detail=max reconnect attempts)
```

### ③ 命令失败注入 → 记录事件 → 继续（不崩溃）

```mermaid
sequenceDiagram
    participant Loop as DeviceControlLoop
    participant Client as (Fake)DeviceCommandClient
    participant Adapter as DeviceAdapter / RaisingAdapter
    participant Evt as POST /device/events

    Loop->>Client: get_pending -> [cmd-A(失败), cmd-B(成功)]
    Loop->>Adapter: execute(cmd-A)
    Adapter-->>Loop: DeviceExecutionResult(success=False, should_ack=False)
    Loop->>Evt: POST <adapter>.command_failed (post_event, 不 ack)
    Loop->>Loop: commands_failed++ ; 不进入 ack 列表
    Loop->>Adapter: execute(cmd-B)
    Adapter-->>Loop: DeviceExecutionResult(success=True, should_ack=True)
    Loop->>Evt: POST <adapter>.command_executed
    Loop->>Client: ack_commands([cmd-B])
    Loop->>Loop: 本轮结束，继续下一轮（环不退出）

    Note over Loop,Adapter: 变体——适配器 execute 抛异常
    Loop->>Adapter: execute(cmd)
    Adapter--xLoop: RuntimeError (适配器异常)
    Loop->>Loop: _on_cycle_error -> 捕获 Exception
    Loop->>Evt: loop.cycle_failed (detail=异常类型与信息)
    Loop->>Loop: 继续下一轮（不崩溃，不进入 RECONNECTING）
```

---

## 5. 待明确事项

- **无 P0 阻塞项**。主理人已拍板的 6 项问题（运行模型 / 退避默认 / 状态上报通道 / 协议落点 / 多设备 / 停止信号）全部按拍板方案设计，不再反问。
- **P1 预留扩展点**（本架构仅预留，不实现）：
  1. `/diagnostics` 与 `/device/adapter/status` 聚合 `control_loop` 对象（`state` / `last_poll_at` / `consecutive_failures` / `cycle_count` / `adapter` / `is_mock`）。预留方式：`LoopReport` / `LoopSnapshot` 已结构化，未来 `server.py` 可挂载一个只读快照接口；`/device/events` 事件天然可聚合。
  2. 致命阈值 STOPPED 已实现于退避控制器（`AI_COMPANION_DEVICE_RECONNECT_MAX_ATTEMPTS`），P1-2 的「显式上报」已随 `loop.state_changed(STOPPED)` 一并满足。
  3. 多设备轮询（P1-4）：`DeviceControlLoop` 的 `device_id` 为单一参数，未来可扩展为 `device_ids: list[str]` 逐设备独立 loop，互不影响；当前 P0 仅 `prototype-device`。
  4. MVP demo 钩子（P1-3）、运行指标聚合（P2-1）、优雅停机写最终事件（P2-2 已在 `stop()` 与窗口到期路径实现）后续接入。
- **事件上报频率的设计决策（可调）**：`loop.state_changed` 在**每次状态跃迁**时上报（与 PRD §7.1 状态图每条箭头一致），而非「每轮无差别上报」以避免事件风暴；单轮成功但状态未变（仍 `POLLING`）不重复发 `loop.state_changed`，但每轮的命令级 `post_event` 仍照常（保持既有 `run_once` 语义）。如 PM 希望每轮心跳，可在 `LoopConfig` 增加 `heartbeat: bool` 开关（当前未加，保持最小）。

---

## 6. 任务列表（有序、含依赖）

> 说明：本增量仅新增 2 个文件、修改 1 个文档（共 3 个文件），因此任务按**模块职责 / 实现顺序**分组，而非按单文件拆分；每条任务映射到真实文件与可验收产出。

| 任务 | 名称 | 源文件 | 依赖 | 优先级 |
|---|---|---|---|---|
| **T1** | 状态机 + 退避控制器 | `backend/tools/device_control_loop.py` | — | P0 |
| **T2** | 持续 loop runner 接入 `run_once` | `backend/tools/device_control_loop.py` | T1 | P0 |
| **T3** | 状态事件上报（`loop.state_changed`） | `backend/tools/device_control_loop.py` | T2 | P0 |
| **T4** | 失败注入通道 + 连接错误/异常分类 | `backend/tools/device_control_loop.py` | T2 | P0 |
| **T5** | 协议文档 `API_PROTOCOL.md`（手机-设备控制协议） | `docs/API_PROTOCOL.md` | — | P0 |
| **T6** | 回归测试夹具 | `backend/tests/test_device_control_loop.py` | T1, T2, T3, T4 | P0 |

**依赖关系要点**：
- T1 是地基（状态枚举 + 退避控制器），被 T2/T3/T4 依赖。
- T2 在 T1 之上把 `run_once` 串成持续 loop。
- T3（状态上报）、T4（失败分类）均在 T2 的每轮骨架内织入，故依赖 T2。
- T5 独立于代码，可并行；但其内容（轮询节奏、ack 语义、退避公式、失败字段）需与 T1–T4 保持一致，建议在 T1 定稿后编写。
- T6 回归测试依赖 T1–T4 全部接口稳定，置于最后。

---

## 7. 依赖包列表

```
# 无任何新增第三方依赖。仅使用 Python 3.12 标准库。
# 复用既有模块（同仓库，非外部包）：
#   - tools/mock_device_runner.py  (run_once, DeviceCommandClient, HttpDeviceCommandClient)
#   - services/device_adapters/*   (DeviceAdapter, DeviceExecutionResult, get_device_adapter)
#   - services/device_adapter_status.py (build_device_adapter_status -> is_mock)
```

---

## 8. 共享知识（跨文件约定）

- **命名约定**：新事件 `type` 统一前缀 `loop.`（`loop.state_changed`、`loop.reconnect_attempt_failed`、`loop.cycle_failed`）；环内命令级事件沿用适配器自身 `event_type`（如 `mock_device.command_executed`），不重命名。
- **`loop.state_changed` 事件 schema**（`POST /device/events` 的 `detail` 为 JSON 字符串）：
  ```json
  {
    "state": "POLLING | RECONNECTING | STOPPED | IDLE",
    "adapter": "mock_device | http_device",
    "is_mock": true,
    "device_id": "prototype-device",
    "detail": "人类可读的跃迁原因",
    "attempt": 0,
    "backoff_ms": null,
    "cycle_count": 1
  }
  ```
  请求体：`{ "type": "loop.state_changed", "detail": "<上述 JSON 字符串>", "device_id": "prototype-device" }`。
- **退避环境变量名**（均带 `AI_COMPANION_DEVICE_` 前缀，沿用既有命名空间）：
  - `AI_COMPANION_DEVICE_POLL_INTERVAL_MS`（默认 2000，范围建议 200–60000）
  - `AI_COMPANION_DEVICE_LOOP_MAX_CYCLES`（可选，整数）
  - `AI_COMPANION_DEVICE_LOOP_DURATION_MS`（可选，整数）
  - `AI_COMPANION_DEVICE_RECONNECT_BASE_MS`（默认 1000）
  - `AI_COMPANION_DEVICE_RECONNECT_MAX_MS`（默认 30000）
  - `AI_COMPANION_DEVICE_RECONNECT_MAX_ATTEMPTS`（默认 10）
  - 复用：`AI_COMPANION_DEVICE_ADAPTER`、`AI_COMPANION_DEVICE_HTTP_*`。
- **`is_mock` 透传**：环在启动与每次状态上报时通过 `build_device_adapter_status()["adapter"]["is_mock"]` 取权威值，与 `/device/adapter/status` 保持一致；绝不自行推断或谎报。
- **连接错误判定**（`is_connection_error`）：`urllib.error.URLError` / `OSError` / `TimeoutError` 视为后端不可达 → `RECONNECTING`；其余 `Exception` 视为环内故障 → 记 `loop.cycle_failed` 并继续（满足「不静默降级 / 不崩溃」）。
- **适配器边界不可绕过**：环只通过 `get_device_adapter()` 取得 `DeviceAdapter`，每轮调用既有 `run_once()`；不新增任何绕过命令校验/TTL/retry/`device_id`/ack 的执行路径。
- **优雅停机**：`stop()` 置 `stopped` 标志并写最终 `loop.state_changed(STOPPED)`；`SIGINT` 与运行窗口到期均走同一路径。

---

## 9. 任务依赖图（Mermaid graph）

```mermaid
graph TD
    T1[T1 状态机+退避控制器] --> T2[T2 持续 loop 接入 run_once]
    T2 --> T3[T3 状态事件上报]
    T2 --> T4[T4 失败注入通道]
    T1 --> T6[T6 回归测试夹具]
    T2 --> T6
    T3 --> T6
    T4 --> T6
    T5[T5 协议文档 API_PROTOCOL.md] -.->|内容对齐 T1-T4| T6
```
