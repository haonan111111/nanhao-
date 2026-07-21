# 增量 PRD：可售产品阶段 5 — Avatar 内容管线（Avatar Content Pipeline）

> 产品经理：许清楚（Xu / Alice）
> 团队：`software-sellable-p5-avatar`
> 关联路线：Sellable Product Finish Line → Stage 5（Character assets、motion states、idle animations、speech states、error states）
> 本文档为「可售产品」阶段 5 的**简单 PRD**（默认格式，不做竞品分析）。仅定义产品目标、用户故事、需求池（含验收标准）、UI/状态指示设计稿与待确认决策点；工程实现由后续架构文档分解。

---

## 1. 项目信息

| 项 | 值 |
| --- | --- |
| Language | 中文 |
| Programming Language（约束） | 后端：Python 3.12 标准库 `http.server`（零新增运行时依赖，沿用既有 `services` 结构）；前端：原生 JS（无框架，不引入 React） |
| Project Name | `sellable5_avatar` |
| 原始需求 | 为 3D Hologram AI Companion「可售产品」阶段 5 产出 PRD：定义 Avatar 内容管线——角色资产、动作状态、待机动画、说话状态、错误状态。纯软件原型无真实 3D 引擎，avatar 落地为「前端原生 JS 驱动的视觉状态机 + 占位资产（SVG/Canvas/CSS 动画）」；后端只需暴露驱动状态所需的事件/字段，且必须复用阶段 4 的 provider 状态（is_mock / not_ready / circuit_open），错误状态如实反映，不美化、不静默降级。 |
| 软件原型位置 | `F:\New project\software-prototype\`（`backend/` Python 标准库 `http.server`，前端 `index.html`/`app.js`/`styles.css` 原生 JS，mock/real 显式披露） |
| 本阶段前端范围 | 不引入 React；在既有 `#avatar` DOM 结构与 `styles.css` 基础上扩展状态类与占位动画；状态机消费后端权威 `avatar` 字段，不自行发明状态词表。 |

### 1.1 范围说明（关键决策背景，务必已知）

> **按路线图 Stage 5 字面范围**：Avatar content pipeline = 角色资产、动作状态、待机动画、说话状态、错误状态。

- 本原型是**零新增第三方依赖的 Python stdlib 软件原型**。当前**没有任何真实 3D 引擎 / 全息渲染运行时**——这是 Phase 5 必须承认的硬缺口。
- 按路线图 **Decision Rule（决策规则）：不得静默降级**。缺失的 3D 引擎 / 资产工具链 / 渲染运行时影响产品呈现（属"可靠性/安全"中的"可交付性"）时，必须**停下来、显式记录缺口、明确推迟**，绝不把 CSS 占位假装成真实全息。
- 因此阶段 5 要交付的是**软件可落地的 Avatar 内容管线**：一套由后端权威状态驱动、前端原生 JS 渲染的**视觉状态机** + **占位资产（SVG/CSS 动画）**，覆盖路线 5 项；并诚实反映阶段 4 的 provider 状态（is_mock / not_ready / circuit_open 等），错误状态如实呈现。
- 与阶段 4（`provider_request_failed`/`circuit_open`/`rate_limited`/`budget_exceeded`）和阶段 1/3（临床/年龄/同意门禁）的处理方式**完全一致**：把能在软件原型里真正落地的状态机做扎实，真实 3D 渲染显式推迟、不蒙混。

### 1.2 评审基线（本 PRD 建立在以下真实代码现状上）

> 已读完：`docs/PRODUCT_ROADMAP.md`、`docs/prd-sellable4-ai-service.md`、`docs/architecture-sellable4-ai-service.md`、`backend/server.py`、`backend/services/dialogue.py`、`index.html`、`app.js`、`styles.css`。

| 维度 | 现状（已实现） | 阶段 5 缺口（本阶段须补） |
| --- | --- | --- |
| 后端状态词表 | `dialogue.py` 已通过 `build_device_commands` 发出 `avatar_state` 设备命令，含 `state`/`emotion`/`action`；仅产出 `speaking` 与 `waking` 两种 `state`。 | 缺完整的状态词表（idle/listening/thinking/blocked/error/sleeping/homecoming 等）；`/session/*` 响应未直接暴露供前端消费的 `avatar` 权威块。 |
| 前端 avatar 渲染 | `app.js` 有 `#avatar` 元素 + `avatarClassForMode`（sleeping/speaking/error/空→idle）+ 文案 `captionForMode`；`styles.css` 有 `.avatar.speaking/.sleeping/.error` 与张嘴动画。 | 缺 idle 呼吸 / listening / thinking / blocked / waking-homecoming 的视觉与状态类；`MockDeviceAdapter` 自管 mode，未消费后端权威状态。 |
| **前端错误诚实度** | ⚠️ `requestAiReply` 在后端返回非 2xx 时 **`state.backendOnline=false` 并回退本地 `mockAiReply`**，把内容安全/限流/熔断/不可用等**全部静默伪装成正常对话**。 | **违反 Decision Rule**，必须修正：后端错误/拦截须在前端如实呈现为 `error`/`blocked` 状态 + 明确文案，绝不静默回退本地 mock。 |
| 状态机权威来源 | 前端 `MockDeviceAdapter` 自管 mode；后端 `avatar_state` 命令仅供"真实设备通道"使用，web avatar 未复用。 | 须统一：web avatar 与 device 通道复用**同一套 state/emotion/action 词表**作为单一事实来源，前端只渲染、不新造状态名。 |
| 阶段 4 衔接 | `provider_status.build_provider_status()` 为 `is_mock` 单一来源；`/session/*` 已返回 `503 provider_not_ready`/`503 circuit_open`/`429 rate_limited`/`429 budget_exceeded`/`400 content_safety_violation`/`422 clinical_boundary_violation`/`403 age_consent_required`，均带 `error`/`kind`/`message`。 | 本阶段 avatar 错误/拦截状态须**直接映射**这些既有错误码，不新增错误码语义。 |

### 1.3 贯穿全产品的硬约束（本阶段不得削弱，继承自阶段 1 + 3 + 4 + 全局）

- **无静默降级**：provider 不可用 / 熔断 / 限流 / 预算超限 / 内容安全命中 / 年龄边界 / 临床边界，**前端 avatar 必须如实呈现为 error/blocked 状态 + 明确文案**，绝不回退本地 mock 假装正常。
- **mock/real 显式披露**：avatar 不声称"真实 3D 全息"；占位资产须标注为占位（如 UI 角落"占位预览 / placeholder"字样或开发者可见标记），真实渲染作为待补缺口记录。
- **配置驱动 / 零新增依赖**：仅 Python 3.12 标准库 + 原生 JS；不引入 React / 动画库 / 3D 库。
- **复用权威来源**：avatar 状态词表复用后端 `avatar_state`（state/emotion/action）；`is_mock` 仍只来自 `provider_status.py`；错误映射复用阶段 4 错误码。
- **不绕 provider 边界**：后端阶段 5 改动只在 orchestration 层（`dialogue.py`）补全状态词表与 `avatar` 响应字段，**不污染** `providers/*`/`asr/*`/`tts/*` 纯接口。
- **记忆最小化**：avatar 状态机不持久化对话明文；仅消费已存在的 state/emotion/action 与错误 `kind`。

---

## 2. 产品目标（Product Goals）

**一句话**：在零依赖软件原型中建立由后端权威状态驱动的 Avatar 内容管线——用占位资产（SVG/CSS 动画）覆盖角色资产、动作状态、待机动画、说话状态、错误状态五条路线，并诚实反映阶段 4 的 provider 状态，绝不静默降级或美化错误。

1. **把"Avatar 状态机"沉淀为可售产品的可复用接缝**：定义一套由后端 `avatar_state` 权威驱动、前端原生 JS 渲染的视觉状态机，覆盖 idle / listening / thinking / speaking / waking / homecoming / sleeping / error / blocked 全状态，web 与 device 通道复用同一词表。
2. **用占位资产落实路线 5 项（角色资产 / 动作状态 / 待机动画 / 说话状态 / 错误状态）**：纯 CSS/SVG 占位，明确标注 placeholder，真实 3D 渲染作为待补缺口记录（Decision Rule 合规）。
3. **让错误/拦截状态诚实可见**：复用阶段 4 错误码（provider_not_ready / circuit_open / rate_limited / budget_exceeded / content_safety_violation / clinical_boundary_violation / age_consent_required），前端如实呈现为 error/blocked 视觉 + 中性但明确的文案，**修复现有 `requestAiReply` 的静默回退**。
4. **复用阶段 4 provider 状态做"降级可视化"**：avatar 在 provider 不可用/熔断/限流时进入 `error/downgraded` 状态并暴露原因 hint，技术细节仍只在 `/diagnostics` 全量披露，普通用户不被误导为"正常"。
5. **定义轻量资产清单（asset manifest）接口**：为未来真实 3D 引擎预留 `id/type/placeholder/state-variants` 插槽，使真实渲染接入时只替换 manifest 与渲染层、不动状态机。

---

## 3. 前后端边界建议（关键，本 PRD 拍板建议）

> 用户要求"明确建议的前后端边界"。以下为**推荐边界**，供架构文档落地；不自行卡住。

### 3.1 后端职责（最小改动，不改变同步模型）

- **补全状态词表**：在 `dialogue.py` 把 `avatar_state` 的 `state` 取值从 `{speaking, waking}` 扩展为完整词表（见 §4 权威词表）。具体：
  - 语音链路（`/session/voice-message`）按真实管线顺序可自然区分：**listening**（ASR 转录中，可在 `handle_asr_transcribe` 阶段标记）→ **thinking**（LLM 生成中）→ **speaking**（TTS 产出）；但在同步单请求下，后端可在响应里直接给出**最终态** `speaking`（或回家时的 `homecoming`/`waking`），无需后端实时推送中间态（见 3.2）。
  - 错误/拦截：复用阶段 4 既有非 2xx；不新增错误码。
- **暴露权威 `avatar` 块**：`/session/message` 与 `/session/voice-message` 的响应应携带一个**顶层 `avatar` 字段** `{ state, emotion, action, reason? }`，其 `state/emotion/action` 与既有 `avatar_state` 设备命令同源同值（单一事实来源），`reason` 在 error/blocked 时填人类可读原因。前端消费此块，不再依赖 `MockDeviceAdapter` 自管 mode。
- **不引入 SSE / 不引入轮询**：Phase 5 保持后端同步、stdlib-only。中间态 listening/thinking 由前端按请求生命周期推导（3.2）；实时事件流（SSE）留作 P2 供真实 provider 接入。
- **Decision Rule 合规**：代码注释与 `/diagnostics` 显式记录"真实 3D 渲染 = deferred"缺口；占位资产标注 placeholder。

### 3.2 前端职责（原生 JS 状态机，修复静默降级）

- **实现 `AvatarStateMachine`**（替代/包裹 `MockDeviceAdapter` 的 mode 自管）：
  - 单一事实来源 = 后端响应 `avatar` 块（speaking/waking/homecoming 等终态）。
  - **派生中间态**（请求生命周期，无需后端推送）：
    - 语音输入：发往 `/asr/transcribe` 前 → `listening`；ASR 成功、发往 `/session/message` → `thinking`；**推荐把语音流拆分为两次调用**使 listening/thinking 真实（见待确认 Q1）。
    - 打字输入：无真实 ASR，`listening` 折叠为极短/跳过，直接进入 `thinking`。
  - 收到回复 → 以 `avatar.state` 为终态渲染（`speaking` 带动画；`waking`/`homecoming` 带动画）。
  - idle 阈值 / sleep 阈值复用阶段 4 `SessionPhaseTracker`（`AI_COMPANION_SESSION_IDLE_MS` / `SLEEP_MS`）：speaking 结束后无新输入 → `idle`（呼吸）；超过 sleep 阈值 → `sleeping`。
- **修复静默降级（硬要求）**：`requestAiReply` 遇后端非 2xx 时**不再回退本地 `mockAiReply`**，而是：
  - 映射错误码 → `error`（provider_not_ready / circuit_open / rate_limited / budget_exceeded / provider_request_failed）或 `blocked`（content_safety_violation / clinical_boundary_violation / age_consent_required）；
  - 在 `#caption` 显示中性但明确的文案（如"服务降级：AI 暂不可用，请稍后" / "这条内容我需要先确认一下边界"）；
  - `state.backendOnline` 仍可标记离线，但**不再用本地 mock 生成假装正常的对话**。
- **渲染占位资产**：每个状态一套 CSS/SVG 占位视觉（见 §6），`emotion` 调色、`action` 调微动作（wake_and_wave / listen / confirm / idle_talk）。

---

## 4. 权威状态词表（Avatar State Vocabulary，单一事实来源）

> 后端 `avatar_state` 与前端状态机共用同一套词表；前端不新造状态名。

| state | 含义 | 触发来源 | 占位视觉（CSS/SVG） |
| --- | --- | --- | --- |
| `idle` | 待机 | 无输入且未超 idle 阈值 | 角色舱内轻微呼吸动画 |
| `listening` | 听写中（ASR 活跃） | 语音输入 ASR 进行中（前端派生） | 头部环绕声波/脉冲环 |
| `thinking` | 思考中（LLM 生成） | LLM 生成进行中（前端派生） | 头部柔光脉动 / 思考点 |
| `speaking` | 说话中（TTS 输出） | 后端 `avatar.state=speaking` | 张嘴 + 口型动画（按回复时长） |
| `waking` | 唤醒过渡 | 后端 `avatar.state=waking`（idle/sleeping→awake） | 上升 + 抬手 |
| `homecoming` | 回家（特殊唤醒） | 命中回家钩子或后端显式标记 | 上升 + 挥手 + 回家文案 |
| `sleeping` | 休眠 | 超 sleep 阈值 | 低透明度 / 下沉（低功耗待机） |
| `error` | 错误/降级 | 后端 `503/429`（provider/circuit/rate/budget） | 红色故障/glitch + 原因 hint |
| `blocked` | 边界拦截 | 后端 `400/422/403`（content_safety/clinical/age） | 盾牌/锁图标 + 中性提示 |

`emotion`（surprised/calm/focused/neutral/friendly…）与 `action`（wake_and_wave/listen/confirm/idle_talk…）沿用 `dialogue.py` 既有字段，仅做渲染映射，不新增语义。

---

## 5. 用户故事（User Stories）

- **作为终端用户**，我希望 avatar 在待机时轻轻呼吸、说话时嘴巴会动、听我说话时有"正在听"的视觉，这样它像一个有存在感的陪伴者，而不是一块死屏。
- **作为终端用户**，我希望我说话时 avatar 显示"听写中/思考中"的过渡，而不是干等或假装瞬间完成，这样我理解它的工作节奏。
- **作为终端用户**，当 AI 服务不可用 / 被限流 / 熔断时，我希望 avatar 诚实显示"服务降级"而非假装正常聊天，这样我不会误以为它在认真回应。
- **作为终端用户**，当我触发内容安全或年龄/临床边界时，我希望 avatar 用温和、中性的方式告诉我"这条我先不接"，而不是崩溃或偷偷放行，这样边界可见且不吓人。
- **作为终端用户**，我回家或唤醒设备时，希望 avatar 有"醒来/回家"的可爱过渡与文案，这样陪伴感成立。
- **作为前端工程师**，我希望后端在 `/session/*` 响应里直接给我权威 `avatar` 块（state/emotion/action），这样我不必重新实现一套状态判定，web 与 device 通道保持一致。
- **作为产品/合规**，我希望 avatar 占位资产标注"placeholder"、真实 3D 渲染作为明确缺口记录，这样对外演示不被误认为已具备真实全息能力（Decision Rule 合规）。
- **作为后端工程师**，我希望阶段 5 只在 `dialogue.py` 补全状态词表与 `avatar` 响应字段、不污染 provider 接口，这样阶段 4 的可靠底座不被削弱。

---

## 6. UI / 状态指示设计稿（字段与视觉要点，不生成画图文件）

### 6.1 前端 Avatar 区布局（ASCII，基于既有 `#avatar` 结构扩展）

```
┌─────────────────────────────────────────────┐
│ Device Simulator · 设备显示区   [badge: idle] │
│ ┌─────────────────────────────────────────┐ │
│ │            (glass 全息舱玻璃框)          │ │
│ │                                          │ │
│ │         ┌─── Avatar 占位体 ───┐          │ │
│ │         │   ◖head◗            │          │ │
│ │         │   •    •  (eyes)    │          │ │
│ │         │     ‿‿   (mouth)    │          │ │
│ │         │   ░ body ░          │          │ │
│ │         └─────────────────────┘          │ │
│ │   ‹状态指示› idle · 呼吸动画 · emo=friendly│ │
│ │   [声波环/思考点/glitch 依 state 叠加]    │ │
│ │  ┌─────────────────────────────────────┐ │ │
│ │  │ caption: 待机中：角色在舱内保持呼吸   │ │ │
│ │  └─────────────────────────────────────┘ │ │
│ │  placeholder 标记（开发者/角落可见）      │ │
│ └─────────────────────────────────────────┘ │
│ [开机] [唤醒] [休眠] [模拟异常]              │
└─────────────────────────────────────────────┘
```

### 6.2 状态机（Mermaid，产品行为，非代码）

```mermaid
stateDiagram-v2
    [*] --> offline: 未连接
    offline --> sleeping: 开机/连接
    sleeping --> idle: 唤醒(wake)
    idle --> listening: 收到语音输入
    idle --> thinking: 收到打字输入
    listening --> thinking: ASR 完成
    thinking --> speaking: 后端 avatar.state=speaking
    thinking --> waking: idle/sleeping 收到输入(dialogue)
    thinking --> homecoming: 命中回家钩子
    thinking --> error: 503/429 (provider/circuit/rate/budget)
    thinking --> blocked: 400/422/403 (safety/clinical/age)
    speaking --> idle: 回复播完且无新输入
    speaking --> thinking: 连续对话
    waking --> speaking: 唤醒后首轮
    homecoming --> speaking: 回家后首轮
    idle --> sleeping: 超 sleep 阈值
    error --> idle: 后端恢复/重试成功
    blocked --> idle: 用户换话题/边界解除
    sleeping --> idle: 唤醒
```

### 6.3 各状态占位视觉规格（CSS/SVG，不引入动画库）

| state | 视觉 | 动画（CSS keyframes，原生） |
| --- | --- | --- |
| idle | 角色常显，低饱和青色 | `breathe`：body 轻微 scaleY 1.0↔1.03，3.5s 循环 |
| listening | 头部周围 2–3 圈声波环 | `pulse-ring`：opacity+scale 向外扩散循环 |
| thinking | 头部柔光 + 三点呼吸 | `think-pulse`：glow 明暗循环 |
| speaking | 张嘴（复用 `.speaking .mouth`）+ 口型 | `lip-sync`：mouth height 按回复时长循环；时长由前端按 `display_text` 长度估算 |
| waking | 上升 + 抬手 | `rise`：translateY + 透明度过渡 240ms |
| homecoming | 上升 + 挥手 + 回家文案 | `rise` + `wave`（手部旋转） |
| sleeping | 低透明度 + 下沉 | 复用 `.avatar.sleeping`；停止呼吸 |
| error | 红色故障光（复用 `.avatar.error` 红 shadow）+ glitch | `glitch`：轻微位移抖动；caption 显示原因 hint |
| blocked | 盾牌/锁 SVG 叠加 | `shield-pulse`：柔光呼吸；caption 中性提示 |

- **emotion 映射**：`friendly`→青、`calm`→柔蓝、`focused`→琥珀、`surprised`→紫、`neutral`→灰白；仅调整 `--glow` 变量，不新增结构。
- **action 映射**：`wake_and_wave`→挥手微动、`listen`→前倾、`confirm`→点头、`idle_talk`→轻微左右摇摆；均由 CSS transform 实现。

### 6.4 后端应暴露的字段（最小增量）

| 字段 | 位置 | 说明 |
| --- | --- | --- |
| `avatar.state` / `avatar.emotion` / `avatar.action` | `/session/message`、`/session/voice-message` 顶层 | 权威终态，与 `avatar_state` 设备命令同源 |
| `avatar.reason` | 上述响应（仅 error/blocked 终态或错误响应体） | 人类可读原因（如"AI 服务暂不可用"），技术细节仍在 `/diagnostics` |
| `error` / `kind` / `message` | 既有非 2xx 错误体（阶段 4） | 前端据此映射 `error`/`blocked` 状态，不新增错误码 |

---

## 7. 需求池（Requirements Pool）

优先级：P0 = 可售必备/硬合规线；P1 = 强推荐；P2 = 后续。每条含**验收标准（AC）**。

### P0（必须，覆盖路线 5 项）

- **P0-1 权威状态词表 + 后端 `avatar` 响应块（动作状态 / 说话状态）**
  - 在 `dialogue.py` 将 `avatar_state` 的 `state` 扩展为完整词表（idle/listening/thinking/speaking/waking/homecoming/sleeping/error/blocked）；`/session/message` 与 `/session/voice-message` 响应顶层新增 `avatar:{state,emotion,action,reason?}`，与既有 `avatar_state` 设备命令同源同值（单一事实来源）。不污染 `providers/*`/`asr/*`/`tts/*`。
  - AC1：`GET /session/message` 成功响应含 `avatar.state`（如 `speaking`/`waking`），值与返回 `reply.action`/`reply.emotion` 一致；`avatar_state` 设备命令仍同值（回归 `test_api_session*`）。
  - AC2：回家钩子（"回来/回家/宝宝"）命中时 `avatar.state ∈ {waking, homecoming}`，且 web 与 device 通道取值一致。
  - AC3：`is_mock` / provider 选择仍只来自 `provider_status.py`；阶段 5 不引入第二来源（回归 `test_provider_disclosure.py`）。

- **P0-2 角色资产（Character assets）占位 + manifest 插槽**
  - 在 `index.html` `#avatar` 基础上定义占位角色资产结构（head/eyes/mouth/body 已是 SVG/DOM 占位）；在代码注释或 `runtime-data` 预留轻量 `asset_manifest`（id/type/placeholder/state-variants），真实 3D 引擎接入时只替换 manifest 与渲染层。占位须标注"placeholder/占位预览"。
  - AC1：页面在 avatar 区可见"占位预览 / placeholder"标记（角落或开发者可见），演示时不被误认为真实全息。
  - AC2：avatar 渲染完全由 `avatar.state/emotion/action` 数据驱动，不写死某状态的特有 DOM；新增状态无需改结构，只加 CSS。
  - AC3：`asset_manifest` 形态在架构文档可落地，真实 3D 接入不改动状态机（Decision Rule 缺口已记录）。

- **P0-3 待机动画 + 休眠（idle animations）**
  - 前端实现 `idle` 呼吸动画与 `sleeping` 低功耗待机；idle/sleep 阈值复用阶段 4 `SessionPhaseTracker`（`AI_COMPANION_SESSION_IDLE_MS` / `SLEEP_MS`）。speaking 结束后无新输入 → idle；超 sleep 阈值 → sleeping。
  - AC1：speaking 播完后无输入，avatar 在 idle 阈值内进入 `idle`（呼吸动画），不卡在 speaking。
  - AC2：超过 sleep 阈值自动进入 `sleeping`（复用 `/diagnostics` session 相位口径，不自造阈值）。
  - AC3：`wake`/`boot` 按钮仍能把 sleeping→idle/awake，行为与阶段 4 一致。

- **P0-4 说话状态 + 听写中/思考中（speech states / listening / thinking）**
  - `speaking` 渲染张嘴 + 按回复时长口型动画；语音流拆分为 `/asr/transcribe`（listening）→ `/session/message`（thinking）或前端按请求生命周期派生 listening/thinking（见 Q1）；打字输入折叠 listening 直接进入 thinking。状态机以后端 `avatar.state` 为终态权威。
  - AC1：语音输入时前端可见 `listening` 视觉（ASR 进行），收到 LLM 回复前可见 `thinking` 视觉，收到回复后转 `speaking`（张嘴）。
  - AC2：`speaking` 口型动画时长由 `avatar`/回复文本长度估算，播完回到 idle（不与 P0-3 冲突）。
  - AC3：`avatar.state=speaking` 始终被前端如实渲染为说话态，不因为本地兜底而跳过。

- **P0-5 错误/降级状态诚实呈现（error states，修复静默降级）**
  - 修改 `app.js` `requestAiReply`：**遇后端非 2xx 不再回退本地 `mockAiReply`**，而是按错误码映射 `error`/`blocked` 状态 + `#caption` 中性明确文案；`state.backendOnline` 可标记离线，但不生成假装正常的对话。复用阶段 4 错误码（503 provider_not_ready/circuit_open/provider_request_failed、429 rate_limited/budget_exceeded、400 content_safety_violation、422 clinical_boundary_violation、403 age_consent_required）。
  - AC1：构造 `503 circuit_open` / `provider_not_ready` → avatar 进入 `error` 态 + caption 显示"服务降级：AI 暂不可用"，**且无本地 mock 假回复**（回归 `test_gates_invariant.py` 精神 + 新增前端回归）。
  - AC2：构造 `429 rate_limited` / `budget_exceeded` → avatar `error` 态 + 中性文案（如"请求太频繁/额度用尽，请稍后再试"）。
  - AC3：构造 `400 content_safety_violation` / `422 clinical_boundary_violation` / `403 age_consent_required` → avatar `blocked` 态 + 温和中性提示，不崩溃、不静默放行。
  - AC4：技术细节（provider 名/错误码）不在 avatar 主区喧宾夺主，仅在 `/diagnostics` 全量披露（普通用户不被吓到但也不被误导）。

- **P0-6 唤醒 / 回家状态（waking / homecoming）**
  - 后端 `avatar.state=waking`（idle/sleeping 收到输入）与 `homecoming`（回家钩子）驱动前端上升/挥手/回家文案动画；前端不自行猜测唤醒，以后端 `avatar` 块为权威。
  - AC1：sleeping/idle 状态下收到输入 → 前端先渲染 `waking`（上升）再转 `speaking`；回家钩子 → `homecoming`（挥手 + 回家文案）。
  - AC2：waking/homecoming 视觉与既有 `wake_greeting` 文案一致，不与对话内容脱节。

### P1（应当）

- **P1-1 错误原因 hint 细化**：`avatar.reason` 由后端在 error/blocked 响应体填充更友好文案（如区分"AI 服务不可用"vs"额度用尽"），前端直接展示，减少硬编码分支。
- **P1-2 emotion/action 视觉矩阵补全**：把所有 `PersonaProfile` 允许的 emotion/action 组合映射到 CSS 视觉（已落 `wake_and_wave/listen/confirm/idle_talk`，补全其余）。
- **P1-3 占位资产可换肤**：通过 `asset_manifest` 支持 1–2 套占位配色/体型，验证 manifest 替换渲染层不动状态机（为真实 3D 预热）。
- **P1-4 可访问性**：avatar 状态变化同步到 `aria-live` 文案（现有 `#caption` 已 `aria-live="polite"`），状态变更对屏幕阅读器可见。

### P2（后续）

- **P2-1 轻量事件流（SSE / 轮询）**：真实 provider 接入后，由后端在管线各阶段实时推送 listening/thinking/speaking，替代前端派生（stdio http.server 可支持 `text/event-stream`）。
- **P2-2 真实 3D 全息渲染**：替换占位资产为真实 3D 引擎/资产管线（需运行时/SDK），作为 Decision Rule 明确推迟的缺口。
- **P2-3 口型与真实 TTS 对齐**：真实 TTS 返回音频时长/音素时，speaking 动画与音频精确对齐（当前按文本长度估算）。
- **P2-4 多角色资产**：支持用户切换 avatar 角色（manifest 多条目）。

---

## 8. 待确认问题（Open Questions）

> 下列决策点需主理人拍板；每条给选项 + **推荐（★）**。不要自行卡住。

1. **中间态 listening/thinking 的驱动方式（前端派生 vs 后端事件流）**
   - (a) ★ **Phase 5 前端派生 + 语音流拆分为 `/asr/transcribe`→`/session/message`**：listening 在 ASR 调用期间显示、thinking 在 LLM 调用期间显示，speaking 以后端 `avatar.state` 终态为准；后端保持同步、不引入 SSE。真实 provider 接入后再上 SSE（P2-1）。
   - (b) 后端引入 SSE 实时推送 listening/thinking/speaking：最真实，但 Phase 5 引入流式基础设施，超出"最小改动"且增加 stdlib 复杂度。
   - (c) 纯前端定时器近似（不拆分调用）：实现最简单，但 listening/thinking 时长失真、不诚实。
   - **推荐 (a)**：诚实且最小改动，与"零依赖/同步后端"一致。

2. **错误/降级状态在 avatar 上的诚实度边界（显示多少技术细节）**
   - (a) ★ **中性明确文案 + 原因 hint**：avatar 主区只显示"服务降级：AI 暂不可用 / 额度用尽 / 这条我先不接"等中性文案；provider 名、错误码、缺失配置等技术细节只在 `/diagnostics` 全量披露。普通用户不被吓到、也不被误导为正常。
   - (b) 主区直接显示错误码与 provider 名（如 `circuit_open @ doubao`）：最透明但易吓到普通用户。
   - (c) 仅用图标不配文案：太隐晦，用户不知道发生了什么。
   - **推荐 (a)**：平衡"诚实不美化"与"用户友好"，技术细节仍可追溯。

3. **打字输入是否展示 listening 态**
   - (a) ★ **不展示 / 极短折叠**：打字无真实 ASR，listening 直接跳过或仅闪现 <150ms，进入 thinking；只有语音模式（`/asr/transcribe`）才显示完整 listening。
   - (b) 打字也强制显示 listening：与"无真实 ASR"事实不符，易误导。
   - **推荐 (a)**：状态须与事实一致（无静默美化）。

4. **占位资产的"真实 3D 缺口"如何披露**
   - (a) ★ **UI 角落标注"占位预览 / placeholder" + `/diagnostics` 记录 `avatar_render=placeholder(deferred)`**：演示时不被误认为真实全息；真实 3D 作为 Decision Rule 明确推迟缺口。
   - (b) 不加任何标注：演示易被误认为已具备真实全息，违反 Decision Rule。
   - (c) 弹出"此为占位"弹窗每次启动：干扰演示。
   - **推荐 (a)**：低调但明确，合规且不打扰。

5. **web avatar 与 device 通道的状态词表是否统一**
   - (a) ★ **统一**：web avatar 直接消费后端 `avatar_state` 同套 state/emotion/action 词表，前端只渲染、不新造状态名；单一事实来源。
   - (b) web 自定一套状态名：会造成 web 与真实设备通道不一致，未来对齐成本高。
   - **推荐 (a)**：一致性 + 单一事实来源，契合阶段 4 设计。

6. **唤醒/回家动画的触发权**
   - (a) ★ **后端权威驱动**：`waking`/`homecoming` 由 `dialogue.py` 返回的 `avatar.state` 决定（已实现 waking；homecoming 由回家钩子或显式标记），前端不自行猜测相位，避免与 device 通道分歧。
   - (b) 前端按 idle/sleeping 相位自行决定唤醒动画：可能与后端语义脱节（如后端已判定 awake）。
   - **推荐 (a)**：与 P0-1/P0-6 一致，状态机权威在后端。

---

## 9. 验收总览（Definition of Done，本阶段）

- [ ] 权威状态词表落地：`dialogue.py` 的 `avatar_state` 扩展为完整词表；`/session/*` 响应含顶层 `avatar:{state,emotion,action,reason?}`，与设备命令同源；web 与 device 通道一致（回归 `test_api_session*`、`test_provider_disclosure.py`）。
- [ ] 角色资产占位落地：`#avatar` 占位结构 + `asset_manifest` 插槽；页面标注 placeholder；渲染由数据驱动、不写死状态 DOM。
- [ ] 待机/休眠动画落地：idle 呼吸 + sleeping 低功耗；阈值复用 `SessionPhaseTracker`，不自造。
- [ ] 说话/听写/思考态落地：speaking 口型动画；listening/thinking 由请求生命周期（推荐拆分语音调用）诚实呈现；终态以后端 `avatar.state` 为准。
- [ ] **错误/降级诚实化（关键）**：`requestAiReply` 不再静默回退本地 mock；阶段 4 错误码映射为 `error`/`blocked` 视觉 + 中性明确文案（新增前端回归覆盖 503/429/400/422/403）。
- [ ] 唤醒/回家态落地：由后端 `avatar.state` 驱动 waking/homecoming 动画 + 文案，前端不自行猜测。
- [ ] 硬约束（无降级 / mock 如实 / 零依赖 / 复用权威来源 / 不绕 provider 边界 / 记忆最小化 / 不削弱阶段 1/3/4 门禁）未被削弱；真实 3D 渲染作为 Decision Rule 明确推迟缺口记录。
- [ ] 阶段 4 provider 状态（is_mock / not_ready / circuit_open）在 avatar 错误/降级态如实反映，不美化。
