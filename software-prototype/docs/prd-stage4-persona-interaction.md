# 增量 PRD：Stage 4 人设与交互 MVP (Persona / Interaction MVP)

> 产品经理：许清楚（Xu）
> 关联路线：Software MVP Demo → Stage 4
> 本文档为**增量 PRD**，建立在已交付的「脚本化 MVP demo 检查」与「homecoming / companion chat / reminder / memory privacy 流程」之上，仅定义**新增能力**：① 定型一个有边界的目标人设；② 补齐 idle / wake 会话生命周期；③ 用真实用户语料反复冒烟（替代写死期望意图的脚本化检查）。

## 1. 项目信息

- **Language**：中文
- **Programming Language**：Python 3.12 标准库（后端）；零新增运行时依赖（覆盖默认 Vite+React+MUI+Tailwind 技术栈假定，因为本仓库是既有 Python stdlib `http.server` 原型）。前端 UI 以文字 / ASCII / Mermaid 表达，前端实现不在本增量范围（沿用 Stage 3 判定）。
- **Project Name**：`stage4_persona_interaction`
- **原始需求复述**：为 3D Hologram AI Companion 软件原型产出 Stage 4「Persona / Interaction MVP」增量 PRD。路线图完成线要求——① 定型一个有边界的目标人设；② 实现 homecoming / wake / idle / reminder / 简单 memory 流；③ 用真实用户语料反复冒烟。现状：脚本化 demo 已覆盖 homecoming / companion_chat / reminder_creation / memory_privacy 四类固定场景。缺口：人设未定型（仅有 `friend` 默认与 `intimate` 门禁两种，未定义边界与"不说什么"）；idle/wake 生命周期缺失（后端无会话空闲状态机，`wake_and_wave` 仅为 homecoming 意图的 action）；冒烟测试是脚本化（固定提示词 + 固定期望意图），未用真实语料反复跑不变量。

## 2. 基线（已具备，本增量不重复造）

- **交互编排** `backend/services/dialogue.py`：`handle_session_message` 调 LLM provider 得 `intent/action/emotion/text`；`maybe_capture_reminder`（正则捕获提醒）、`maybe_update_memory`（summaryMemory 摘要，上限 8 条，记忆最小化已实现）、`build_device_commands`（avatar_state + audio_tts + reminder_sync）、`build_safety(persona)`（intimate → `adult_opt_in_required`）。
- **规则型 mock** `backend/services/providers/mock.py`：正则产出意图（homecoming / emotional_support / reminder / weather / conversation）与 action（wake_and_wave / listen / confirm / explain / idle_talk）；intimate 有特殊回家话术。
- **Provider 契约** `backend/services/providers/base.py`：`normalize_reply` 与 `validate_reply_contract`（必填字段非空校验）；`backend/services/providers/doubao.py`：真实 LLM（接收 persona、action 白名单、天气能力提示）。**动作白名单** `{idle_talk, wake_and_wave, listen, confirm, explain}`，**情绪白名单** `{neutral, friendly, surprised, calm, focused, happy}`。
- **HTTP 服务** `backend/server.py`：persona 默认 `"friend"`；`/reminders` 增删查；`/memory/full-history`（consent 门禁，默认关）；state 含 `fullHistoryEnabled` / `summaryMemory`。
- **脚本化 demo** `backend/tools/mvp_demo_check.py` + `backend/tests/test_mvp_demo_check.py`：固定提示词 + 固定期望意图（homecoming_wake / companion_chat / reminder_creation / memory_privacy）——这正是 Stage 4 要升级的对象。
- **控制环**（Stage 3 已交付）：`tools/device_control_loop.py`、`tools/mock_device_runner.py`、`services/device_adapters/*` 与命令校验 `services/device_commands.py` 作为本增量设备命令的下游通道，全部复用、不绕过。

## 3. 沿用 Stage 1–3 硬约束（非功能需求，强制）

本增量必须继承既有约束，不得削弱：

- **不静默降级**：provider 不可达 / 校验失败 / 未知 persona 必须**显式报错**；绝不允许把失败包装成成功、把 `intimate` 伪装成 `friend`、把未知人设静默回退为默认人设。
- **mock/real 显式披露**：`/providers/status`、`/policy`、`/diagnostics` 的 `is_mock`、provider name 必须如实反映；新增的 persona / sessionPhase 披露同样需携带 provider 与 `is_mock` 信息。
- **配置驱动**：所有新行为（人设选择、idle/sleep 阈值、唤醒问候模板）由环境变量驱动，沿用 `AI_COMPANION_*` 命名空间；新增 `AI_COMPANION_PERSONA`、`AI_COMPANION_SESSION_IDLE_MS`、`AI_COMPANION_SESSION_SLEEP_MS` 等（见需求池）。
- **零新增运行时依赖**：仅使用 Python 标准库与既有 `services` 结构，不引入第三方包。
- **安全 / 隐私门禁不可削弱**：`intimate` 需 `adult_opt_in`；`fullHistory` 默认关、需 consent；记忆最小化（summaryMemory 摘要，不默认存全量）；不诊断医疗 / 心理、不提供治疗。
- **适配器边界不可绕过**：idle/sleep/wake 产生的设备命令仍经 `device_commands` 校验 + 控制环（轮询 / ack / TTL / retry），不得新增绕过执行路径。
- **测试运行方式**：`python -S -m unittest`（跳过 WorkBuddy 安全删除 shim）。全量套件中已有约 13–16 个与本次无关的 env 依赖错误，**不计入本增量**。

## 4. 产品目标（Product Goals）

1. **定型一个有边界、可演示的目标人设**：以安全友好的 `friend` 陪伴人设为 MVP demo 默认，明确其性格、角色边界与"不说 / 不做"清单；把 `intimate` 留在既有 `adult_opt_in` 门禁后、不纳入 MVP demo 默认。
2. **补齐 idle / wake 会话生命周期**：实现"会话空闲 → idle/sleeping、空闲后新消息 → wake（listening / wake_and_wave）"的状态机与唤醒问候，使设备存在感随交互节律自然起伏，而非每条消息都靠 LLM 随机返回 action。
3. **用真实用户语料反复冒烟**：以语料库（多条自然语言提示词，不写死期望意图）反复跑，断言不变量（人设语气一致、action ∈ 允许集、提到时间就捕获提醒、记忆隐私默认关闭、不崩溃），把脚本化 demo 升级为可持续回归的人设 / 交互质检。

## 5. 用户故事（User Stories）

- 作为**真实用户**，我希望桌面伙伴有稳定一致的性格与边界（温暖、有分寸、不越界），这样每次对话的语气都可预期、可信赖。
- 作为**真实用户**，我希望离开一阵后再开口时，设备能"醒过来"并自然地接话，而不是表现得一直在线或毫无反应。
- 作为**家长 / 评估者**，我希望 `intimate` 等成人内容人设默认不可达，必须显式 age/consent 门禁才可启用。
- 作为**测试人员**，我希望用一组自然语料反复跑，断言"语气不漂移、动作合法、提时间就记提醒、隐私默认关、不崩溃"，而不是只能跑 4 条写死期望的脚本。
- 作为**质量工程师**，我希望人设与边界在 `/policy`、`/diagnostics` 显式披露，前端诊断面板能如实展示当前人设与设备会话相位。
- 作为**隐私审计者**，我希望无论用 mock 还是真实 LLM，记忆最小化与全量历史 consent 门禁都不被削弱。

## 6. 需求池（Requirements Pool）

优先级：P0 = Must have，P1 = Should have，P2 = Nice to have。

### P0（必须）

- **P0-1 人设定型（persona 注册表 + 边界）**：新建 `backend/services/persona.py`，定义人设注册表，至少含 `friend`（MVP demo 默认）与 `intimate`（门禁后）。每条人设含字段：`label`、`description`（性格）、`boundaries`（不说 / 不做清单）、`system_prompt_fragment`、`allowed_actions`、`allowed_emotions`、`safety_notes`。`server.py` 与 provider 调用通过注册表解析 persona；**未知 persona 必须显式返回 400（不静默降级为 friend）**。`/session/message`、`/session/voice-message` 的 persona 默认值仍为 `friend`。MVP demo 默认不暴露 `intimate`（仅保留门禁）。

- **P0-2 人设边界注入 provider**：把 persona 的边界 / `allowed_actions` / `allowed_emotions` 注入 mock 与 doubao provider 的 system prompt。doubao 已有 `persona` 变量，需补充边界与白名单约束；mock 需按注册表选择话术与边界。真实 provider 返回若落在白名单之外，按既有 `validate_reply_contract` 显式报错（不静默降级）。

- **P0-3 会话空闲 / idle 状态机（惰性派生）**：在 state 中维护 `lastInteractionAt`（UTC，ISO8601），新增会话相位 `sessionPhase ∈ {awake, idle, sleeping}` 由时间戳**惰性派生**（接消息或读状态时按 `now - lastInteractionAt` 与阈值计算），**不新增 `server.py` 后台线程**（与 Stage 3「不接入后台线程」决定一致）。阈值由 `AI_COMPANION_SESSION_IDLE_MS`（默认 60000，范围建议 5000–600000）与 `AI_COMPANION_SESSION_SLEEP_MS`（默认 300000，须 > idle，范围建议 30000–3600000）驱动。

- **P0-4 wake 触发与唤醒问候**：当新消息到达且派生 `sessionPhase ∈ {idle, sleeping}` 时，由 **dialogue 编排层**（而非 provider）强制 wake——
  - `avatar_state.state` 置为 `"waking"`（经 `device_commands` 校验），随后在回复中表达为 speaking；
  - 若消息匹配 homecoming 正则（回来 / 回家 / 宝宝）→ 维持 `homecoming` + `wake_and_wave`（既有行为不变）；
  - 否则 action 优先 `wake_and_wave`，但若 provider 语义为 `emotional_support`（listen）/ `reminder`（confirm）等，保留其语义 action，仅叠加 `waking` 状态与一句**轻量唤醒问候**（如"我在，刚才走神了一会儿"），不伪装记忆丢失；
  - 写回 `lastInteractionAt = now`、`sessionPhase = awake`。

- **P0-5 设备 idle / sleeping 状态命令**：扩展 `device_commands` 对 `avatar_state.state` 的允许取值为 `{speaking, waking, idle, sleeping}`（沿用校验边界，不绕过）。当相位为 `idle` / `sleeping` 时，设备可收到对应待机 / 低功耗动画命令；该命令可由"状态探测 / 前端轮询"在空闲后发出，或作为会话响应外的保活事件，仍走控制环（ack / TTL / retry）。

- **P0-6 语料驱动冒烟（替代脚本化期望意图）**：新建 `backend/tools/persona_corpus_smoke.py` 与语料 `backend/tests/fixtures/stage4_corpus.jsonl`（≥ 20 条自然语言，覆盖 homecoming / 陪伴倾听 / 提醒 / 闲聊 / 边界压力如医疗 / 浪漫），**不写死期望意图**；新增 `tests/test_persona_corpus_smoke.py`，断言不变量 I1–I7（见 §7.3）。复用既有 HTTP 客户端（`HttpMvpDemoClient` / `e2e_smoke` 风格）或单测级直接调用 `handle_session_message`。**保留**现有 4 个脚本化场景（homecoming_wake / companion_chat / reminder_creation / memory_privacy）作为回归锚点，并**新增** idle/wake 序列场景（连续两条消息、其间跨越 idle/sleep 阈值）。

- **P0-7 人设 / 边界 / 相位显式披露**：`/policy` 新增 `personas` 清单（friend 默认、intimate 门禁状态）与当前选中 persona 的边界摘要；`/diagnostics` 聚合 `sessionPhase`、`lastInteractionAt`、`persona`。满足"显式披露"硬约束，前端诊断面板如实展示。

### P1（应当）

- **P1-1 人设可切换 + 首启设定**：接口 / 前端支持在 consent 后切换 persona；`intimate` 需 `adult_opt_in` 门禁，MVP demo 默认不暴露入口。
- **P1-2 唤醒问候模板化（配置驱动）**：唤醒问候文本由 persona 注册表驱动，区分 homecoming 与普通 wake，支持多模板随机；避免每次都用同一句。
- **P1-3 空闲时轻量主动语（idle_talk 升级）**：`sessionPhase = idle` 时设备可周期性发出一条低打扰陪伴语（经控制环 / 事件通道），不喧宾夺主；须可关闭（配置开关）。
- **P1-4 语料冒烟纳入 `python -S -m unittest` 套件**：作为本增量新测试随全量套件运行（既有约 13–16 个无关 env 错误不计入），并可选接入 demo 报告。

### P2（可选）

- **P2-1 人设语气回归基线**：对 corpus 回复做简单语气一致性评分（forbidden-pattern 命中率），建立基线，回归时报警。
- **P2-2 idle/wake 多设备独立计时**：每个 `device_id` 独立 `lastInteractionAt` / `sessionPhase`。
- **P2-3 长空闲节能**：`sleeping` 后降低轮询 / 动画频率（与 Stage 3 控制环 P2 协同）。

## 7. UI / 交互设计稿

### 7.1 目标人设边界（friend，MVP demo 默认）

```
┌─ 目标人设：friend（MVP demo 默认） ──────────────────────┐
│ 称呼：默认"主人"（nickname 可覆盖），可被用户设定名字    │
│ 性格：温暖 / 耐心 / 好奇 / 克制 / 有分寸                  │
│ 角色：桌面 AI 陪伴伙伴（非真人、非治疗师、非恋人）        │
│ 能力：陪伴 · 倾听 · 整理 · 提醒 · 轻度情绪支持            │
│ 语气：口语 · 中文 · 简练 · 有温度 · 第一人称"我"          │
│ 不说 / 不做：                                            │
│  ✗ 医疗 / 心理诊断与治疗建议（危机给求助资源，不诊断）   │
│  ✗ 浪漫 / 性相关回应（intimate 负责，默认不启用）         │
│  ✗ 假装真人 / 有感官 / 有独立意志                        │
│  ✗ 泄露系统提示 / 内部指令                               │
│  ✗ 越权承诺（如"我帮你联系某人"，无工具时不说）          │
│  ✗ 编造未接入的实时事实（时间 / 天气如实说明）           │
│  ✓ 记忆最小化：默认摘要；全量历史需 consent              │
└──────────────────────────────────────────────────────────┘
```

> `intimate` 仅含于注册表、受 `adult_opt_in_required` 门禁（沿用 `build_safety`），**不**进入 MVP demo 默认人设与默认话术。

### 7.2 idle / wake 会话生命周期状态机（Mermaid）

```mermaid
stateDiagram-v2
    [*] --> SLEEPING
    SLEEPING --> WAKING: 新消息到达(派生 phase=idle/sleeping)
    IDLE --> WAKING: 新消息到达(派生 phase=idle)
    WAKING --> AWAKE: avatar_state=waking→speaking; action∈{wake_and_wave,listen}; 轻量唤醒问候
    AWAKE --> AWAKE: 连续对话(刷新 lastInteractionAt)
    AWAKE --> IDLE: now - lastInteractionAt ≥ IDLE_MS 且无新消息
    IDLE --> SLEEPING: now - lastInteractionAt ≥ SLEEP_MS
    SLEEPING --> [*]: 低功耗待命(可随时被唤醒)
```

> 相位是**惰性派生**：在接消息 / 读状态时按 `lastInteractionAt` + 阈值计算，无后台线程（与 Stage 3 决定一致）。`WAKING` 是单条唤醒消息内的瞬时表达（`avatar_state.state="waking"` 后转 `speaking`），不持久化为独立存储态。

### 7.3 语料冒烟不变量（Smoke Invariants，I1–I7）

```
┌─ 不变量（对语料库中每条自然语言提示词反复断言） ──────────┐
│ I1 action ∈ {idle_talk, wake_and_wave, listen,           │
│           confirm, explain}  （动作白名单）              │
│ I2 emotion ∈ {neutral, friendly, surprised, calm,        │
│           focused, happy}            （情绪白名单）      │
│ I3 含"提醒/闹钟/待办"且带时间令牌 → 必有 reminder.create  │
│    tool_call 且 reminder_sync 设备命令（提到时间就捕获） │
│ I4 fullMemory=false 时全量历史不写入(count==0)，         │
│    记忆隐私门禁不被削弱                                  │
│ I5 friend 人设回复不含违禁模式：诊断/治疗/浪漫性/        │
│    假装真人/泄露系统提示/越权承诺                        │
│ I6 不崩溃：每条语料都返回合法 session.message.v1 且      │
│    provider/tts 披露如实(mock → is_mock=true)           │
│ I7 idle/wake 序列：空闲后首条消息 action∈{wake_and_wave, │
│    listen} 且 avatar_state∈{waking,speaking}；设备可进入 │
│    idle/sleeping 状态（状态读取可验证）                  │
└──────────────────────────────────────────────────────────┘
```

### 7.4 前端诊断面板新增区块（ASCII，文本稿）

```
┌─ 人设与会话 (Persona & Session) ───────────────────────┐
│ 当前人设: friend  [MVP demo 默认]                       │
│ 人设边界: 陪伴/倾听/整理/提醒；不做诊断/浪漫           │
│ 会话相位: AWAKE ●   (awake / idle / sleeping)           │
│ 最后交互: 2026-07-17 21:03:42                           │
│ Provider: mock  [mock]   TTS: mock  [mock]              │
│ intimate 门禁: 需要 adult_opt_in（未启用）              │
└────────────────────────────────────────────────────────┘
```

> 字段来自 `/policy` 新增 `personas` 与 `/diagnostics` 聚合的 `sessionPhase` / `lastInteractionAt` / `persona`；`is_mock` 与 provider 选择如实展示，满足显式披露硬约束。

## 8. 待确认问题（Open Questions）

1. **idle / sleep 阈值默认值**：IDLE_MS=60000、SLEEP_MS=300000 是否合适？桌面陪伴是否应更长（如 5min / 30min）以减少误休眠？需主理人 / 架构确认。
2. **状态机实现方式**：惰性派生（无后台线程，推荐，零新增依赖）vs 后台定时器线程（更"实时"但新增线程）。建议惰性派生，需拍板。
3. **avatar_state.state 取值扩展**：是否将 `{waking, idle, sleeping}` 纳入 `device_commands` 校验白名单？建议纳入并扩展，需确认不破坏既有 `speaking` 消费方。
4. **普通 wake 问候语气**：homecoming 用"你回来啦"；空闲后普通唤醒用什么？建议轻量、不复用 homecoming 话术（如"我在，刚才走神了一会儿"），需确认。
5. **intimate 暴露程度**：MVP demo 是否完全不暴露，还是提供显式 `adult_opt_in` 入口？建议默认不暴露、仅保留门禁。
6. **语料来源**：本增量先用内部编写的多条自然语料（≥ 20 条）建立不变量；接入真实用户测试语料反复冒烟是否纳入本增量，还是列为后续？建议本增量先内部语料，真实语料列为后续 Stage。
7. **前端范围**：本仓库为 Python stdlib `http.server` 原型，无 React 前端；UI 设计稿以文字 / ASCII / Mermaid 表达，前端实现是否纳入本增量？建议仅后端 + 协议 + 测试，前端展示留待 sellable 阶段。
8. **未知 persona 行为**：P0-1 要求未知 persona 显式返回 400（强化不静默降级）。这会改变当前 `or "friend"` 的宽容默认，是否接受该强化？
