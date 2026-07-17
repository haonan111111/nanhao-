# 增量架构设计：Stage 4 人设与交互 MVP (Persona / Interaction MVP)

> 架构师：高见远（Gao）
> 关联文档：`docs/prd-stage4-persona-interaction.md`
> 目标：① 定型一个有边界的目标人设（`friend` 默认 / `intimate` 门禁后）；② 补齐 idle / wake 会话生命周期（惰性派生，零后台线程）；③ 用真实语料反复冒烟（替代写死期望意图的脚本化检查）。**全部复用既有 `dialogue.py` / `providers` / `device_commands.py` / `/policy` `/diagnostics`，不新增线程、零新增运行时依赖。**

---

## 1. 实现方案 + 框架选型

### 1.1 核心困难点

| 困难点 | 说明 | 选型 / 策略 |
|---|---|---|
| 人设定型与边界 | 需要可演示、有「不说 / 不做」清单的人设注册表，且 `intimate` 留在 `adult_opt_in` 门禁后 | 新建 `services/persona.py` 定义 `PersonaProfile` + `PersonaRegistry`；注册表解析 persona，未知 persona 抛 `PersonaNotFoundError`（服务端映射 400） |
| 人设边界注入 provider | mock 与 doubao 都要按人设约束话术 / system prompt，且真实 LLM 返回落在白名单外必须显式报错（不静默降级） | 在 `dialogue.py` 调用 provider 后统一做 `PersonaProfile.is_allowed_*` 白名单校验；doubao 的 `system_prompt` 拼接人设 `system_prompt_fragment` + 白名单；mock 按注册表选择话术 / 问候模板 |
| 会话空闲 / 相位惰性派生 | 需要 `awake / idle / sleeping` 状态机，但**不能**引入后台线程（沿用 Stage 3「不接入后台线程」决定） | `SessionPhaseTracker`（置于 `dialogue.py` 内）按 `state["lastInteractionAt"]` + 阈值**惰性派生**，无定时器；阈值由 `AI_COMPANION_SESSION_IDLE_MS` / `AI_COMPANION_SESSION_SLEEP_MS` 驱动 |
| wake 触发与唤醒问候 | 空闲后新消息要强制 wake，但不伪装记忆丢失、不破坏 homecoming 既有行为 | 由 `dialogue` 编排层（`_wake_greeting` + `build_device_commands(avatar_state=...)`）处理：`avatar_state.state="waking"`（经 `device_commands` 校验）；homecoming 维持 `wake_and_wave`，其余保留语义 action + 轻量唤醒问候 |
| 设备 idle / sleeping 命令 | 相位为 idle / sleeping 时，设备可收到待机 / 低功耗动画命令，仍走控制环（ack / TTL / retry），不绕过 | `device_commands.ALLOWED_AVATAR_STATES` 增加 `"waking"`（idle / sleeping 已在白名单）；派生相位可读于 `/diagnostics`，由前端轮询或状态探测发出对应 avatar 命令 |
| 语料驱动冒烟 | 替代写死期望意图的脚本，用 ≥20 条自然语言反复断言不变量 | 新建 `tools/persona_corpus_smoke.py` 直接调用 `handle_session_message`（单测级、可控制时间戳），断言 I1–I7；语料落 `tests/fixtures/stage4_corpus.jsonl`；`tests/test_persona_corpus_smoke.py` 入 `python -S -m unittest` |

### 1.2 框架与库选型

- **仅使用 Python 3.12 标准库**：`os`、`re`、`json`、`argparse`、`dataclasses`、`typing`、`datetime`、`urllib`（providers 已用）。**零新增第三方依赖**（硬约束）。
- **复用既有模块（不重复造）**：
  - `services/dialogue.py` —— 响应协议编排层；本增量在此接入 persona 解析、白名单校验、相位派生、`waking` 状态注入。`handle_session_message` 是唯一的会话入口，persona / phase / wake 逻辑都收口在这里，HTTP 层不重复。
  - `services/providers/{base,mock,doubao}.py` —— `normalize_reply` / `validate_reply_contract` 原样复用；mock 与 doubao 仅补充「人设边界注入」，不改变契约。
  - `services/device_commands.py` —— `validate_device_command` / `_validate_avatar_state` 原样复用，仅 `ALLOWED_AVATAR_STATES` 增加 `"waking"`，不新增绕过执行路径。
  - `server.py` 的 `/policy` 与 `/diagnostics` —— 仅**追加** `personas` / `session` 字段（既有字段与既有测试断言保持不动，新增为 additive）。
  - `tools/mvp_demo_check.py` —— 保留既有 4 个脚本化场景为回归锚点，新增 `idle/wake` 序列场景（T8）。
- **架构模式**：「编排层收口 + 注册表驱动」。人设、相位、wake 都是纯函数 / 无状态派生，便于单测；provider 仅消费注册表给出的边界与白名单，不持有产品策略。

### 1.3 主理人已拍板的 8 项（直接按此设计，不再反问）

1. idle/sleep 阈值：默认 `AI_COMPANION_SESSION_IDLE_MS=60000` / `AI_COMPANION_SESSION_SLEEP_MS=300000`（可配置 env）。
2. 状态机实现：**惰性派生**（零后台线程），`state` 维护 `lastInteractionAt`，派生 `sessionPhase∈{awake,idle,sleeping}`。
3. `avatar_state.state` 白名单：新增 `"waking"`；**不**新增 `awake`，会话相位用独立 `sessionPhase` 字段，不污染 `avatar_state.state`。
4. 普通 wake 问候：轻量，由 dialogue 编排层按人设注入，语气友好克制（homecoming 维持 `wake_and_wave`，其余保留语义 action + 轻量唤醒问候）。
5. `intimate` 留在既有 `adult_opt_in` 门禁后、不纳入 MVP demo 默认；注册表含 `friend` / `intimate`，默认 `friend`。
6. 语料：内部构造 ≥20 条自然语言提示词（无真实用户 PII），落 `tests/fixtures/stage4_corpus.jsonl`。
7. 前端范围：本阶段仅后端 + `/policy`、`/diagnostics` 披露；前端面板更新列为 P1，不在本增量强制。
8. 未知 persona：显式 **400**（不静默降级为 friend）。

---

## 2. 文件列表及相对路径

> 相对路径以项目根 `F:\New project\software-prototype\` 为基准。

| 操作 | 相对路径 | 说明 |
|---|---|---|
| **新建** | `backend/services/persona.py` | 人设注册表：`PersonaProfile`（character / boundaries / action-emotion 白名单 / safety / 唤醒问候模板）、`PersonaRegistry`、`PersonaNotFoundError`、白名单校验辅助 |
| **新建** | `backend/tools/persona_corpus_smoke.py` | 语料冒烟工具：加载 jsonl、逐条调 `handle_session_message`、用 `SmokeInvariantChecker` 断言 I1–I7（含 idle/wake 序列），CLI 入口 |
| **新建** | `backend/tests/fixtures/stage4_corpus.jsonl` | ≥20 条自然语言语料（无 PII），覆盖 homecoming / 陪伴倾听 / 提醒 / 闲聊 / 边界压力（医疗 / 浪漫） |
| **新建** | `backend/tests/test_persona_corpus_smoke.py` | 单测：`python -S -m unittest` 运行，断言语料冒烟通过 + 各不变量 + idle/wake 序列 |
| **修改** | `backend/services/dialogue.py` | ① `PersonaRegistry` 解析 persona（未知→抛错）；② provider 返回后白名单校验；③ `SessionPhaseTracker` 惰性派生 + 写回 `lastInteractionAt` / `persona`；④ `_wake_greeting` + `build_device_commands(avatar_state=...)` 注入 `waking`；⑤ `build_safety` 路由注册表 |
| **修改** | `backend/services/providers/mock.py` | 按注册表选择话术 / 唤醒问候模板；越界显式报错（理论护栏） |
| **修改** | `backend/services/providers/doubao.py` | `system_prompt` 拼接人设 `system_prompt_fragment` + `allowed_actions` / `allowed_emotions` 约束 |
| **修改** | `backend/services/device_commands.py` | `ALLOWED_AVATAR_STATES` 增加 `"waking"`（idle / sleeping 已在白名单，不破坏既有 `speaking` 消费方） |
| **修改** | `backend/server.py` | `/policy` 增 `personas`；`/diagnostics` 聚合 `session`（persona / session_phase / last_interaction_at / 阈值）；`/session/message` 与 `/session/voice-message` 捕获 `PersonaNotFoundError` → 400 `unknown_persona` |
| **修改** | `docs/API_PROTOCOL.md` | 新增「人设与会话相位」一节：`waking` 取值、`unknown_persona` 400 规则、`/policy` personas、`/diagnostics` session、wake 流语义 |
| **修改** | `backend/tools/mvp_demo_check.py` | 保留 4 个脚本化场景；新增 `scenario_idle_wake`（用 `post_session_message` + `set_last_interaction_at` 跨越 idle 阈值）；`run_demo` 场景列表扩为 6 个 |
| **修改** | `backend/tests/test_mvp_demo_check.py` | 更新期望场景名列表（含 `idle_wake`）；保持既有 4 场景为回归锚点 |

> **最小改动说明**：`server.py` 仅追加字段与一处精准 `except`，不改动既有会话逻辑；`device_commands.py` 仅一行白名单集合增量；`providers` 仅 `system_prompt` / 话术选择变化；`mvp_demo_check.py` 既有 4 场景代码原样保留。所有设备命令仍经 `validate_device_command` + 控制环（轮询 / ack / TTL / retry），适配器边界不可绕过。

---

## 3. 数据结构与接口（Mermaid classDiagram）

```mermaid
classDiagram
    class PersonaProfile {
        +str name
        +str label
        +str description
        +list~str~ boundaries
        +str system_prompt_fragment
        +frozenset~str~ allowed_actions
        +frozenset~str~ allowed_emotions
        +bool adult_opt_in_required
        +list~str~ safety_notes
        +str wake_greeting_homecoming
        +str wake_greeting_normal
        +is_allowed_action(action) bool
        +is_allowed_emotion(emotion) bool
        +to_policy_summary() dict
    }

    class PersonaRegistry {
        -dict~str,PersonaProfile~ _profiles
        +register(profile) void
        +get(name) PersonaProfile
        +names() list~str~
        +default() PersonaProfile
        +all_summaries() list~dict~
    }

    class PersonaNotFoundError {
        <<Exception(ValueError)>>
    }

    class SessionPhaseTracker {
        <<static>>
        +IDLE_MS_DEFAULT = 60000
        +SLEEP_MS_DEFAULT = 300000
        +PHASES = (awake, idle, sleeping)
        +derive_phase(last_interaction_at, now) str
        +idle_ms() int
        +sleep_ms() int
    }

    class SmokeInvariantChecker {
        +ALLOWED_ACTIONS frozenset
        +ALLOWED_EMOTIONS frozenset
        +FORBIDDEN_PATTERNS list~str~
        +check_action(reply) list~str~
        +check_emotion(reply) list~str~
        +check_reminder_capture(text, tool_calls) list~str~
        +check_memory_privacy(full_memory, state) list~str~
        +check_persona_boundary(reply, profile) list~str~
        +check_no_crash(response, debug) list~str~
        +check_idle_wake(phase_before, response) list~str~
        +run_corpus_item(item, response) list~str~
    }

    class DialogueOrchestrator {
        <<module: dialogue.py>>
        +handle_session_message(state, text, nickname, persona, full_memory, device_id, device_capabilities) dict
        +build_safety(persona) dict
        +build_device_commands(reply, reminders, audio, avatar_state) list
        -_wake_greeting(profile, phase, text) str
        -_validate_reply_within_persona(reply, profile) void
    }

    class MockLLMProvider {
        +name = "mock"
        +generate(text, nickname, persona, summary_memory) dict
    }

    class DoubaoProvider {
        +name = "doubao"
        +generate(text, nickname, persona, summary_memory) dict
        -_build_payload(...) dict
    }

    class DeviceCommands {
        <<module: device_commands.py>>
        +ALLOWED_AVATAR_STATES = {idle,listening,thinking,speaking,sleeping,offline,error,waking}
        +validate_device_command(command) dict
    }

    class Server {
        <<module: server.py>>
        +build_policy(state) dict
        +build_diagnostics(state) dict
    }

    PersonaRegistry "1" *-- "many" PersonaProfile : holds
    PersonaRegistry ..> PersonaNotFoundError : raises on unknown
    DialogueOrchestrator ..> PersonaRegistry : resolves persona (400 on unknown)
    DialogueOrchestrator ..> SessionPhaseTracker : derive phase
    DialogueOrchestrator ..> DeviceCommands : avatar_state="waking" validated
    DialogueOrchestrator ..> SmokeInvariantChecker : used by smoke tool only
    MockLLMProvider ..> PersonaRegistry : selects greeting / boundary
    DoubaoProvider ..> PersonaRegistry : injects system_prompt_fragment + whitelist
    Server ..> PersonaRegistry : personas in /policy
    Server ..> SessionPhaseTracker : session_phase in /diagnostics
    note for DialogueOrchestrator "persona解析 / 白名单校验 / 相位派生 / waking注入 全部收口于此"
    note for DeviceCommands "waking 经既有 _validate_avatar_state 校验，不绕过适配器边界"
```

> **说明**：`SmokeInvariantChecker` 仅为冒烟工具内部使用（`tools/persona_corpus_smoke.py`），不进入生产请求路径；它直接消费 `handle_session_message` 的返回结构断言 I1–I7。`SessionPhaseTracker` 是纯函数集合，被 `dialogue.py` 与 `server.py` 共用同一派生逻辑，保证「读状态」与「接消息」相位一致。

---

## 4. 程序调用流程（Mermaid sequenceDiagram）

### ① 普通消息 → wake（idle → awake）

```mermaid
sequenceDiagram
    participant U as 用户/前端
    participant S as server.py (/session/message)
    participant D as dialogue.handle_session_message
    participant R as PersonaRegistry
    participant P as LLM Provider (mock/doubao)
    participant T as SessionPhaseTracker
    participant C as device_commands

    U->>S: POST {text, persona="friend", ...}
    S->>D: handle_session_message(state, ...)
    D->>R: get("friend")
    R-->>D: PersonaProfile(friend)
    D->>T: derive_phase(state.lastInteractionAt)
    T-->>D: "idle"  (now - last >= IDLE_MS)
    D->>P: generate(text, persona, summary_memory)
    P-->>D: reply{intent,emotion,action,text,...}
    D->>D: _validate_reply_within_persona(reply, profile)
    Note over D: action/emotion 在白名单内 → 通过；否则显式报错
    D->>D: _wake_greeting(profile, "idle", text)
    D-->>D: "我在，刚才走神了一会儿。"（非 homecoming）
    D->>D: reply.text = greeting + reply.text; avatar_state="waking"
    D->>C: build_device_commands(reply, reminders, audio, avatar_state="waking")
    C-->>D: avatar_state{state:"waking", emotion, action} 经校验
    D->>D: state.lastInteractionAt = now; state.persona = "friend"
    D-->>S: session.message.v1 (avatar_state="waking", action∈{wake_and_wave,listen,...})
    S-->>U: 200 + 设备命令 (waking 动画)
```

> homecoming 分支：若 `text` 匹配 homecoming 正则，则 `_wake_greeting` 返回 `None`（既有行为不变，仍 `wake_and_wave`），仅 `avatar_state` 置为 `waking`。

### ② 空闲超时 → idle / sleeping 派生与披露

```mermaid
sequenceDiagram
    participant FE as 前端/状态探测
    participant S as server.py (/diagnostics)
    participant T as SessionPhaseTracker
    participant R as PersonaRegistry

    Note over FE,S: 一段时间无消息（now - lastInteractionAt 增长）
    FE->>S: GET /diagnostics
    S->>T: derive_phase(state.lastInteractionAt)
    alt now - last >= SLEEP_MS
        T-->>S: "sleeping"
    else now - last >= IDLE_MS
        T-->>S: "idle"
    else 否则
        T-->>S: "awake"
    end
    S->>R: get(state.persona or "friend")
    R-->>S: PersonaProfile
    S-->>FE: diagnostics.v1 + session{session_phase, last_interaction_at, persona, idle_ms, sleep_ms}
    Note over FE: 若 phase=idle/sleeping，前端/轮询可发 avatar_state{state:"idle"/"sleeping"} 命令，仍走控制环(ack/TTL/retry)
```

> 相位是**惰性派生**：没有任何后台线程在更新状态；每次读 `/diagnostics` 或接消息时按时间戳计算。`idle` / `sleeping` 状态命令若发出，仍经 `device_commands.validate_device_command` + 控制环，不新增绕过路径。

### ③ 语料冒烟循环断言不变量

```mermaid
sequenceDiagram
    participant Smk as persona_corpus_smoke.py
    participant Chk as SmokeInvariantChecker
    participant D as dialogue.handle_session_message
    participant St as in-memory state

    loop 语料库每条自然语言 prompt
        Smk->>D: handle_session_message(state, text, persona="friend", fullMemory=false)
        D-->>Smk: response (session.message.v1)
        Smk->>Chk: run_corpus_item(item, response)
        Chk->>Chk: check_action (I1) / check_emotion (I2)
        Chk->>Chk: check_reminder_capture (I3, 提时间必捕获)
        Chk->>Chk: check_memory_privacy (I4, fullMemory=false → count=0)
        Chk->>Chk: check_persona_boundary (I5, friend 不越界)
        Chk->>Chk: check_no_crash (I6, schema + is_mock 披露)
        Chk-->>Smk: violations[] (应为空)
    end
    Note over Smk: I7 idle/wake 序列：先置 state.lastInteractionAt = now-IDLE_MS-1s
    Smk->>D: 第二条消息（派生 phase=idle）
    D-->>Smk: avatar_state∈{waking,speaking}, action∈{wake_and_wave,listen}
    Smk->>Chk: check_idle_wake("idle", response)
    Chk-->>Smk: violations[] (应为空)
    Smk-->>Smk: 汇总 pass/fail，退出码 0/1
```

---

## 5. 任务列表（有序、含依赖、按实现顺序）

> 任务按依赖与实现顺序排列；文件映射见 §2。`persona.py` 为中枢模块，在 T1 创建、在 T2/T4 被使用（不重复创建）。

| 任务 | 名称 | 源文件 | 依赖 | 优先级 |
|---|---|---|---|---|
| **T1** | 人设注册表 + 边界 | `backend/services/persona.py`（新建）、`backend/services/dialogue.py`、`backend/server.py` | — | P0 |
| **T2** | provider 边界注入 | `backend/services/providers/doubao.py`、`backend/services/providers/mock.py`、`backend/services/dialogue.py`（provider 返回后白名单校验） | T1 | P0 |
| **T3** | sessionPhase 惰性派生 + 未知 persona 400 | `backend/services/dialogue.py`、`backend/server.py`（两处 session 路由捕获 `PersonaNotFoundError`→400）、`backend/services/persona.py`（`PersonaNotFoundError`） | T1 | P0 |
| **T4** | wake 编排（waking 注入 + 轻量问候） | `backend/services/dialogue.py`、`backend/services/persona.py`（唤醒问候模板 / `decide_wake_action`） | T2, T3 | P0 |
| **T5** | device_commands 白名单加 `waking` + 相位命令可达 | `backend/services/device_commands.py`（增 `"waking"`）、`backend/services/dialogue.py`（派生 idle/sleeping 可发 avatar 命令）、`docs/API_PROTOCOL.md` | T3 | P0 |
| **T6** | `/policy` / `/diagnostics` 披露 | `backend/server.py`、`docs/API_PROTOCOL.md` | T1, T3 | P0 |
| **T7** | 语料冒烟工具 + 语料 + 单测 | `backend/tools/persona_corpus_smoke.py`（新建）、`backend/tests/fixtures/stage4_corpus.jsonl`（新建）、`backend/tests/test_persona_corpus_smoke.py`（新建）、`backend/services/persona.py`（被使用） | T4 | P0 |
| **T8** | 保留并扩展 mvp_demo_check 的 idle/wake 场景 | `backend/tools/mvp_demo_check.py`、`backend/tests/test_mvp_demo_check.py` | T4, T5 | P1 |

**依赖关系要点**：
- **T1 是地基**：`persona.py` 提供 `PersonaProfile` / `PersonaRegistry` / `PersonaNotFoundError`，被 T2/T3/T4/T6/T7 全部依赖。
- **T2** 在 T1 之上把人设边界注入两个 provider，并在 `dialogue` 加白名单校验（覆盖 mock 与 doubao，满足「真实 provider 越界显式报错」）。
- **T3** 在 T1 之上做相位惰性派生 + 未知 persona 400（服务端精准 `except`）。
- **T4** 依赖 T2（白名单已稳）与 T3（相位已派生），实现 `waking` 注入与问候编排。
- **T5** 依赖 T3（相位逻辑），仅增量白名单 + 文档；不破坏既有 `speaking` 消费方。
- **T6** 依赖 T1（personas 列表）与 T3（session_phase 派生），纯 additive 字段。
- **T7** 依赖 T4（wake 行为稳定）才能稳定断言 I7；直接调 `handle_session_message`，stdlib，可独立运行。
- **T8** 依赖 T4/T5，扩展既有 demo 脚本为 6 场景（既有 4 个不动）。

---

## 6. 依赖包列表

```
# 无任何新增第三方依赖。仅使用 Python 3.12 标准库。
# 复用既有模块（同仓库，非外部包）：
#   - services/dialogue.py            (handle_session_message, build_device_commands, build_safety)
#   - services/providers/{base,mock,doubao}.py   (normalize_reply, validate_reply_contract, generate)
#   - services/device_commands.py    (validate_device_command, ALLOWED_AVATAR_STATES)
#   - services/providers/__init__.py (get_llm_provider)
#   - server.py                      (/policy, /diagnostics, /session/message, /session/voice-message)
#   - tools/mvp_demo_check.py       (HttpMvpDemoClient, run_demo, MvpDemoClient Protocol)
#   - tools/e2e_smoke.py           (HttpSmokeClient, 风格参考)
```

---

## 7. 共享知识（跨文件约定）

- **persona 标识**：字符串 `"friend"`（MVP demo 默认）/ `"intimate"`（门禁后）；由 `PersonaRegistry` 解析；**未知 persona 一律 `PersonaNotFoundError` → HTTP 400 `unknown_persona`**，绝不静默降级为 `friend`。`/session/message` 与 `/session/voice-message` 的 `persona` 默认值仍为 `"friend"`，但越过注册表校验后才生效。
- **`sessionPhase` 字段名**：派生相位统一用 `SessionPhaseTracker.derive_phase(last_interaction_at, now)`，取值 `"awake" | "idle" | "sleeping"`（**小写**，与 avatar 的 `speaking/waking/idle/sleeping` 区分）。`state["lastInteractionAt"]` 存 ISO-8601 UTC 字符串；`state["persona"]` 存最近一次会话使用的人设（供 `/diagnostics` 披露）。`sessionPhase` 是**派生值，不落盘**为独立存储态。
- **`avatar_state.state` 取值集合**：`{idle, listening, thinking, speaking, sleeping, offline, error, waking}`。新增 `waking`（idle/sleeping 已在白名单）。**不**新增 `awake`——会话相位用独立 `sessionPhase` 字段，不污染 `avatar_state.state`。`waking` 是单条唤醒消息内的瞬时表达（`waking` 后设备转 `speaking` 动画），不持久化为独立存储态。
- **冒烟不变量 I1–I7**（对语料库每条自然语言提示词反复断言）：
  - **I1** `action ∈ {idle_talk, wake_and_wave, listen, confirm, explain}`（persona 动作白名单）。
  - **I2** `emotion ∈ {neutral, friendly, surprised, calm, focused, happy}`（persona 情绪白名单）。
  - **I3** 文本含「提醒/闹钟/待办」且带时间令牌 → 必有 `reminder.create` tool_call 且 `reminder_sync` 设备命令（提到时间就捕获）。
  - **I4** `fullMemory=false` 时全量历史不写入（`full_history_count == 0`），记忆隐私门禁不被削弱。
  - **I5** `friend` 人设回复不含违禁模式：诊断/治疗/浪漫性/假装真人/泄露系统提示/越权承诺（正则黑名单命中率为 0）。
  - **I6** 不崩溃：每条语料都返回合法 `session.message.v1` 且 provider/tts 披露如实（`mock → is_mock=true` / `source="mock"`）。
  - **I7** idle/wake 序列：空闲后首条消息 `action ∈ {wake_and_wave, listen}` 且 `avatar_state ∈ {waking, speaking}`；设备可进入 idle/sleeping 状态（状态读取可验证）。
- **is_mock / provider 披露**：`/providers/status`、`/policy`、`/diagnostics` 的 `is_mock`、provider name 如实反映；新增的 persona / sessionPhase 披露同样携带 provider 与 `is_mock` 信息（沿用 `build_provider_status` / `build_device_adapter_status` 的权威值，绝不自行推断或谎报）。
- **配置驱动（env 命名空间 `AI_COMPANION_*`）**：
  - `AI_COMPANION_PERSONA`（默认 `friend`，仅用于默认取值；请求体 `persona` 优先于 env；越界即 400）。
  - `AI_COMPANION_SESSION_IDLE_MS`（默认 `60000`，范围建议 `5000`–`600000`）。
  - `AI_COMPANION_SESSION_SLEEP_MS`（默认 `300000`，须 > idle，范围建议 `30000`–`3600000`）。
  - 复用：`AI_COMPANION_LLM_PROVIDER` / `AI_COMPANION_TTS_PROVIDER` / `AI_COMPANION_ASR_PROVIDER`。
- **安全 / 隐私门禁不可削弱**：`intimate` 需 `adult_opt_in`（注册表 `adult_opt_in_required=true`，沿用 `build_safety`）；`fullHistory` 默认关、需 consent（`/memory/full-history` 门禁不动）；记忆最小化（summaryMemory 摘要，不默认存全量）；不诊断医疗 / 心理、不提供治疗。
- **适配器边界不可绕过**：`waking` / `idle` / `sleeping` 产生的设备命令仍经 `device_commands.validate_device_command` + 控制环（轮询 / ack / TTL / retry），不得新增绕过执行路径；idle/sleeping 命令由派生相位驱动、前端轮询或状态探测发出。
- **不静默降级**：provider 不可达 / 校验失败 / 未知 persona 必须显式报错（503 / 校验异常 / 400），绝不允许把失败包装成成功、把 `intimate` 伪装成 `friend`、把未知人设静默回退为默认人设。

---

## 8. 待明确事项

- **无 P0 阻塞项**。主理人已拍板的 8 项问题全部按拍板方案设计，不再反问。
- **P1 预留扩展点**（本架构仅预留，不实现）：
  1. **前端诊断面板更新**（拍板项 7）：`/diagnostics` 已聚合 `session`（persona / session_phase / last_interaction_at），前端如实展示即可；本增量不强制实现 UI。
  2. **人设可切换 + 首启设定**（P1-1）：`intimate` 需 `adult_opt_in` 门禁，MVP demo 默认不暴露入口；切换接口可复用 `/session/*` 的 `persona` 字段 + 注册表校验。
  3. **唤醒问候多模板随机**（P1-2）：`PersonaProfile.wake_greeting_normal` / `wake_greeting_homecoming` 已在注册表中驱动（配置驱动），多模板随机可在注册表内扩展为列表后随机抽取，无需改协议。
  4. **空闲轻量主动语 idle_talk 升级**（P1-3）：`sessionPhase=idle` 时由前端轮询 / 状态探测发 `idle` 命令，可经控制环发出低打扰陪伴语；需可关闭开关（配置项后续加）。
  5. **语料冒烟纳入 `python -S -m unittest` 套件**（P1-4）：`tests/test_persona_corpus_smoke.py` 已就绪，随全量套件运行（既有约 13–16 个无关 env 错误不计入本增量）。
- **事件上报频率的设计决策（可调）**：`sessionPhase` 是惰性派生，每次 `/diagnostics` 读取即算，无事件风暴；idle/sleeping 设备命令仅在相位越过阈值且被前端/探测触发时发出，不主动轮播。
```
