# 增量 PRD：可售产品阶段 4 — AI 服务架构（AI Service Architecture）

> 产品经理：许清楚（Xu / Alice）
> 团队：`software-sellable-p4-ai-service`
> 关联路线：Sellable Product Finish Line → Stage 4（LLM、ASR、TTS、content safety、rate limits、retry、observability、cost control）
> 本文档为「可售产品」阶段 4 的权威 PRD。**默认简单 PRD 格式**：不写实现代码、不做架构设计，仅定义产品目标、用户故事、需求池（含验收标准）、UI/披露字段要点与待确认决策点。工程实现由后续架构文档分解。

---

## 1. 项目信息

| 项 | 值 |
| --- | --- |
| Language | 中文 |
| Programming Language（约束） | Python 3.12 标准库（后端）；零新增运行时依赖（沿用既有 `services` 结构） |
| Project Name | `sellable4_ai_service` |
| 原始需求 | 为 3D Hologram AI Companion「可售产品」阶段 4 产出 PRD：定义 AI 服务架构层——统一的 provider 抽象（LLM/ASR/TTS，mock 默认 + 真实 provider 待凭证）、内容安全（输入/输出 moderation，规则/启发式 mock）、速率限制（按 provider / 按会话，令牌桶或滑动窗口）、重试（指数退避 + 抖动 + 简单熔断）、可观测性（请求计数/延迟/错误率/provider 降级/token 消耗等指标）、成本控制（token 估算 + 预算上限，超限显式拒绝）。 |
| 软件原型位置 | `F:\New project\software-prototype\`（`backend/` Python 标准库 `http.server`，前端 vanilla JS，mock/real 显式披露） |
| 本阶段前端范围 | **不引入 React**；沿用现有后端披露 + 现有前端诊断面板读取，仅补充字段，新增只读端点 `/ai/status` 与 `/diagnostics` 的 `ai_service` 区块供面板渲染。 |

### 1.1 范围说明（关键决策背景，务必已知）

> **按路线图 Stage 4 字面范围**：AI 服务架构 = LLM、ASR、TTS、内容安全、速率限制、重试、可观测性、成本控制。

- 本原型是**零新增第三方依赖的 Python stdlib 软件原型**。真实 LLM/ASR/TTS/内容安全调用需要有效的外部凭证（API key）与运行时联网验证——**当前环境无凭证、不可联网实测**。
- 按路线图 **Decision Rule（决策规则）：不得静默降级**。缺失的工具/SDK/凭证/联网能力影响产品安全或可靠性时，必须**停下来、显式记录缺口、明确推迟**，绝不假装有真实服务。
- 因此阶段 4 要交付的是**软件可落地的 AI 服务架构层**：统一的 provider 抽象 + mock provider（显式 `is_mock` 披露）+ 内容安全层（规则/启发式 mock）+ 速率限制 + 重试/退避 + 可观测性指标 + 成本控制（预算上限）。真实 provider 调用作为「待外部凭证」的明确缺口记录。
- 这与阶段 3（BLE/serial 用 stub + 真实链路推迟）的处理方式**完全一致**：把能在软件原型里真正落地的架构层做扎实，真实集成显式推迟、不蒙混。
- **真实 provider 现状（已在代码中，须如实继承）**：LLM 已有 `doubao` 真实骨架（`backend/services/providers/doubao.py`，OpenAI 兼容、urllib 标准库、需 `AI_COMPANION_DOUBAO_*` 凭证），但以 `is_mock=false` + `not_ready` 披露、当前 `can_claim_real_ai=False`（无凭证不声称真 AI）；ASR/TTS 目前仅有 mock，工厂对非 mock 选择显式报错。阶段 4 不改变此事实，仅把架构层补齐并让 ASR/TTS 的「真实 provider 待接入」披露对称化。

### 1.2 评审基线（本 PRD 建立在以下真实代码现状上）

> 已读完：`docs/PRODUCT_ROADMAP.md`、`docs/prd-sellable1-policy-risk.md`、`docs/architecture-sellable1-policy-risk.md`、`docs/prd-sellable3-device-comms.md`、`docs/architecture-sellable3-device-comms.md`、`docs/API_PROTOCOL.md`、`backend/services/providers/{base,factory,mock,doubao}.py`、`backend/services/asr/{base,factory,mock}.py`、`backend/services/tts/{base,factory,mock}.py`、`backend/services/provider_status.py`、`backend/services/dialogue.py`、`backend/services/event_log.py`、`backend/server.py`。

| 维度 | 现状（已实现） | 阶段 4 缺口（本阶段须补） |
| --- | --- | --- |
| Provider 抽象（LLM） | `providers/`：`base.py`(`LLMProvider` Protocol + `normalize_reply` + `validate_reply_contract`)、`factory.py`(`AI_COMPANION_LLM_PROVIDER` 配置驱动，默认 `mock`)、`mock.py`(规则 mock)、`doubao.py`(真实骨架，需凭证)。真实失败显式 503 + `record_provider_degradation`，**不回退 mock**。 | 抽象已立；缺口为：限流/重试/指标/成本四类横切关注点**尚未包裹** provider 调用；ASR/TTS 不对称。 |
| Provider 抽象（ASR/TTS） | `asr/` 与 `tts/`：`base.py`(Protocol + `normalize_asr_result`/`normalize_tts_result`)、`factory.py`(仅 `mock`，非 mock 显式报错)、`mock.py`。 | 真实 ASR/TTS provider 槽缺失，须显式「deferred/not_ready」披露；与 LLM doubao 同口径。 |
| `is_mock` 披露单一来源 | `provider_status.py`：`build_provider_status()` 输出 `providers.status.v1`，含 `status`(ready/not_ready/unsupported)、`is_mock`、`vendor`/`version`、`can_claim_real_ai`、`disclosure_complete`、`blocking`。被 `/policy`、`/diagnostics`、`/providers/status` 共用——**已是单一来源**。 | 阶段 4 不得引入第二个 `is_mock` 来源；新增的 content safety / rate limit / cost 等披露须复用此机制或在其下挂接。 |
| 内容安全 | **无**。仅有 `clinical_guard.py`（仅拦截诊断/治疗/自伤等临床边界，返回 `422 clinical_boundary_violation`）。 | 缺通用的输入/输出 moderation（毒性、自伤、暴力、PII 泄露、prompt injection 等），且须是显式披露的 mock，不假装真实审核 API。 |
| 速率限制 | **无**。`server.py` 无任何 429。 | 缺按 provider / 按会话的限流（令牌桶或滑动窗口），超限须显式 `429`，不静默放行。 |
| 重试 | **无**。`dialogue.py` 仅有一段 ad-hoc fallback（真实失败→raise 503；mock 失败→重试 mock）。 | 缺统一的指数退避 + 抖动 + 简单熔断封装；失败须可见（指标 + 熔断态）。 |
| 可观测性 | 部分：`event_log.py` 环形缓冲已有 `clinicalIntercepts`/`providerDegradation`/`deviceCommEvents`，`/diagnostics` 已聚合这三类。`dialogue.py` 有 `fallback_error` 调试字段。 | 缺 AI 服务专属指标：请求计数、延迟、错误率、token 消耗、限流命中、预算超限、熔断态。须复用 event_log 环形缓冲口径，新增 `ai_service` 区块 + 只读 `/ai/status`。 |
| 成本控制 | **无**。 | 缺 token 估算 + 会话级/日级预算上限；超限须显式拒绝，不静默放行。 |
| 阶段 1/3 衔接 | `event_log` 环形缓冲、`consents.json` ledger、`policy_version` 常量、`clinical_guard` 临床门禁、`age_consent_required`(403) 门禁均已落地。 | 本阶段所有横切层必须**不削弱**既有临床/年龄/同意门禁；指标/`/diagnostics` 口径与既有三类事件一致；零新增第三方依赖。 |

### 1.3 贯穿全产品的硬约束（本阶段不得削弱，继承自阶段 1 + 3 + 全局）

- **无静默降级**：限流超限 / 预算超限 / 内容安全命中 / 真实 provider 失败 / 熔断打开，都必须**显式报错或状态可见**，绝不回退宽松默认（绝不把超限当放行、绝不把真实 provider 失败顶替成 mock 成功）。
- **mock/real 显式披露**：所有 provider 与内容安全层的 `is_mock` 必须如实；降级显式可见。`is_mock` 单一来源沿用 `provider_status.py`。
- **配置驱动**：所有新行为（provider 选择、内容安全开关、限流容量/ refill、重试/退避/熔断参数、预算上限、指标开关）由 `AI_COMPANION_*` 环境变量驱动。
- **零新增第三方依赖**：仅 Python 3.12 标准库。
- **不绕过 provider 边界**：限流/重试/内容安全/成本/指标只包裹 provider 调用（在 orchestration 层 `dialogue.py` / `handle_asr_transcribe` 周围），**不污染** `providers/*`、`asr/*`、`tts/*` 的纯接口实现。
- **记忆最小化优先**：本阶段不新增持久化对话内容；成本/指标的 token 用量仅记估算计数/字节量，绝不记录明文对话或密钥/令牌。
- **不触动阶段 1 门禁**：临床边界（`clinical_guard`）、年龄/同意（`age_consent_required` 403）、未知 persona（400）门禁不受本阶段任何改动影响，顺序与既有一致。

---

## 2. 产品目标（Product Goals）

1. **把统一的 provider 抽象沉淀为 AI 服务架构的可复用接缝**：在既有 LLM/ASR/TTS provider 抽象之上，确立「限流 → 重试 → provider → 内容安全 → 临床门禁」的编排顺序，并使 ASR/TTS 的「真实 provider 待接入」披露与 LLM doubao 对称；`is_mock` 单一来源不被破坏。
2. **建立显式披露的内容安全层**：输入/输出双侧 moderation（规则/启发式 mock），命中即显式拒绝，绝不静默放行；真实内容安全 API 作为待凭证缺口记录，不假装已接。
3. **建立速率限制与重试/熔断的可靠性底座**：按 provider / 按会话的限流（令牌桶或滑动窗口）+ 指数退避/抖动/简单熔断，使真实 provider 的瞬时故障可恢复、持续故障可见、绝不静默降级为 mock。
4. **把 AI 服务可观测面纳入既有 `/diagnostics` 口径**：请求计数、延迟、错误率、provider 降级、token 消耗、限流命中、预算超限、熔断态，复用 stage 1/3 的 event_log 环形缓冲模式，并在只读 `/ai/status` 给出快照；不泄露密钥/令牌/对话内容。
5. **建立成本控制（预算上限）护栏**：token 估算 + 会话级/日级预算上限，超限显式拒绝，使原型即使在真实凭证接入后也不会失控计费。

---

## 3. 用户故事（User Stories）

- **作为产品运营**，我希望在 `/ai/status` 与 `/policy` 一眼看到 LLM/ASR/TTS 与内容安全的 `is_mock` 状态、限流余量、预算余量、熔断状态，这样我不会被误导以为已接真实审核/真实服务。
- **作为终端用户**，我希望我说出暴力/自伤/隐私泄露类内容时，被明确、温和地拒绝（而非偷偷放行或假装没听见），且临床边界仍独立生效。
- **作为后端工程师**，我希望真实 LLM 偶发超时时按退避重试、最终成功或显式 503，且熔断打开后在 `/diagnostics` 可见，这样问题可追、不空转。
- **作为成本负责人**，我希望预算用尽时被显式拒绝（而非偷偷继续烧钱），并能在面板看到已用/剩余，这样可售产品的计费风险可控。
- **作为合规/审计**，我希望所有 mock/real、限流、预算、降级、熔断均如实披露、显式记录，这样出问题可追溯、可对外证明合规。
- **作为未来集成方**，我希望 ASR/TTS 的「真实 provider 待接入」与 LLM 同口径披露，这样后续接入真实 Whisper/Azure 等时只需补 provider 槽、不重造架构。

---

## 4. 需求池（Requirements Pool）

优先级：P0 = 可售必备/硬合规线；P1 = 强推荐；P2 = 后续。每条含**验收标准（AC）**。

### P0（必须）

- **P0-1 Provider 抽象对称性 + `is_mock` 单一来源延续 + 编排接缝**
  - 既有 `providers/`(LLM)、`asr/`、`tts/` 抽象保留；本阶段确立横切层只包裹 provider 调用的编排顺序（限流 → 重试 → provider → 内容安全 → 临床门禁），**不修改** `providers/*`/`asr/*`/`tts/*` 的纯接口。ASR/TTS 工厂须对称披露「真实 provider 待接入」（非 mock 选择 → `not_ready`/`unsupported`，`can_claim_real_ai=False`），与 LLM doubao 同口径；`is_mock` 仍只来自 `provider_status.py`（单一来源，禁设第二来源）。
  - AC1：`GET /providers/status` 与 `GET /policy` 的 `is_mock` 仅源自 `provider_status.py`；ASR/TTS 选非 mock → `not_ready`/`unsupported` 且 `can_claim_real_ai=False`，**绝不静默回退 mock**（回归 `test_api_provider_status.py`、`test_provider_disclosure.py`）。
  - AC2：真实 LLM(doubao) 无凭证 → `provider_not_ready`；有凭证但联网验证前 `can_claim_real_ai=False`（沿用既有）。
  - AC3：限流/重试/内容安全/成本/指标四类封装**只作用于 orchestration 层包裹 provider 调用**，不污染 `providers/*`/`asr/*`/`tts/*`（不绕 provider 边界）。
  - AC4：既有 `dialogue.py` 的「真实失败→503 + degradation 记录、绝不以 mock 顶替」语义在引入统一重试封装后**保持不变**（回归 `test_api_session*`、`test_provider_probe.py`）。

- **P0-2 内容安全层（输入/输出 moderation，规则/启发式 mock，显式披露）**
  - 新增 `services/content_safety.py`：`ContentSafetyProvider` Protocol + `MockHeuristicContentSafetyProvider`（正则/关键词启发式，覆盖类别：`self_harm`、`violence`、`sexual`、`clinical_overreach`、`pii_leak`、`prompt_injection`）。应用于：① **输入侧**（provider 调用前）；② **输出侧**（LLM 回复返回前）。显式 `is_mock=true` 披露；命中 → 显式非 2xx（见第 5 章错误码），**绝不静默放行**。与 `clinical_guard` 独立但协同：输入先过 content_safety，provider 后过 content_safety(输出) 再过 clinical_guard。
  - AC1：构造触发 `self_harm`/`violence`/`pii_leak`/`prompt_injection` 的输入 → 请求在 provider **前**被拒（显式非 2xx），**不调用 LLM**，记录事件。
  - AC2：构造会让 LLM 输出 PII/越界内容的情形 → 输出在返回**前**被 content_safety 拦下（显式非 2xx），且 `clinical_guard` 仍独立运行（回归 `test_gates_invariant.py`）。
  - AC3：`GET /policy` 与 `GET /diagnostics` 披露 content_safety 的 `is_mock=true` 与能力状态（`planned_mock`；真实 content-safety API deferred）。
  - AC4：content_safety 默认开启（mock），由 `AI_COMPANION_CONTENT_SAFETY_ENABLED` 配置；禁用需显式、且**不绕过** clinical_guard/年龄/同意门禁。

- **P0-3 速率限制（按 provider / 按会话，令牌桶，配置驱动）**
  - 新增 `services/rate_limit.py`：令牌桶限流器，键为 `(provider_kind, session_or_global)`，原型单设备无鉴权用 provider-kind 键（+ 可选 session）。配置 `AI_COMPANION_RATE_LIMIT_<KIND>_CAPACITY` / `AI_COMPANION_RATE_LIMIT_<KIND>_REFILL_PER_SEC`。超限 → 显式 `429 rate_limited` + `Retry-After` 响应头，含 `remaining`/`reset_at`；不静默放行。
  - AC1：连续高频调用 `/session/message` 或 `/asr/transcribe` 超过容量 → 返回 `429 rate_limited` + `Retry-After`，不静默放行。
  - AC2：限流状态（剩余配额/重置时间）可在 `/diagnostics`(`ai_service`) 与 `/ai/status` 查看。
  - AC3：限流**不削弱**临床/年龄/同意门禁（这些门禁在限流之前或独立执行，不被限流短路）。
  - AC4：默认容量足够本地演示、可由环境变量收紧；限流层零依赖、纯 stdlib。

- **P0-4 重试（指数退避 + 抖动 + 简单熔断，失败可见）**
  - 新增 `services/retry.py`：`with_retry(call, *, max_attempts, base_ms, max_ms, factor, jitter_ratio)`（指数退避 + 全抖动）；每 provider 一个**简单熔断器**（连续失败达阈值 → open 冷却期 → 显式 `503 circuit_open`）。包裹真实 provider 调用（mock 幂等安全亦经同一封装）。真实 provider 重试耗尽 → 仍 `record_provider_degradation` + 显式 503，**不以 mock 顶替**。熔断态/重试次数进入指标。
  - AC1：对真实 LLM(doubao) 注入瞬时网络错误 → 按退避 + 抖动重试，最终成功或显式 `503 provider_request_failed`（记录 degradation，绝不以 mock 顶替）。
  - AC2：连续失败达阈值 → 熔断 open；`/ai/status` 与 `/diagnostics` 显示 `circuit_open`，后续调用立即 `503 circuit_open`（不空转重试）。
  - AC3：退避/抖动/熔断参数由 `AI_COMPANION_AI_RETRY_*` / `AI_COMPANION_AI_CIRCUIT_*` 配置驱动。
  - AC4：mock provider 调用亦经同一重试封装（幂等安全），但不引入静默降级语义。

- **P0-5 可观测性（复用 event_log 环形缓冲 → `/diagnostics` `ai_service` 区块 + 只读 `/ai/status`）**
  - 扩展 `event_log.py`（或新增 `ai_metrics.py` 沿用同环形缓冲模式）：AI 服务指标 = 请求计数、延迟直方图（min/p50/p95/max）、错误率、provider 降级（复用既有）、token 用量（估算）、限流命中数、预算超限数、熔断态计数；新增 `ai_service` 区块（last_event + count），与 `providerDegradation`/`clinicalIntercepts`/`deviceCommEvents` 同口径。新增只读 `GET /ai/status`：provider 选择 + `is_mock` + 限流余量/重置 + 预算余量 + 熔断状态。**绝不泄露** API key/令牌/对话内容。
  - AC1：`GET /diagnostics` 含 `ai_service` 区块（counters/latency/error_rate/token_usage/rate_limited/budget_exceeded/circuit_open + last_event/count）。
  - AC2：`GET /ai/status` 返回 provider 选择 + `is_mock` + 限流剩余/重置 + 预算余量 + 熔断状态（只读、不泄露密钥）。
  - AC3：`/diagnostics` 与 `/ai/status` 不泄露密钥/令牌/对话内容（token_usage 仅计数/估算字节量）。
  - AC4：与既有 `providerDegradation`/`clinicalIntercepts` 计数口径一致（回归 `test_api_diagnostics.py`）。

- **P0-6 成本控制（token 估算 + 预算上限，超限显式拒绝）**
  - 新增 `services/cost_control.py`：token 估算器（启发式：中文约 `len(chars)/1.6`、英文按词；mock 由文本长度估算；真实 provider 若有 usage 字段则优先用）+ 预算追踪器（持久化于 `state.json`：会话级 token 预算 + 日级 token 预算，分别按会话生命周期 / 当日墙钟重置）。超限 → 显式拒绝（见第 5 章 `budget_exceeded`），记录事件，绝不静默放行。`/diagnostics`(`ai_service`) 与 `/ai/status` 显示上限/已用/剩余。
  - AC1：持续调用累积 token 估算超过会话/日预算 → 显式拒绝（非 2xx），记录 `budget_exceeded` 事件，不静默放行。
  - AC2：`/diagnostics`(`ai_service`) 与 `/ai/status` 显示预算上限/已用/剩余。
  - AC3：预算由 `AI_COMPANION_BUDGET_SESSION_TOKENS` / `AI_COMPANION_BUDGET_DAILY_TOKENS` 配置；默认足够本地演示、可收紧；`0`/负 = 显式关闭预算（不默认无限放行）。
  - AC4：成本控制不绕过临床/年龄/同意门禁，也不泄露密钥。

### P1（应当）

- **P1-1 内容安全真实 API 接入骨架（deferred）**：在 `ContentSafetyProvider` 下预留真实实现占位（如 Moderation API），但要求凭证 + 显式 `--allow-network` 类开关；未配置则保持 mock 显式披露，与 doubao 真实骨架一致。
- **P1-2 ASR/TTS 真实 provider 占位（deferred）**：在 `asr/factory.py`、`tts/factory.py` 预留真实 provider 槽（如 `whisper`/`azure`），但当前 `not_ready` 披露、不接真实调用；与 LLM doubao 同口径。
- **P1-3 限流算法可选滑动窗口**：P0 默认令牌桶，P1 提供滑动窗口作为可切换实现（配置 `AI_COMPANION_RATE_LIMIT_ALGO`）。
- **P1-4 指标导出**：`/memory/export` 或独立导出含 AI 服务指标摘要（不泄露密钥/令牌/对话内容）。
- **P1-5 前端诊断面板增量**：现有 vanilla JS 诊断面板读取 `/ai/status` 与 `/diagnostics` 的 `ai_service` 区块，渲染限流/预算/熔断/降级状态（不引入 React）。

### P2（后续）

- **P2-1** 真实 LLM/ASR/TTS 凭证接入 + 联网验证（待凭证）。
- **P2-2** 真实内容安全 API（待凭证）。
- **P2-3** Prometheus / OpenTelemetry 风格 metrics 端点（超出原型范围）。
- **P2-4** 跨会话/跨设备统一成本账单。
- **P2-5** 限流 per-user / per-tenant 差异化 profile。
- **P2-6** 熔断半开态探测（half-open probe）。

---

## 5. UI / 披露设计稿（字段与文案要点）

> 本阶段前端不引入 React；沿用现有后端披露 + 现有前端诊断面板读取，仅补充字段。以下为字段/文案规格（非实现）。

### 5.1 新增只读端点 `GET /ai/status`（快照，不泄露密钥）

| 字段 | 说明 | 来源 |
| --- | --- | --- |
| `providers.{llm,asr,tts}.selected` | provider 选择（mock/doubao/...） | 复用 `provider_status` |
| `providers.{llm,asr,tts}.is_mock` | 如实（单一来源 `provider_status`） | `provider_status` |
| `providers.{llm,asr,tts}.status` | ready / not_ready / unsupported | `provider_status` |
| `content_safety.is_mock` | 内容安全层 mock 如实披露 | 新增（P0-2） |
| `rate_limit.{kind}.remaining` / `reset_at` | 各 provider 限流余量/重置时间 | 新增（P0-3） |
| `cost_control.session_tokens` / `daily_tokens` | 已用/上限/剩余 | 新增（P0-6） |
| `circuit.{kind}.state` | closed / open / cooldown | 新增（P0-4） |
| `metrics` | 请求计数/latency/error_rate/token_usage 摘要 | 新增（P0-5） |

### 5.2 `GET /diagnostics` 应呈现增量（新增 `ai_service` 区块）

| 字段 | 说明 |
| --- | --- |
| `ai_service.providers` | LLM/ASR/TTS 选择与 `is_mock`（复用 `provider_status`） |
| `ai_service.content_safety` | `{is_mock, status}` |
| `ai_service.metrics.request_count` / `latency_ms{p50,p95,max}` / `error_rate` | 复用 event_log 环形缓冲口径 |
| `ai_service.metrics.token_usage` | 估算 token 计数（仅计数/字节，不含明文） |
| `ai_service.metrics.rate_limited` | 限流命中计数 + last_event |
| `ai_service.metrics.budget_exceeded` | 预算超限计数 + last_event |
| `ai_service.metrics.circuit_open` | 熔断计数 + last_event |
| `ai_service.provider_degradation` | 复用既有 `providerDegradation`（last_event + count） |
| 约束 | 不泄露密钥/令牌/对话内容；与 `clinicalIntercepts`/`deviceCommEvents` 同口径 |

### 5.3 `GET /policy` 应呈现增量（能力披露）

| 字段 | 说明 |
| --- | --- |
| `capabilities.ai_service` | 新增能力块：`llm`/`asr`/`tts`/`content_safety` 的 `is_mock` 与状态；真实 provider / 真实内容安全标注 `planned_requires_credentials` |
| `ai_service` | `{rate_limit, retry, cost_control}` 的配置摘要（容量/预算/退避，不泄露密钥） |
| 约束 | `policy_version` 与 `provider_disclosure` 不受本阶段改动影响（回归 `test_api_policy.py`、`test_gates_invariant.py`） |

### 5.4 新增 / 调整的 HTTP 错误码（与 API_PROTOCOL 兼容）

沿用协议保留映射：`422 clinical_boundary_violation`（临床，不变）、`403 age_consent_required`（不变）、`400 unknown_persona`（不变）、`503 provider_request_failed` / `provider_not_ready`（不变）、`400 unsupported_adapter`（不变）。阶段 4 **新增**：

| HTTP | `error` | Trigger | 备注 |
| --- | --- | --- | --- |
| `429` | `rate_limited` | 按 provider / 按会话限流超限（令牌桶空） | NEW（P0-3）；带 `Retry-After` 头 |
| `429` 或 `402` | `budget_exceeded` | 会话/日级 token 预算上限超出 | NEW（P0-6）；具体 HTTP 见待确认问题 6 |
| `422` | `content_safety_violation` | 输入/输出 moderation 命中（启发式 mock，含 `kind`） | NEW（P0-2）；扩展「boundary violation」家族，详见下方注意 |
| `503` | `circuit_open` | 重试熔断器 open（连续失败达阈值） | NEW（P0-4） |

> **注意（待架构评审澄清）**：`API_PROTOCOL` 现把 `422` 严格保留给 `clinical_boundary_violation`（"never mixed"）。content safety 命中属广义边界违规，本 PRD 暂建议 `422 content_safety_violation`（以 `kind` 区分），但若需严守协议 1:1 保留，则在架构文档中改为独立 `400`/`422` 兄弟码。此点已列入主理人拍板清单（见第 6 章 Q2 关联说明），不在本阶段阻塞实现。

### 5.5 关键行为图（Mermaid，产品行为，非代码）

**请求经 限流 → 重试 → provider → 内容安全 → 返回：**

```mermaid
flowchart TD
    A["请求到达 /session/message"] --> B{"年龄/同意门禁"}
    B -- 未通过 --> B1["403 age_consent_required"]
    B -- 通过 --> C{"速率限制 令牌桶"}
    C -- 超限额 --> C1["429 rate_limited + Retry-After"]
    C -- 通过 --> D["内容安全 输入侧 moderation"]
    D -- 命中 --> D1["422 content_safety_violation"]
    D -- 通过 --> E["重试封装 with_retry"]
    E --> F["Provider 调用 LLM/ASR/TTS"]
    F -- 真实失败重试耗尽 --> F1["503 provider_request_failed + degradation 记录"]
    F -- 熔断打开 --> F2["503 circuit_open"]
    F -- 成功 --> G["内容安全 输出侧 moderation"]
    G -- 命中 --> G1["422 content_safety_violation"]
    G -- 通过 --> H["临床边界门禁 clinical_guard"]
    H -- 命中 --> H1["422 clinical_boundary_violation"]
    H -- 通过 --> I["返回 reply + 指标/成本记录"]
```

**预算超限拒绝：**

```mermaid
flowchart TD
    A["请求进入 cost_control 预算检查"] --> B{"token 估算 + 已用 >= 预算?"}
    B -- 是 --> C["显式拒绝: 429/402 budget_exceeded"]
    C --> D["记录 budget_exceeded 事件 + /diagnostics ai_service 计数"]
    B -- 否 --> E["执行 provider 调用"]
    E --> F["估算本次 token 消耗并累加"]
    F --> G["token_usage 指标 + 剩余预算更新"]
```

**provider 降级可见（真实 provider 失败，不回退 mock）：**

```mermaid
sequenceDiagram
    participant C as Client
    participant O as Orchestration
    participant P as Real Provider(doubao)
    participant M as Metrics/event_log
    C->>O: POST /session/message (LLM=doubao)
    O->>P: generate() 经重试封装
    P-->>O: 网络/超时错误(重试耗尽)
    O->>M: record_provider_degradation(llm, err)
    O-->>C: 503 provider_request_failed (不回退 mock)
    Note over M,C: /diagnostics ai_service.provider_degradation.last_event 可见
    Note over M,C: /ai/status 显示 is_mock=false 但 status=not_ready/degraded
```

---

## 6. 待确认问题（Open Questions）

> 下列决策点需主理人（齐活林）拍板；每条给 2–4 选项 + **推荐（★）**。不要自行卡住。

1. **默认 provider 选型**
   - (a) ★ LLM/ASR/TTS 全部默认 `mock`（与阶段 1/3 一致，零凭证可运行）；真实 LLM 仅 doubao 骨架、ASR/TTS 真实 provider 显式推迟（`not_ready` 披露），绝不声称 real AI。
   - (b) 默认 `LLM=doubao`（真实）但要求凭证——当前无凭证不可运行，违背「不假装已接真实服务」。
   - (c) LLM 默认 mock、但 ASR/TTS「默认尝试真实 + 失败回退 mock」——这是静默降级，违反硬约束。
   - **推荐 (a)**：保持 mock 默认可运行、真实集成显式推迟，与全产品「无静默降级」一致。

2. **内容安全 mock 粒度**
   - (a) 仅输入侧（用户输入 moderation）。
   - (b) 仅输出侧（LLM 输出 moderation）。
   - (c) ★ 输入 + 输出双侧（输入先过、输出再过），规则/启发式 mock 显式披露；与 `clinical_guard` 分离但协同（先 content_safety 再 clinical_guard）。
   - **推荐 (c)**：双侧覆盖最全、最不易漏放；临床门禁独立保留。另：其命中 HTTP 码（422 复用 vs 独立码）见 5.4 注意，建议与 Q1 一并拍板。

3. **限流算法选型**
   - (a) ★ 令牌桶（token bucket）：实现简单（counter + refill rate）、适合突发、配置 `capacity`/`refill_per_sec` 按 provider/session，原型足够。
   - (b) 滑动窗口（sliding window）：速率控制更精确，但内存/状态稍高。
   - (c) 固定窗口（fixed window）：最简单但边界突跳。
   - **推荐 (a) 令牌桶为 P0 默认**；滑动窗口作 P1 可切换实现（Q3 关联）。

4. **重试默认参数**
   - (a) ★ 指数退避 `base 200ms` / `max 2000ms` / `factor 2` / 全抖动 `jitter_ratio 0.5` / `max_attempts 3`；简单熔断连续失败阈值 `5` 后 open、冷却 `30000ms`。参数由 `AI_COMPANION_AI_RETRY_*` / `AI_COMPANION_AI_CIRCUIT_*` 配置。
   - (b) 更激进（`base 100` / `max 1000` / `max_attempts 5`）。
   - (c) 仅重试不熔断（无 circuit breaker）。
   - **推荐 (a)**：退避+抖动+熔断齐备、参数配置驱动、失败可见。

5. **指标暴露方式**
   - (a) ★ 复用 stage 1/3 `event_log` 环形缓冲模式，在 `/diagnostics` 新增 `ai_service` 区块（counters/latency/error_rate/token_usage/rate_limited/budget_exceeded/circuit_open + last_event/count），并新增只读 `GET /ai/status` 给出 provider+限流+预算+熔断快照；均不泄露密钥/令牌/对话内容。
   - (b) 仅 `/diagnostics` 聚合，不加 `/ai/status`。
   - (c) 独立 metrics 端点（Prometheus 风格 `/metrics`）——超出原型范围，留 P2-3。
   - **推荐 (a)**：与 `deviceCommEvents` 同口径 + `/ai/status` 供前端/运维快速查看。

6. **预算超限行为**
   - (a) ★ 显式拒绝：返回非 2xx（建议独立错误码 `budget_exceeded`，HTTP 用 `429` 带 `Retry-After` 或 `402 Payment Required`），响应明示「预算已用尽，需重置/升级」，记录 `budget_exceeded` 事件，绝不静默放行。
   - (b) 降级到 mock（静默）——违反硬约束。
   - (c) 拒绝但用 `403` 通用错误（与 `age_consent_required` 混淆，语义不清）。
   - **推荐 (a)**：独立 `budget_exceeded` 错误码 + 显式拒绝；HTTP 码建议在 `429`（与 `rate_limited` 同族，区分靠 `error` 字段）与 `402` 之间选 `429`（更贴合"限制/需等待重置"语义），若主理人倾向计费语义则选 `402`。

---

## 7. 验收总览（Definition of Done，本阶段）

- [ ] Provider 抽象对称：LLM/ASR/TTS 全部配置驱动、mock 默认；ASR/TTS 真实 provider 显式 `not_ready` 披露；`is_mock` 仍仅来自 `provider_status.py`（单一来源，无第二来源）；横切层只包裹 orchestration 层 provider 调用，不污染 `providers/*`/`asr/*`/`tts/*`（回归 `test_api_provider_status.py`、`test_provider_disclosure.py`、`test_api_session*`）。
- [ ] 内容安全层落地：输入/输出双侧 moderation（规则/启发式 mock，显式 `is_mock`），命中显式非 2xx，绝不静默放行；`clinical_guard`/年龄/同意门禁不受影响（回归 `test_gates_invariant.py`）；`/policy`、`/diagnostics` 披露其 mock 状态。
- [ ] 速率限制落地：按 provider / 按会话令牌桶，超限显式 `429 rate_limited` + `Retry-After`，不静默放行；限流状态在 `/diagnostics`(`ai_service`) 与 `/ai/status` 可见。
- [ ] 重试/熔断落地：指数退避 + 抖动 + 简单熔断；真实 provider 瞬时故障可恢复、持续故障显式 `503 circuit_open` 且可见；真实 provider 失败仍 `record_provider_degradation` + 显式 503，**不以 mock 顶替**（回归 `test_provider_probe.py`）。
- [ ] 可观测性落地：`/diagnostics` 新增 `ai_service` 区块（请求计数/延迟/错误率/token 用量/限流/预算/熔断），新增只读 `/ai/status`；与 `providerDegradation`/`clinicalIntercepts`/`deviceCommEvents` 同口径；不泄露密钥/令牌/对话内容（回归 `test_api_diagnostics.py`）。
- [ ] 成本控制落地：token 估算 + 会话级/日级预算上限，超限显式拒绝（`budget_exceeded`），记录事件，不静默放行；预算余量在 `/diagnostics`(`ai_service`) 与 `/ai/status` 可见；配置驱动、可显式关闭。
- [ ] 硬约束（无降级 / mock 如实 / 配置驱动 / 零依赖 / 不绕 provider 边界 / 记忆最小化 / 不触动阶段 1 门禁）未被削弱；无新增第三方依赖。
- [ ] 真实 LLM/ASR/TTS/内容安全集成作为「待外部凭证」的明确缺口记录（不假装已接），与阶段 3 stub 处理一致。
