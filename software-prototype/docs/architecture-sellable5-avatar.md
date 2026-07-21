# 架构设计：可售产品阶段 5 — Avatar 内容管线（Avatar Content Pipeline）

> 架构师：高见远（Bob / software-architect）
> 团队：`software-sellable-p5-avatar`
> 上游 PRD：`docs/prd-sellable5-avatar.md`（增量 PRD，314 行）
> 代码基线：`F:\New project\software-prototype\`（Python 3.12 标准库 `http.server` 后端 + 原生 JS 前端，零新增第三方依赖）
> 本文档**只做架构设计 + 任务分解，不含实现代码**。结构对齐 `docs/architecture-sellable4-ai-service.md`。
> 主理人（齐活林）已拍板的 **6 个决策全部采纳、不再变更**（见 §0）。

---

## 0. 设计依据与主理人 6 决策落点

| # | 主理人决策 | 本设计落点 |
| --- | --- | --- |
| 1 | 中间态 `listening/thinking` 由**前端派生** + 语音流拆分为 `/asr/transcribe`(listening) → `/session/message`(thinking)；后端同步、不引入 SSE（SSE 留 P2） | 前端 `AvatarStateMachine` 按请求生命周期派生中间态；语音模式先调 `/asr/transcribe` 显示 `listening` 再调 `/session/message` 显示 `thinking`；打字模式直达 `/session/message`（不显示 `listening`）。后端保持同步 stdlib。 |
| 2 | 错误/降级诚实度边界：主区只显示**中性明确文案 + 原因 hint**；provider 名/错误码/缺失配置仅 `/diagnostics` 全量披露 | 前端 `applyError(error, kind, message)` 用本地中性文案映射表，`#caption` 仅显示中性文案；错误体 `message`（技术细节）不进主区；`/diagnostics` 维持 `provider_status`/`ai_service` 全量技术披露（回归不变）。 |
| 3 | 打字输入**不展示 listening**（或 <150ms 极短折叠，无真实 ASR）；仅语音模式（`/asr/transcribe`）显示完整 listening | 打字路径 `beginThinking()` 直接进 `thinking`；语音路径 `beginListening()` 仅存在于 `/asr/transcribe` 调用期间。 |
| 4 | 占位资产"真实 3D 缺口"披露：UI 角落标"占位预览 / placeholder"，`/diagnostics` 记录 `avatar_render=placeholder(deferred)` | `index.html` 加占位角标；`/diagnostics` 加 `avatar.render="placeholder(deferred)"`（读 `avatar_state.AVATAR_RENDER_MODE` 常量，详见 §2/§8 取舍）。 |
| 5 | web avatar 与 device 通道**统一状态词表**；web 复用后端 `avatar_state` 同套 state/emotion/action，前端只渲染、不新造状态名 | 新增 `services/avatar_state.py` 为状态词表单一事实来源；`/session/*` 成功响应顶层 `avatar` 块与 `avatar_state` 设备命令**同源同值**；前端 `AvatarStateMachine` 只消费、不发明。 |
| 6 | 唤醒/回家动画**后端权威驱动**（`dialogue.py` 返回的 `avatar.state`），前端不自行猜测相位 | `dialogue.py` 返回 `waking`/`homecoming` 终态；前端 `applyServerAvatar` 直接使用，不自判 idle/sleeping。 |

**贯穿硬约束（继承自阶段 1+3+4，不可削弱）**：零新增依赖；无静默降级；mock/real 显式披露；`is_mock` 仍只来自 `provider_status.build_provider_status()`；后端阶段 5 改动只在 orchestration 层（dialogue.py 补词表 + `avatar` 响应字段，`/diagnostics` 仅读常量）；不污染 `providers/*`/`asr/*`/`tts/*`；记忆最小化（状态机不持久化对话明文）。

---

## 1. 实现方案 + 框架选型

### 1.1 技术约束（与阶段 4 一致，不可削弱）

| 约束 | 本阶段落点 |
| --- | --- |
| 零新增第三方依赖 | 后端仅 Python 3.12 标准库；前端仅原生 JS（**不引入 React / 动画库 / 3D 库**）。新增 `frontend/` 子目录下的纯 `.js`/`.css` 文件。 |
| 无静默降级 | 后端非 2xx（503/429/400/422/403）在前端如实呈现 `error`/`blocked` + 中性文案；`requestAiReply` **不再回退本地 `mockAiReply`**。 |
| mock/real 显式披露 | 占位资产标注"占位预览 / placeholder"；`/diagnostics` 记录 `avatar_render=placeholder(deferred)`；真实 3D 作为 Decision Rule 明确推迟缺口。 |
| 复用权威来源 | 状态词表 = 后端 `avatar_state`；`is_mock` = `provider_status`；错误映射 = 阶段 4 错误码。前端只渲染。 |
| 不绕 provider 边界 | 阶段 5 后端改动落在 `dialogue.py`（补词表 + `avatar` 块）与 `/diagnostics`（读常量）。`providers/*`/`asr/*`/`tts/*` 纯接口**不修改**。 |
| 记忆最小化 | 状态机不持久化对话明文；仅消费 `avatar.{state,emotion,action}` 与错误 `kind`。 |

### 1.2 关键设计决策

1. **状态词表单一事实来源 = 新增 `services/avatar_state.py`（orchestration 支撑层）**
   - 该模块是 orchestration 层的新支撑模块（与阶段 4 的 `rate_limit`/`content_safety` 同性质，位于 `services/`），被 `dialogue.py` 调用；**不进入 `providers/*`/`asr/*`/`tts/*`**，符合"不污染 provider 纯接口"。
   - 承载：`AVATAR_STATES` 词表（9 态）、`AVATAR_RENDER_MODE`（占位披露常量）、`build_avatar_state(state, emotion, action, reason=None)` 构造器、`map_error_to_avatar(error, kind)`（错误码→`error`/`blocked` + 中性文案，供前端镜像/P1 后端化复用）。

2. **`dialogue.py` 仅补齐词表 + 成功响应顶层 `avatar` 块（严格只在 orchestration 层）**
   - 把 `avatar_state` 取值从 `{speaking, waking}` 扩为完整 9 态；新增 `_derive_avatar_state(phase, text)`：`phase ∈ {idle, sleeping}` 且 `HOME_RE` 命中 → `homecoming`，否则 → `waking`；其余 → `speaking`。
   - `build_session_response` 新增顶层 `avatar: {state, emotion, action, reason?}`，值与 `build_device_commands` 的 `avatar_state` 设备命令**同源同值**，web 与 device 通道一致。
   - **P0 不在错误响应里加 `avatar` 块**：错误响应沿用阶段 4 的 `{error, kind, message}`，由前端映射（见决策 1/2 + §8 取舍）。P1-1 再让 server.py 错误响应带 `avatar`（轻微放宽约束，已在 T5 标注）。

3. **前端 `AvatarStateMachine`（替代/包裹 `MockDeviceAdapter` 的 mode 自管）**
   - 单一事实来源 = 后端响应 `avatar` 块（终态 `speaking`/`waking`/`homecoming`）。
   - 派生中间态：`beginListening()`（仅语音）、`beginThinking()`（打字/ASR 后）。
   - 错误映射：`applyError(error, kind, message)` → `error`/`blocked` + 中性文案，**绝不调用 `mockAiReply`**。
   - 阈值复用阶段 4 `SessionPhaseTracker`：前端从已拉取的 `/diagnostics` 读 `session.idle_ms`/`session.sleep_ms`，不自造（见 §8 待明确 #5）。

4. **语音流拆分为两次调用；打字直达**
   - 语音模式：`POST /asr/transcribe`（期间 `listening`）→ 取 `transcript` → `POST /session/message`（期间 `thinking`）→ `applyServerAvatar(speaking)`。
   - 打字模式：直接 `POST /session/message`（`thinking` 极短，无 `listening`）。

5. **诚实度边界**：`#caption` 主区只显示中性文案（见 §1.4）；技术细节（`provider`/`error`/`missing_config`）只在 `/diagnostics` 全量披露，主区不喧宾夺主。

6. **占位披露**：`index.html` 角落标"占位预览 / placeholder"；`/diagnostics` 加 `avatar.render` 字段（读 `AVATAR_RENDER_MODE`）。

### 1.3 权威状态词表（单一事实来源，9 态）

> 后端 `avatar_state` 与前端 `AvatarStateMachine` 共用同一套 `state/emotion/action` 字符串；前端不新造状态名。

| `state` | 含义 | 触发来源（后端权威） | 占位视觉（CSS/SVG，前端） |
| --- | --- | --- | --- |
| `idle` | 待机 | 无输入且未超 idle 阈值 | 呼吸动画（`.breathe`） |
| `listening` | 听写中 | **前端派生**（语音 `/asr/transcribe` 期间） | 头部声波环（`.pulse-ring`） |
| `thinking` | 思考中 | **前端派生**（`/session/message` 调用期间） | 头部柔光（`.think-pulse`） |
| `speaking` | 说话中 | 后端 `avatar.state=speaking` | 张嘴（`.lip-sync`） |
| `waking` | 唤醒过渡 | 后端 `avatar.state=waking`（idle/sleeping 收输入） | 上升（`.rise`） |
| `homecoming` | 回家 | 后端 `avatar.state=homecoming`（`HOME_RE` 命中） | 上升 + 挥手（`.rise`+`.wave`） |
| `sleeping` | 休眠 | 超 sleep 阈值（前端按 `/diagnostics` 阈值派生） | 低透明下沉（`.sleeping`） |
| `error` | 错误/降级 | 后端 `503/429`（provider/circuit/rate/budget）—前端映射 | 红色故障（`.error`+`.glitch`） |
| `blocked` | 边界拦截 | 后端 `400/422/403`（safety/clinical/age）—前端映射 | 盾牌（`.blocked`+`.shield-pulse`） |

`emotion`（surprised/calm/focused/neutral/friendly…）与 `action`（wake_and_wave/listen/confirm/idle_talk…）沿用 `dialogue.py` 既有字段，仅做渲染映射。

### 1.4 错误码 → avatar 映射（前端镜像，P0；P1 后端化见 T5）

| HTTP | `error` | 前端映射 `state` | 中性 `#caption` 文案（主区，不显示技术细节） |
| --- | --- | --- | --- |
| `503` | `provider_not_ready` / `circuit_open` / `provider_request_failed` | `error` | 服务降级：AI 暂不可用，请稍后 |
| `429` | `rate_limited` | `error` | 请求太频繁，请稍后再试 |
| `429` | `budget_exceeded` | `error` | 额度已用尽，请稍后再试 |
| `400` | `content_safety_violation` | `blocked` | 这条内容我需要先确认一下边界 |
| `422` | `clinical_boundary_violation` | `blocked` | 这个话题我需要先停一下 |
| `403` | `age_consent_required` | `blocked` | 这个模式需要先完成成年同意 |

> 阶段 4 错误码语义**完全复用，不新增**。技术细节（provider 名/错误码/`missing_config`）仅在 `/diagnostics` 全量披露，主区不呈现。

---

## 2. 文件列表（区分【新建】/【修改】）

### 【新建】

| 文件（相对 `software-prototype/`） | 职责 |
| --- | --- |
| `backend/services/avatar_state.py` | 状态词表单一事实来源：`AVATAR_STATES`（9 态集合）、`AVATAR_RENDER_MODE`（占位常量）、`build_avatar_state(state, emotion, action, reason=None) -> dict`、`map_error_to_avatar(error, kind) -> dict`。被 `dialogue.py` 调用；不污染 provider 接口。 |
| `frontend/avatar.js` | `AvatarStateMachine`：消费后端 `avatar` 块（终态）+ 派生 `listening/thinking` + 错误映射 `applyError` + `idle/sleep` 过渡 + `render()`（更新 `#avatar` class、`#caption`、`--glow` 情绪变量、`aria-live`）。纯原生 JS，挂在 `window.AvatarStateMachine`，先于 `app.js` 加载。 |
| `frontend/avatar-state.css` | 9 态样式 + 动画 keyframes（`breathe`/`pulse-ring`/`think-pulse`/`lip-sync`/`rise`/`wave`/`glitch`/`shield-pulse`）+ emotion 变量映射（`[data-emotion=...]` 调 `--glow`）。 |
| `frontend/asset-manifest.js` | 轻量 `ASSET_MANIFEST`（`{id, type:"placeholder", placeholder:true, stateVariants:[...]}`），`AvatarStateMachine.resolveForState(state)` 据状态取占位视觉。真实 3D 接入只替换此 manifest + 渲染层，不动状态机。 |
| `backend/tests/test_avatar_state.py` | 单测：`build_avatar_state` 形状、`AVATAR_STATES` 含 9 态、`map_error_to_avatar` 对 6 类错误码映射正确、`AVATAR_RENDER_MODE` 为 `placeholder(deferred)`。 |
| `backend/tests/test_api_session_avatar.py` | 集成：`/session/message` 与 `/session/voice-message`（间接）成功响应含顶层 `avatar.{state,emotion,action}`；`HOME_RE` 命中 → `homecoming`；idle/sleeping 收输入 → `waking`；`is_mock` 仍只来自 `provider_status`（回归 `test_provider_disclosure.py`）。 |
| `frontend/tests/avatar-state.test.mjs` | 零依赖纯函数单测（Node 内置 `node:test` + `node:assert`）：`map_error_to_avatar` 映射、`beginListening/beginThinking/applyServerAvatar/applyError` 状态转移、caption 文本、不调用 mock 的不变量。 |

### 【修改】

| 文件 | 改动要点 |
| --- | --- |
| `backend/services/dialogue.py` | 新增 `_derive_avatar_state(phase, text)`（扩 `homecoming`）；`handle_session_message` 用其决定 `avatar_state` 并同步 `build_device_commands`；`build_session_response` 新增顶层 `avatar` 块；改 `from services.avatar_state import build_avatar_state, AVATAR_RENDER_MODE`。**不触碰横切编排与 provider 调用**。 |
| `backend/server.py` | `build_diagnostics` 增加 `avatar: {"render": AVATAR_RENDER_MODE}`（`from services.avatar_state import AVATAR_RENDER_MODE`）。仅读取常量，不新增 provider 逻辑。 |
| `index.html` | `<head>` 引 `frontend/avatar-state.css`；`<body>` 在 `app.js` 前引 `frontend/asset-manifest.js` + `frontend/avatar.js`；`#avatar` 区加"占位预览 / placeholder"角标；新增"语音输入"切换按钮（模拟语音模式，诚实展示 listening）。 |
| `app.js` | 用 `AvatarStateMachine` 替换 `MockDeviceAdapter.mode` 自管；重构 `requestAiReply` 为 `sendText(inputMode)`：打字→`/session/message`；语音→`/asr/transcribe`→`/session/message`；**非 2xx 不再回退 `mockAiReply`**，改 `avatar.applyError(...)` 并在 chat 区显示系统提示；`handleUserMessage` 按 `avatar` 块驱动 speaking 动画与回到 idle。 |
| `styles.css` | 把 `.avatar.speaking/.sleeping/.error` 与张嘴动画迁移到 `frontend/avatar-state.css`；保留基础 `.avatar` 布局与 `.display-chamber` 等；删除重复状态类避免与 avatar-state.css 冲突。 |
| `docs/API_PROTOCOL.md` | 记录 `/session/message` 顶层 `avatar` 块形状、`/diagnostics` 的 `avatar.render` 字段、占位披露约定；阶段 4 协议不变。 |

---

## 3. 数据结构与接口（类图，Mermaid）

```mermaid
classDiagram
    class AvatarStateVocab {
        <<module: services.avatar_state>>
        +AVATAR_STATES: set~str~
        +AVATAR_RENDER_MODE: str
        +build_avatar_state(state, emotion, action, reason) dict
        +map_error_to_avatar(error, kind) dict
    }
    class AvatarBlock {
        +state: str
        +emotion: str
        +action: str
        +reason: str|null
    }
    class DialogueOrchestration {
        +handle_session_message(state, text, nickname, persona, full_memory, device_id, device_capabilities) dict
        -_derive_avatar_state(phase, text) str
    }
    class ServerEndpoints {
        +POST /session/message
        +POST /asr/transcribe
        +GET /diagnostics
    }
    class AvatarStateMachine {
        <<frontend: frontend/avatar.js>>
        -current: AvatarBlock
        -idleMs: int
        -sleepMs: int
        +applyServerAvatar(block) void
        +beginListening() void
        +beginThinking() void
        +applyError(error, kind, message) void
        +toIdle() void
        +toSleep() void
        -render() void
    }
    class AssetManifest {
        <<frontend: frontend/asset-manifest.js>>
        +entries: list~dict~
        +resolveForState(state) dict
    }
    class MockDeviceAdapter {
        <<frontend: app.js>>
        +connect() void
        +wake(reason) void
        +sleep() void
    }

    AvatarStateVocab ..> AvatarBlock : builds
    DialogueOrchestration ..> AvatarStateVocab : build_avatar_state
    DialogueOrchestration ..> AvatarBlock : embeds in response.avatar
    ServerEndpoints ..> AvatarStateVocab : AVATAR_RENDER_MODE (diagnostics)
    AvatarStateMachine ..> AvatarBlock : consumes / derives
    AvatarStateMachine ..> AssetManifest : resolveForState
    MockDeviceAdapter ..> AvatarStateMachine : delegates avatar rendering
    AvatarStateVocab ..> AvatarStateMachine : shared state vocabulary
```

---

## 4. 程序调用流程（时序图，Mermaid）

### 4.1 打字输入：直达 `/session/message`（thinking → speaking）

```mermaid
sequenceDiagram
    participant U as User
    participant UI as AvatarStateMachine(app.js)
    participant S as server POST /session/message
    participant D as Dialogue(handle_session_message)
    U->>UI: 输入文字并提交（打字模式）
    UI->>UI: beginThinking()  %% 打字不展示 listening
    UI->>S: POST /session/message {text, nickname, persona, fullMemory}
    S->>D: handle_session_message(...)
    D->>D: 横切编排(限流→预算→安全→重试/熔断→provider→安全→指标→临床)
    D->>D: _derive_avatar_state(phase, text) -> speaking|waking|homecoming
    D-->>S: 200 {reply, avatar:{state,emotion,action}}
    S-->>UI: 200 response
    UI->>UI: applyServerAvatar(response.avatar)  %% 终态权威
    UI->>UI: 播放 speaking 动画(时长≈display_text长度)
    UI->>UI: toIdle() 无新输入(≤idleMs)
```

### 4.2 语音输入：`/asr/transcribe`(listening) → `/session/message`(thinking → speaking)

```mermaid
sequenceDiagram
    participant U as User
    participant UI as AvatarStateMachine
    participant A as server POST /asr/transcribe
    participant S as server POST /session/message
    participant D as Dialogue
    U->>UI: 语音输入（语音模式）
    UI->>UI: beginListening()  %% 仅语音模式显示
    UI->>A: POST /asr/transcribe {audio_base64/text}
    A-->>UI: 200 {transcript}
    UI->>UI: beginThinking()
    UI->>S: POST /session/message {text: transcript, ...}
    S->>D: handle_session_message(...)
    D-->>S: 200 {avatar:{state,emotion,action}}
    S-->>UI: 200
    UI->>UI: applyServerAvatar -> speaking
```

### 4.3 错误/拦截：非 2xx → 前端 `applyError`（error/blocked，**绝不本地 mock）

```mermaid
sequenceDiagram
    participant UI as AvatarStateMachine
    participant S as server POST /session/message
    participant D as Dialogue
    UI->>S: POST /session/message
    S->>D: handle_session_message
    D-->>S: raise RateLimitExceededError / ClinicalBoundaryViolation / ...
    S-->>UI: 429/400/422/403/503 {error, kind, message}
    UI->>UI: applyError(error, kind, message)
    Note over UI: map_error_to_avatar -> error/blocked + 中性文案
    UI->>UI: 绝不调用 mockAiReply
    UI-->>UI: chat 区显示系统提示(非 AI 假回复)，主区仅中性文案
    Note over S: 技术细节仅 /diagnostics 全量披露
```

### 4.4 唤醒 / 回家：后端权威 `avatar.state`（前端不猜测相位）

```mermaid
sequenceDiagram
    participant UI as AvatarStateMachine
    participant S as server POST /session/message
    participant D as Dialogue
    Note over D: phase = idle / sleeping
    UI->>S: POST /session/message {"宝宝我回来啦"}
    S->>D: handle_session_message
    D->>D: HOME_RE 命中 -> _derive_avatar_state -> "homecoming"
    D-->>S: 200 {avatar:{state:"homecoming", emotion, action}}
    S-->>UI: 200
    UI->>UI: applyServerAvatar -> homecoming 动画 + 回家文案
```

---

## 5. 待明确事项（设计级取舍 / 需主理人或 PM 拍板）

> 以下为架构师实现级取舍与少量需确认点，已尽量按"最小改动 + 诚实不美化"原则固化；标注「需确认」的请主理人/PM 决策。

1. **【需确认】P0 错误响应是否也带 `avatar` 块**：本设计 P0 选择**前端映射**（严格符合"后端改动只在 dialogue.py"），后端 `avatar` 块仅出现在成功响应。P1-1（`avatar.reason` 由后端填充更友好文案）再让 `server.py` 错误响应带 `avatar` 块（轻微放宽"只在 dialogue.py"约束），已在 T5 标注。若主理人要求 P0 即后端化，T5 部分工作前移。
2. **【需确认】"语音模式"如何触发**：原型无真实麦克风，建议 `index.html` 新增"语音输入"切换按钮（模拟），以诚实展示 `listening`；打字默认不展示 `listening`。是否加 UI 控件、还是复用既有"模拟异常"式按钮，请 PM 定。
3. **【需确认】完全离线（后端不可达，网络错误而非 HTTP 错误）是否仍允许本地 mock 兜底**：本设计保留为"Local only"独立演示模式——`state.backendOnline=false` 时连接标签明确标注 `Local`，允许本地 `mockAiReply` 以驱动演示；**仅当后端返回非 2xx（HTTP 错误）时才禁止回退**。若主理人认为应一律如实 `error`，请指示（将削弱独立演示能力）。
4. **`frontend/` 子目录**：团队 lead 提示建议 `frontend/avatar.js`，本设计采用 `frontend/` 子目录（`avatar.js`/`avatar-state.css`/`asset-manifest.js`/`tests/`），`index.html` 相应改 `<script>/<link>` 路径；服务器 `translate_path` 从 ROOT 解析，`frontend/` 可正常服务。
5. **idle/sleep 阈值前端来源**：前端从已拉取的 `/diagnostics` 读 `session.idle_ms`/`session.sleep_ms`（同 `SessionPhaseTracker`），不自造；阈值变更只改环境变量 `AI_COMPANION_SESSION_IDLE_MS`/`AI_COMPANION_SESSION_SLEEP_MS`。读取时机依赖 `syncDiagnostics()`（已在 `checkBackend`/`requestAiReply` 后调用）。
6. **`/diagnostics` 增 `avatar.render` 字段的轻微张力**：该字段在 `server.py` 读取 `AVATAR_RENDER_MODE` 常量（决策 #4 明确要求）。虽属 `server.py` 改动，但不新增 provider 逻辑、仅为披露常量，**不违反"不污染 providers"本质**。若主理人坚持零 `server.py` 改动，可改为仅前端 badge 披露、`/diagnostics` 不记录（本设计默认两者都做）。
7. **`/session/voice-message` 在 P0 新流程中不再被前端直接使用**（改为拆分两次调用）；该端点保留作后端完整性，回归测试仍覆盖其 `session.avatar` 嵌套（T4）。

---

## 6. 依赖包列表（应为空）

| 包 | 用途 | 状态 |
| --- | --- | --- |
| （无） | 后端仅 Python 3.12 标准库（`json`/`os`/`re`/`time`/`datetime`/`typing`/`urllib` 等）；前端仅原生 JS + 浏览器 CSS 动画；前端测试用 Node 内置 `node:test`+`node:assert`（零第三方）。 | 零新增第三方依赖 |

---

## 7. 共享知识（跨文件约定，供工程师实现）

1. **状态词表单一事实来源**：`services/avatar_state.py.AVATAR_STATES`（9 态）与 `build_avatar_state()`。**后端 `dialogue.py` 的 `avatar_state` 变量、`/session/*` 响应顶层 `avatar` 块、设备命令 `avatar_state` 三者同源同值**；前端 `AvatarStateMachine` 只消费、不发明状态名。`is_mock` 仍只来自 `provider_status.build_provider_status()`（阶段 4 不变）。
2. **`avatar` 块形状（成功响应顶层）**：
   ```json
   { "state": "speaking|waking|homecoming", "emotion": "friendly", "action": "idle_talk", "reason": null }
   ```
   `reason` 仅在 error/blocked 终态或错误响应体填人类可读原因（P1-1 后端化）；`emotion`/`action` 沿用 `reply` 既有字段。
3. **错误码 → avatar 映射（前端镜像 `avatar_state.map_error_to_avatar`）**：见 §1.4。阶段 4 错误码语义完全复用，不新增。技术细节（`provider`/`error`/`missing_config`）仅在 `/diagnostics` 全量披露，主区不呈现。
4. **前端中间态派生规则（决策 #1/#3）**：`listening` 仅在语音模式 `/asr/transcribe` 调用期间出现；`thinking` 在 `/session/message` 调用期间出现；`speaking`/`waking`/`homecoming` 以后端 `avatar.state` 为终态权威。打字模式 `beginThinking()` 直接进 `thinking`，不显示 `listening`。
5. **阈值复用（决策隐含）**：前端 idle/sleep 阈值**不硬编码**，从 `/diagnostics` 的 `session.idle_ms`/`session.sleep_ms` 读取（同 `SessionPhaseTracker`）。speaking 动画时长按 `display_text` 长度估算，播完回 idle（与 P0-3 不冲突）。
6. **占位披露（决策 #4）**：`AVATAR_RENDER_MODE = "placeholder(deferred)"`；`/diagnostics` 暴露 `avatar.render`；`index.html` 角落标"占位预览 / placeholder"。真实 3D 作为 Decision Rule 明确推迟缺口，接入时只替换 `ASSET_MANIFEST` + 渲染层，不动状态机。
7. **无静默降级硬红线（P0-5）**：`requestAiReply`/`sendText` 遇后端非 2xx → `avatar.applyError(...)` + chat 区系统提示；**绝不调用 `mockAiReply`**。本地 `mockAiReply` 仅保留给"后端完全离线（网络错误）"的独立演示场景（连接标签标注 `Local`，见 §5 #3）。
8. **横切层只包 orchestration**：阶段 5 后端改动落在 `dialogue.py`（补词表 + `avatar` 块）与 `server.py` 的 `/diagnostics` 常量读取；`providers/*`/`asr/*`/`tts/*` 实体方法**不修改**。

---

## 8. 任务列表（T1–T5，按实现顺序，覆盖 P0-1~P0-6 + P1）

> 分组原则：首个任务为共享基础层（本原型无构建/依赖步骤，故"基础设施"= 状态词表单一事实来源模块，一切依赖它）；每个任务 ≥3 个相关文件；依赖链 T1→T2→T3→{T4,T5} 最短；后端 `dialogue.py` 在 T1 一次补全，前端 `app.js` 在 T3 一次重构修复静默降级。

### T1 — 后端权威状态词表 + `avatar` 响应块（P0-1, P0-6 后端，决策 #5/#6）
- **源文件**：
  - `backend/services/avatar_state.py`【新，状态词表单一事实来源：`AVATAR_STATES`/`AVATAR_RENDER_MODE`/`build_avatar_state`/`map_error_to_avatar`】
  - `backend/services/dialogue.py`【改，新增 `_derive_avatar_state`（扩 `homecoming`）；`handle_session_message` 用其定 `avatar_state` 并同步 `build_device_commands`；`build_session_response` 加顶层 `avatar` 块】
  - `backend/server.py`【改，`build_diagnostics` 加 `avatar.render`（读 `AVATAR_RENDER_MODE`）】
  - `backend/tests/test_avatar_state.py`【新，单测词表/构造器/错误映射/渲染模式常量】
- **依赖**：无
- **优先级**：P0
- **验收点**：
  - `AVATAR_STATES` 含 9 态；`build_avatar_state` 返回 `{state,emotion,action,reason?}`；`map_error_to_avatar` 对 503/429/400/422/403 六类正确映射 `error`/`blocked` + 中性文案。
  - `/session/message` 成功响应含顶层 `avatar.state`（与 `reply.emotion`/`reply.action` 一致）；`HOME_RE` 命中 → `homecoming`；idle/sleeping 收输入 → `waking`；设备命令 `avatar_state` 同值（web/device 一致）。
  - `/diagnostics` 含 `avatar.render="placeholder(deferred)"`；`is_mock` 仍只来自 `provider_status`（回归 `test_provider_disclosure.py`）。

### T2 — 前端 `AvatarStateMachine` 核心 + 占位 manifest + 样式/动画（P0-1/P0-2/P0-3/P0-4 状态机，决策 #5）
- **源文件**：
  - `frontend/avatar.js`【新，`AvatarStateMachine`：消费 `avatar` 块、派生 `listening/thinking`、错误映射 `applyError`、idle/sleep 过渡、`render()` 更新 `#avatar`/`#caption`/`--glow`/`aria-live`】
  - `frontend/avatar-state.css`【新，9 态样式 + 8 个动画 keyframes + emotion 变量映射】
  - `frontend/asset-manifest.js`【新，`ASSET_MANIFEST` 占位插槽 + `resolveForState(state)`】
- **依赖**：T1（消费状态词表契约与 `map_error_to_avatar` 镜像）
- **优先级**：P0
- **验收点**：
  - `AvatarStateMachine` 仅消费后端 `avatar.{state,emotion,action}`，不发明状态名；`beginListening/beginThinking/applyServerAvatar/applyError/toIdle/toSleep` 状态转移正确。
  - `applyError` 映射 error/blocked + 中性文案，**不调用任何本地 mock**。
  - 9 态 CSS 类与动画齐备；emotion 通过 `--glow` 变量调色，不新增 DOM 结构；`asset_manifest` 形态可落地（真实 3D 接入不改动状态机）。

### T3 — 前端集成 + P0-5 修复静默降级 + 语音/打字拆分（P0-4, P0-5，决策 #1/#2/#3）
- **源文件**：
  - `index.html`【改，引 `frontend/avatar-state.css`/`frontend/asset-manifest.js`/`frontend/avatar.js`；`#avatar` 区加"占位预览 / placeholder"角标；新增"语音输入"切换按钮】
  - `app.js`【改，用 `AvatarStateMachine` 替换 `MockDeviceAdapter.mode` 自管；`sendText(inputMode)`：打字→`/session/message`，语音→`/asr/transcribe`→`/session/message`；**非 2xx 不再回退 `mockAiReply`，改 `avatar.applyError` + chat 系统提示**；按 `avatar` 块驱动 speaking 动画与回 idle】
  - `styles.css`【改，把 `.avatar.speaking/.sleeping/.error` 与张嘴动画迁移至 `avatar-state.css`，保留基础 `.avatar` 布局，删除重复状态类】
- **依赖**：T2
- **优先级**：P0
- **验收点**：
  - 后端非 2xx（构造 `503 circuit_open`/`provider_not_ready`、`429 rate_limited`/`budget_exceeded`、`400 content_safety_violation`、`422 clinical_boundary_violation`、`403 age_consent_required`）→ avatar 进入 `error`/`blocked` + 中性文案，**无本地 mock 假回复**（回归 `test_gates_invariant.py` 精神 + 前端单测）。
  - 语音路径可见 `listening`→`thinking`→`speaking`；打字路径 `thinking`→`speaking`，无 `listening`。`avatar.state=speaking` 始终如实渲染。
  - 页面 avatar 区可见"占位预览 / placeholder"；占位渲染完全由 `avatar` 数据驱动。

### T4 — 测试与回归 + 文档（P0 验收，决策 #2/#4 披露）
- **源文件**：
  - `backend/tests/test_api_session_avatar.py`【新，集成断言 `/session/message` 与 `/session/voice-message`(嵌套) 顶层 `avatar` 块、`homecoming`/`waking` 触发、`is_mock` 单一来源】
  - `frontend/tests/avatar-state.test.mjs`【新，Node `node:test`+`node:assert` 纯函数单测：`map_error_to_avatar`、状态转移、caption、不调用 mock 不变量】
  - `docs/API_PROTOCOL.md`【改，记录 `avatar` 块形状、`/diagnostics` 的 `avatar.render`、占位披露约定；阶段 4 协议不变】
- **依赖**：T1（后端 avatar 块）、T3（前端状态机）
- **优先级**：P0
- **验收点**：
  - `python -m unittest discover -s backend/tests` 全绿（含 T1/T4 新增 + 既有 `test_gates_invariant.py`/`test_provider_disclosure.py`/`test_api_diagnostics.py`/`test_api_policy.py` 不变量）。
  - `node --test frontend/tests/avatar-state.test.mjs` 全绿（零第三方依赖）。
  - `API_PROTOCOL.md` 与实现一致；无新增第三方依赖；无静默降级。

### T5 — P1 增强（错误原因 hint 后端化、emotion/action 矩阵补全、可访问性、可换肤）
- **源文件**：
  - `backend/services/avatar_state.py`【改，`build_avatar_error(error, kind, message)` 产出带友好 `reason` 的 `avatar` 块】
  - `backend/server.py`【改，错误响应（503/429/400/422/403）携带 `avatar` 块（P1-1，轻微放宽"只在 dialogue.py"约束，见 §5 #1）】
  - `frontend/avatar.js`【改，`emotion`/`action` 全矩阵映射（P1-2）+ `aria-live` 状态变更完整同步（P1-4）】
  - `frontend/asset-manifest.js`【改，支持 1–2 套占位配色/体型（P1-3），验证 manifest 替换渲染层不动状态机】
- **依赖**：T3
- **优先级**：P1
- **验收点**：
  - 错误响应 `avatar.reason` 由后端填更友好文案（如"额度用尽" vs "AI 暂不可用"），前端直接展示，减少硬编码分支（P1-1）。
  - 所有 `PersonaProfile` 允许的 emotion/action 组合映射到 CSS 视觉（P1-2）；状态变化同步 `aria-live`（P1-4）；`asset_manifest` 多套占位可换肤（P1-3）。

---

## 9. 任务依赖图（Mermaid graph）

```mermaid
graph TD
    T1[T1 后端状态词表+avatar响应块] --> T2[T2 前端AvatarStateMachine]
    T2 --> T3[T3 前端集成+P0-5修复]
    T1 --> T4[T4 测试与回归+文档]
    T3 --> T4
    T3 --> T5[T5 P1增强]
```

> 注：T4 同时依赖 T1（后端 `avatar` 块断言）与 T3（前端状态机单测）；T5 依赖 T3。所有任务均 ≥3 个相关文件，任务数 = 5（≤硬上限）。
