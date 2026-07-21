# 架构设计：可售产品阶段 4 — AI 服务架构（Architecture: Sellable Stage 4 — AI Service Architecture）

> 架构师：高见远（Bob / software-architect）
> 团队：`software-sellable-p4-ai-service`
> 上游 PRD：`docs/prd-sellable4-ai-service.md`（增量 PRD，305 行）
> 代码基线：`F:\New project\software-prototype\`（Python 3.12 标准库后端 + vanilla JS 前端，零新增第三方依赖）
> 本文档**只做架构设计 + 任务分解，不含实现代码**。结构/风格对齐 `docs/architecture-sellable3-device-comms.md`。
> 主理人（齐活林）已拍板的 **6+1 个决策全部采纳、不再变更**（见 §8）。

---

## 1. 实现方案 + 框架选型

### 1.1 技术约束（与阶段 1 + 3 + 全局硬约束一致，不可削弱）

| 约束 | 本阶段落点 |
| --- | --- |
| 零新增第三方依赖 | 全部用 `json` / `os` / `re` / `time` / `threading` / `datetime` / `math` / `typing` / `secrets` 等标准库 |
| 配置驱动（`AI_COMPANION_*`） | 限流容量/refill/算法、重试/退避/熔断参数、预算上限、内容安全开关、真实 provider 槽均由环境变量驱动 |
| 无静默降级 | 限流超限 / 预算超限 / 内容安全命中 / 真实 provider 失败 / 熔断打开 → 显式非 2xx 或状态可见；绝不回退 mock / 宽松默认 |
| mock/real 显式披露 | `is_mock` 唯一来源 = `provider_status.build_provider_status()`；新增 content_safety 的 `is_mock` 在此挂接，绝不设第二来源 |
| 不绕过 provider 边界 | 限流/重试/内容安全/成本/指标只包裹 orchestration 层（dialogue + server 的 ASR 路径），**不污染** `providers/*` / `asr/*` / `tts/*` 的纯接口实现 |
| 记忆最小化优先 | 成本/指标仅记 token 估算计数与字节量；`state.json` 不存明文对话、不存密钥/令牌；`aiServiceEvents` 环形缓冲仅含 kind+reason+time |
| 不触动阶段 1 门禁 | 临床边界（`clinical_guard`）、年龄/同意（`age_consent_required` 403）、未知 persona（400）门禁与顺序**不变**；内容安全在 clinical_guard 之前独立运行 |

### 1.2 关键设计决策

1. **横切层只包裹 orchestration，不进入 provider 内部**
   - 在 `dialogue.handle_session_message`（LLM）与 `server.handle_asr_transcribe`（ASR）处串起统一编排顺序：
     **限流 → 预算预检 → 内容安全(输入) → 重试+熔断 → provider → 内容安全(输出) → 指标记录 → 预算扣减 → 临床门禁**。
   - `providers/{base,factory,mock,doubao}.py`、`asr/*`、`tts/*` **仅作只读调用方**，新增的横切逻辑不修改其实体方法。
   - LLM 编排顺序（节选自 PRD §5.5，已对齐现有 `dialogue.py` 的 age/consent 前置门禁）：
     `age/consent gate` → `rate_limit(llm)` → `budget.precheck(llm)` → `content_safety.check_input` → `with_provider_call(llm, provider.generate)` → `content_safety.check_output` → `ai_metrics.record` → `budget.add_usage` → `_validate_reply_within_persona` → `clinical_guard.evaluate`。
   - provider 就绪门禁（`provider_unavailable_payload`）保持在 HTTP 层最外（与阶段 3 一致）：provider 未 ready → 直接 `503 provider_not_ready`，不消耗预算/限流。该门禁位于 rate_limit 之前，属基础设施级硬门禁，与 PRD 流程图语义一致（就绪是调用前提）。

2. **内容安全 = 规则/启发式 mock，输入 + 输出双侧**
   - `ContentSafetyProvider` Protocol + `MockHeuristicContentSafetyProvider`（正则/关键词，覆盖 `self_harm`/`violence`/`sexual`/`clinical_overreach`/`pii_leak`/`prompt_injection`）。
   - 输入侧在 provider 调用前；输出侧在 provider 返回后、clinical_guard 前。
   - `clinical_overreach` 与 `clinical_guard` **刻意分区**：前者只识别「provider 自称临床权威 / 紧急就医指令」类越权，后者拥有「诊断/治疗/用药」识别（diagnosis_treatment 等）。两者不重叠，确保 `test_gates_invariant.py` 的临床回复仍由 `clinical_guard` 命中 → `422 clinical_boundary_violation`（详见 §8 设计取舍 #1）。
   - `is_mock` 经 `provider_status` 挂接（决策 #7），`/policy` / `/diagnostics` / `/ai/status` 全部从 `build_provider_status()` 读，无第二来源。

3. **限流 = 令牌桶（P0 默认），滑动窗口（P1 可切换）**
   - `TokenBucket`（counter + refill rate，按 `monotonic` 时间补桶）；`SlidingWindow` 作 P1-3 可切换实现。
   - 键为 `(provider_kind, scope)`：原型单设备无鉴权用 `provider_kind` 全局键（scope 可选，默认 `"global"`）。
   - 超限 → `RateLimitExceededError` → `429 rate_limited` + `Retry-After` 头 + `remaining`/`reset_at`；不静默放行。

4. **重试 = 指数退避 + 全抖动 + 简单熔断（失败可见）**
   - `with_retry(call, *, max_attempts, base_ms, max_ms, factor, jitter_ratio)`：指数退避 `delay = min(base * factor**i, max) * jitter`，`jitter = 1 ± jitter_ratio`（全抖动）。
   - `CircuitBreaker`（每 provider_kind 一个）：连续失败达 `threshold` → `open` 冷却 `cooldown_ms` → 冷却期内 `allow()==False` → 立即 `CircuitOpenError` → `503 circuit_open`（不空转重试）。
   - 真实 provider 重试耗尽 → 仍 `record_provider_degradation` + 显式 503，**不以 mock 顶替**（沿用现有 `dialogue.py` 语义，AC4）。
   - mock provider 也经同一封装（幂等安全），但不引入静默降级语义。

5. **可观测性 = 复用 event_log 环形缓冲 + 内存指标聚合**
   - `event_log.py` 新增 `aiServiceEvents` 环形缓冲（`record_ai_service_event` / `latest_ai_service_event` / `ai_service_event_count`），与 `providerDegradation` / `clinicalIntercepts` / `deviceCommEvents` 同口径（last_event + count，持久化于 `state.json`）。
   - `ai_metrics.py` 新增 `AIMetrics` 内存单例：请求计数、延迟直方图（p50/p95/max）、错误率、token 用量（估算）、限流命中、预算超限、熔断计数。内存态在重启后清零（原型可观测面，不要求持久化直方图）。
   - 新增只读 `GET /ai/status`：provider 选择 + `is_mock` + 限流余量/重置 + 预算余量 + 熔断状态 + 指标摘要；**不泄露密钥/令牌/对话内容**。

6. **成本控制 = token 估算 + 会话级/日级预算上限**
   - `estimate_tokens(text)`：中文约 `len(cjk)/1.6`、英文按词；真实 provider 若有 `usage` 字段则优先用（本阶段 mock 无，走估算）。
   - `TokenBudgetTracker`：会话级（`state["aiCostControl"]["session"]`，按会话生命周期重置）+ 日级（`state["aiCostControl"]["daily"]`，按当日墙钟 0 点重置），持久化于 `state.json`。
   - 超限 → `BudgetExceededError` → `429 budget_exceeded`（HTTP 同族 `rate_limited`，靠 `error` 区分）+ 记录 `budget_exceeded` 事件；不静默放行。`0`/负 = 显式关闭预算（不默认无限放行）。

7. **`is_mock` 单一来源 = `provider_status.py`（扩展，不新增第二来源）**
   - `build_provider_status()` 扩展：① ASR/TTS 预留真实 provider 槽（`whisper`/`azure`，`real=True` 但 `required_config` 缺失 → `not_ready`，`can_claim_real_ai=False`，与 LLM doubao 同口径）；② 顶层新增 `content_safety` 块（`is_mock`/`status`/`provider` 等），`is_mock` 由 `AI_COMPANION_CONTENT_SAFETY_PROVIDER`（默认 `mock` → `is_mock=true`）推导。
   - `/providers/status` 响应为上述对象超集（既有 `providers` 子结构不变），`/policy` / `/diagnostics` / `/ai/status` 的 content_safety 披露全部读自此。

### 1.3 新增错误码映射（硬约束：显式报错，绝不静默降级）

| HTTP | `error` | 触发点 | 来源/异常 | 备注 |
| --- | --- | --- | --- | --- |
| `429` | `rate_limited` | 令牌桶空（按 provider_kind/scope） | `RateLimitExceededError(ValueError)` | NEW（P0-3）；带 `Retry-After` + `remaining`/`reset_at` |
| `429` | `budget_exceeded` | 会话/日级 token 预算超限 | `BudgetExceededError(ValueError)` | NEW（P0-6）；与 `rate_limited` 同族，靠 `error` 区分 |
| `400` | `content_safety_violation` | 输入/输出 moderation 命中（含 `kind`） | `ContentSafetyViolationError(ValueError)` | NEW（P0-2）；**HTTP `400`（NOT 422）**，以 `kind` 区分 |
| `503` | `circuit_open` | 熔断 open（连续失败 ≥ 阈值） | `CircuitOpenError(ValueError)` | NEW（P0-4） |
| `422` | `clinical_boundary_violation` | 临床/医疗越界（**不变，专属保留**） | `ClinicalBoundaryViolation(ValueError)` | 严格 1:1 不被破坏 |
| `403` | `age_consent_required` | 敏感 persona 缺有效同意（**不变**） | `AgeConsentRequired(ValueError)` | — |
| `400` | `unknown_persona` | 未知 persona（**不变**） | `PersonaNotFoundError` | — |
| `503` | `provider_request_failed` / `provider_not_ready` | 真实 provider 不可达/超时/未就绪（**不变**） | 现有逻辑 | — |
| `400` | `unsupported_adapter` | adapter 名不在支持列表（**不变**） | `DeviceAdapterConfigError` | — |
| `403` | `device_not_paired` | 向未配对设备发命令（**不变**） | `DeviceNotPairedError` | — |

> **协议冲突澄清（重要，已拍板）**：`content_safety_violation` → **HTTP `400`**（NOT `422`）；`422` 严格保留给 `clinical_boundary_violation`（API_PROTOCOL 1:1 不被破坏）。两者靠 `error` 字段区分。

---

## 2. 文件列表（区分【新建】/【修改】）

### 【新建】

| 文件（相对 `software-prototype/`） | 职责 |
| --- | --- |
| `backend/services/content_safety.py` | `SafetyVerdict` 数据类；`ContentSafetyProvider` Protocol（`check_input` / `check_output`）；`MockHeuristicContentSafetyProvider`（覆盖 6 类，规则/启发式，`is_mock=True`）；`get_content_safety_provider()`（默认 `mock`）；P1-1 预留真实 provider 槽（`not_ready`） |
| `backend/services/rate_limit.py` | `TokenBucket` / `SlidingWindow`；`RateLimiter`（按 `(kind, scope)` 注册，配置驱动容量/refill/算法）；`acquire(kind, scope)` → `(allowed, remaining, reset_at_ms)`；`AI_COMPANION_RATE_LIMIT_*` |
| `backend/services/retry.py` | `with_retry(call, *, max_attempts, base_ms, max_ms, factor, jitter_ratio)`（指数退避 + 全抖动）；`CircuitBreaker`（阈值 open / 冷却）；`with_provider_call(kind, call)`（熔断检查 → 重试 → 成功/失败记账）；`AI_COMPANION_AI_RETRY_*` / `AI_COMPANION_AI_CIRCUIT_*` |
| `backend/services/ai_metrics.py` | `AIMetrics` 内存单例：请求计数、延迟样本环（p50/p95/max）、错误率、token 用量（输入/输出估算）、限流/预算/熔断计数；`record_*` / `snapshot()` |
| `backend/services/cost_control.py` | `estimate_tokens(text)`；`TokenBudgetTracker`（会话级 + 日级，持久化 `state["aiCostControl"]`，按生命周期/墙钟重置）；`check_budget(state, in_tokens, out_tokens)` / `add_usage(state, in_tokens, out_tokens)` / `get_budget_status(state)`；`AI_COMPANION_BUDGET_*` |
| `backend/tests/test_content_safety.py` | 6 类命中（输入/输出）、benign 通过、`is_mock=true` 披露、不误伤临床回复（保留 clinical_guard 命中 422） |
| `backend/tests/test_rate_limit.py` | 令牌桶 refill/remaining/reset_at、超容量 `429`、滑动窗口（P1-3 切换）、配置驱动 |
| `backend/tests/test_retry_circuit.py` | 退避+抖动重试、重试耗尽抛原异常、熔断 open 后 `503 circuit_open`、mock 幂等安全、真实失败仍 degradation |
| `backend/tests/test_cost_control.py` | token 估算口径、会话/日级超限 `429 budget_exceeded`、`0/负` 显式关闭、重置语义 |
| `backend/tests/test_ai_status_endpoint.py` | 集成：`GET /ai/status` 快照、`/diagnostics` `ai_service` 区块、`429 rate_limited`/`400 content_safety_violation`/`429 budget_exceeded`/`503 circuit_open`、指标聚合、`is_mock` 单一来源回归、`/policy` 披露 |

### 【修改】

| 文件 | 改动要点 |
| --- | --- |
| `backend/services/exceptions.py` | 新增 `RateLimitExceededError(ValueError)`、`BudgetExceededError(ValueError)`、`ContentSafetyViolationError(ValueError)`、`CircuitOpenError(ValueError)`（均带 `kind`/`retry_after`/`remaining` 等披露字段；`isinstance(..., ValueError)` 为真） |
| `backend/services/event_log.py` | 新增 `aiServiceEvents` 环形缓冲：`record_ai_service_event(state, kind, reason=None)` / `latest_ai_service_event(state)` / `ai_service_event_count(state)`（复用 `MAX_EVENTS=10`） |
| `backend/services/provider_status.py` | `PROVIDER_SPECS` 扩展 asr/tts 真实 provider 槽（`whisper`/`azure`，`real=True`、`not_ready`）；`build_provider_status()` 顶层新增 `content_safety` 块（`is_mock` 由 `AI_COMPANION_CONTENT_SAFETY_PROVIDER` 推导）；**`is_mock` 唯一来源** |
| `backend/services/dialogue.py` | `handle_session_message` 串起 LLM 横切编排（限流→预算预检→内容安全输入→重试/熔断→provider→内容安全输出→指标→预算扣减→临床）；保留既有「真实失败→503+degradation、mock 失败→回退 mock」语义（AC4） |
| `backend/services/asr/factory.py` | `get_asr_provider()` 对真实 provider 名返回 `DeferredASRProvider`（调用即 `provider_not_ready`，绝不静默回退 mock），与 LLM doubao 同口径；mock 不变 |
| `backend/services/tts/factory.py` | 同上：`get_tts_provider()` → `DeferredTTSProvider` |
| `backend/server.py` | ① import 新模块/异常；② `handle_asr_transcribe` 串起 ASR 横切编排（限流→预算→内容安全输入→重试/熔断→provider→指标→预算扣减）；③ 新增 `GET /ai/status`（`build_ai_status`）；④ `build_diagnostics` 加 `ai_service` 区块；⑤ `build_policy` 加 `ai_service` 能力披露；⑥ 错误响应：`RateLimitExceededError`→`429`+`Retry-After`、`BudgetExceededError`→`429`、`ContentSafetyViolationError`→`400`、`CircuitOpenError`→`503`；⑦ `ENDPOINTS` 补 `/ai/status`；⑧ `DEFAULT_STATE` 加 `aiServiceEvents:[]` |
| `backend/tests/test_api_diagnostics.py` | 回归 + 加 `ai_service` 区块断言（counters/latency/error_rate/token_usage/rate_limited/budget_exceeded/circuit_open + last_event/count）；不泄露密钥 |
| `backend/tests/test_api_policy.py` | 回归 + 加 `ai_service` 能力披露断言（`is_mock` 与状态）；既有 `capabilities` 不变 |
| `backend/tests/test_gates_invariant.py` | 确认阶段1 临床/年龄/同意门禁与 `/policy` 不受影响；新增 content_safety 不误伤临床回复的不变量 |
| `docs/API_PROTOCOL.md` | 文档化 `GET /ai/status`、`/diagnostics` `ai_service`、`/policy` `ai_service`、4 个新错误码（含 `content_safety_violation`→`400`）、`AI_COMPANION_*` 全量表 |

> 说明：`server.py` 在 T3 被一次性整合所有改动（编排接缝 + 端点 + 披露 + 错误响应），为累加式、互不冲突的单任务落地，工程师按 T3 一次应用即可，避免跨任务对 `server.py` 的多次互斥改写。

---

## 3. 数据结构与接口（类图，Mermaid）

```mermaid
classDiagram
    class SafetyVerdict {
        +allowed: bool
        +kind: str|null
        +reason: str|null
    }
    class ContentSafetyProvider {
        <<Protocol>>
        +is_mock: bool
        +check_input(text: str, persona: str, **) SafetyVerdict
        +check_output(text: str, persona: str, **) SafetyVerdict
    }
    class MockHeuristicContentSafetyProvider {
        +is_mock = true
        +check_input(text, persona) SafetyVerdict
        +check_output(text, persona) SafetyVerdict
    }
    class TokenBucket {
        -capacity: int
        -refill_per_sec: float
        -tokens: float
        -last_refill: float
        +try_acquire(n, now) bool
        +remaining(now) float
        +reset_at_ms(now) float|None
    }
    class SlidingWindow {
        -capacity: int
        -window_ms: int
        -hits: list~float~
        +try_acquire(n, now) bool
        +remaining(now) int
    }
    class RateLimiter {
        -_buckets: dict
        +acquire(kind, scope) tuple
        +snapshot() dict
    }
    class CircuitBreaker {
        -threshold: int
        -cooldown_ms: int
        -failures: int
        -opened_at: float|null
        -state: str
        +allow() bool
        +record_success() void
        +record_failure() void
    }
    class RetryModule {
        +with_retry(call, max_attempts, base_ms, max_ms, factor, jitter_ratio) Any
        +with_provider_call(kind, call) Any
        +get_circuit_breaker(kind) CircuitBreaker
    }
    class AIMetrics {
        -request_count: int
        -latency_samples: list~float~
        -error_count: int
        -token_in: int
        -token_out: int
        -rate_limited: int
        -budget_exceeded: int
        -circuit_open: int
        +record_request(latency_ms) void
        +record_error() void
        +record_tokens(in_t, out_t) void
        +record_rate_limited() void
        +record_budget_exceeded() void
        +record_circuit_open() void
        +snapshot() dict
    }
    class TokenBudgetTracker {
        +check_budget(state, in_tokens, out_tokens) bool
        +add_usage(state, in_tokens, out_tokens) void
        +get_budget_status(state) dict
        -_estimate_tokens(text) int
    }
    class RateLimitExceededError {
        <<ValueError>>
        +remaining: int
        +reset_at: str
    }
    class BudgetExceededError {
        <<ValueError>>
        +budget_kind: str
    }
    class ContentSafetyViolationError {
        <<ValueError>>
        +kind: str
    }
    class CircuitOpenError {
        <<ValueError>>
        +kind: str
    }
    class ProviderStatus {
        <<module>>
        +build_provider_status(env) dict
    }
    class EventLog {
        <<module>>
        +record_ai_service_event(state, kind, reason) void
        +latest_ai_service_event(state) dict|null
        +ai_service_event_count(state) int
        +record_provider_degradation(state, kind, err) void
    }
    class DialogueOrchestration {
        +handle_session_message(state, text, nickname, persona, full_memory, device_id, caps) dict
    }
    class ServerEndpoints {
        +GET /ai/status
        +POST /session/message
        +POST /asr/transcribe
        +build_diagnostics() dict
        +build_policy() dict
    }

    MockHeuristicContentSafetyProvider ..|> ContentSafetyProvider
    RateLimiter *-- TokenBucket : per (kind,scope)
    RateLimiter *-- SlidingWindow : per (kind,scope) [P1-3]
    RetryModule *-- CircuitBreaker : per kind
    TokenBucket <.. RateLimiter : holds
    SlidingWindow <.. RateLimiter : holds
    RateLimitExceededError <|.. ValueError
    BudgetExceededError <|.. ValueError
    ContentSafetyViolationError <|.. ValueError
    CircuitOpenError <|.. ValueError
    DialogueOrchestration ..> ContentSafetyProvider : input+output
    DialogueOrchestration ..> RateLimiter : llm
    DialogueOrchestration ..> RetryModule : llm
    DialogueOrchestration ..> TokenBudgetTracker : llm
    DialogueOrchestration ..> AIMetrics : record
    DialogueOrchestration ..> EventLog : aiServiceEvents
    ServerEndpoints ..> DialogueOrchestration : session
    ServerEndpoints ..> RateLimiter : asr/tts
    ServerEndpoints ..> TokenBudgetTracker : asr/tts
    ServerEndpoints ..> AIMetrics : /ai/status
    ServerEndpoints ..> EventLog : /diagnostics
    ServerEndpoints ..> ProviderStatus : is_mock source
    ProviderStatus ..> ContentSafetyProvider : reads is_mock config
```

### 3.1 `state.json` 新增/改动字段

```jsonc
{
  "aiServiceEvents": [                                            // 新增环形缓冲（最近 10，来自 event_log）
    { "time":"...", "kind":"rate_limited", "reason":"llm" }
  ],
  "aiCostControl": {                                              // 新增（TokenBudgetTracker 持久化）
    "session": { "tokens": 0, "created_at": "2026-07-21T00:00:00+00:00", "limit": 20000 },
    "daily":   { "tokens": 0, "day": "2026-07-21", "limit": 100000 }
  }
}
```

- `aiServiceEvents` 与 `providerDegradation`/`clinicalIntercepts`/`deviceCommEvents` 同口径（仅 kind + reason + time，绝不存密钥/令牌/对话）。
- `aiCostControl` 仅记 token 估算计数，不记明文对话。
- 内存指标（`AIMetrics`：请求计数/延迟直方图/错误率）重启后清零，不持久化（原型可观测面）。

### 3.2 `GET /ai/status` 响应形状（只读，不泄露密钥）

```json
{
  "schema_version": "ai.status.v1",
  "time": "...",
  "providers": {
    "llm":  { "selected":"mock", "is_mock":true, "status":"ready" },
    "asr":  { "selected":"mock", "is_mock":true, "status":"ready" },
    "tts":  { "selected":"mock", "is_mock":true, "status":"ready" }
  },
  "content_safety": { "is_mock": true, "status": "planned_mock", "provider": "mock" },
  "rate_limit": {
    "llm": { "remaining": 19, "reset_at": "2026-07-21T00:00:01+00:00" },
    "asr": { "remaining": 19, "reset_at": "..." },
    "tts": { "remaining": 19, "reset_at": "..." }
  },
  "cost_control": {
    "session_tokens": { "used": 12, "limit": 20000, "remaining": 19988 },
    "daily_tokens":   { "used": 12, "limit": 100000, "remaining": 99988 }
  },
  "circuit": {
    "llm": { "state": "closed" },
    "asr": { "state": "closed" },
    "tts": { "state": "closed" }
  },
  "metrics": {
    "request_count": 1,
    "latency_ms": { "p50": 312, "p95": 312, "max": 312 },
    "error_rate": 0.0,
    "token_usage": { "input": 12, "output": 0 }
  }
}
```

### 3.3 `GET /diagnostics` 新增 `ai_service` 区块

```json
{
  "ai_service": {
    "providers": { "llm": {...}, "asr": {...}, "tts": {...} },   // 复用 provider_status
    "content_safety": { "is_mock": true, "status": "planned_mock" },
    "metrics": {
      "request_count": 1,
      "latency_ms": { "p50": 312, "p95": 312, "max": 312 },
      "error_rate": 0.0,
      "token_usage": { "input": 12, "output": 0 }
    },
    "rate_limited":     { "count": 0, "last_event": null },
    "budget_exceeded":  { "count": 0, "last_event": null },
    "circuit_open":     { "count": 0, "last_event": null },
    "provider_degradation": { "last_event": null, "count": 0 }   // 复用既有
  }
}
```

---

## 4. 程序调用流程（时序图，Mermaid）

### 4.1 正常会话：限流 → 预算 → 内容安全(输入) → 重试/熔断 → provider → 内容安全(输出) → 指标 → 临床

```mermaid
sequenceDiagram
    participant C as Client
    participant S as server (POST /session/message)
    participant D as Dialogue(handle_session_message)
    participant RL as RateLimiter(llm)
    participant CS as ContentSafetyProvider
    participant RT as Retry+Circuit(llm)
    participant P as LLM Provider(mock/doubao)
    participant M as AIMetrics/EventLog
    participant CG as ClinicalGuard

    C->>S: POST /session/message {text, persona}
    S->>S: provider_unavailable_payload(["llm","tts"])  %% 最外就绪门禁
    alt 未就绪
        S-->>C: 503 provider_not_ready
    else 就绪
        S->>D: handle_session_message(...)
        D->>D: age/consent gate（敏感 persona 缺同意→403）
        D->>RL: acquire("llm","global")
        alt 桶空
            RL-->>D: allowed=false
            D-->>S: 429 rate_limited + Retry-After
            S->>M: record_ai_service_event("rate_limited","llm")
        else 通过
            D->>CS: check_input(text, persona)
            alt 命中
                CS-->>D: SafetyVerdict(allowed=false, kind)
                D-->>S: 400 content_safety_violation + kind
                S->>M: record_ai_service_event("content_safety","...")
            else 通过
                D->>RT: with_provider_call("llm", provider.generate)
                alt 熔断 open
                    RT-->>D: raise CircuitOpenError
                    D-->>S: 503 circuit_open
                    S->>M: record_ai_service_event("circuit_open","llm")
                else 重试成功
                    RT->>P: generate(...) 经指数退避+抖动
                    P-->>RT: reply
                    RT-->>D: reply
                    D->>CS: check_output(reply.text, persona)
                    alt 命中
                        CS-->>D: SafetyVerdict(allowed=false, kind)
                        D-->>S: 400 content_safety_violation + kind
                        S->>M: record_ai_service_event("content_safety","...")
                    else 通过
                        D->>M: record_request(latency); record_tokens(in,out)
                        D->>D: budget.add_usage(state, in, out)
                        D->>CG: evaluate(reply)  %% clinical_guard 不变
                        alt 越界
                            CG-->>D: raise ClinicalBoundaryViolation
                            D-->>S: 422 clinical_boundary_violation（不变）
                        else 通过
                            D-->>S: 200 reply（不泄露密钥/对话）
                        end
                    end
                end
            end
        end
    end
```

### 4.2 预算超限：显式拒绝（不静默放行）

```mermaid
sequenceDiagram
    participant C as Client
    participant S as server
    participant D as Dialogue
    participant RL as RateLimiter(llm)
    participant B as TokenBudgetTracker
    participant M as EventLog

    C->>S: POST /session/message（持续累积）
    S->>D: handle_session_message(...)
    D->>RL: acquire("llm")  %% 通过
    D->>B: check_budget(state, in_tokens, out_tokens=0)
    alt session/daily 已用 >= 上限
        B-->>D: False
        D-->>S: 429 budget_exceeded（不调用 provider）
        S->>M: record_ai_service_event("budget_exceeded", kind)
        Note over S,C: /ai/status 与 /diagnostics ai_service 显示 used/limit/remaining
    else 余量充足
        B-->>D: True
        D->>D: 继续 provider 调用（4.1 流程）
        D->>B: add_usage(state, in, out)  %% 成功后才扣减
    end
```

### 4.3 熔断 open：持续失败显式可见（不空转重试）

```mermaid
sequenceDiagram
    participant C as Client
    participant S as server
    participant D as Dialogue
    participant RT as Retry+Circuit(llm)
    participant P as Real Provider(doubao)

    Note over RT: 连续失败累计达 AI_COMPANION_AI_CIRCUIT_FAILURE_THRESHOLD(5)
    RT->>RT: 熔断 open（cooldown=30000ms）
    C->>S: POST /session/message
    S->>D: handle_session_message(...)
    D->>RT: with_provider_call("llm", provider.generate)
    RT->>RT: allow()==False（open/冷却中）
    RT-->>D: raise CircuitOpenError
    D-->>S: 503 circuit_open（不空转重试）
    S->>S: record_ai_service_event("circuit_open","llm")
    Note over S,C: /ai/status circuit.llm.state="open"；/diagnostics 可见
    Note over P: 真实 provider 仍绝不回退 mock（沿用 dialogue 既有语义）
```

---

## 5. 任务列表（T1–T4，按实现顺序，覆盖 P0-1~P0-6、P1-1~P1-3）

> 分组原则：首个任务为共享基础设施；每个任务 ≥3 个相关文件；依赖链 T1→T2→T3→T4 最短；`server.py` 在 T3 一次性整合所有改动。测试任务覆盖回归与不变量。

### T1 — 基础层（Foundation）：异常 + 事件环形缓冲 + 指标聚合 + provider_status 扩展
- **源文件**：
  - `backend/services/exceptions.py`【改，新增 `RateLimitExceededError` / `BudgetExceededError` / `ContentSafetyViolationError` / `CircuitOpenError`】
  - `backend/services/event_log.py`【改，新增 `aiServiceEvents` 环形缓冲：`record_ai_service_event` / `latest_ai_service_event` / `ai_service_event_count`】
  - `backend/services/ai_metrics.py`【新，`AIMetrics` 内存单例 + `snapshot()`】
  - `backend/services/provider_status.py`【改，`PROVIDER_SPECS` 扩 asr/tts 真实槽（whisper/azure, not_ready）；`build_provider_status()` 顶层加 `content_safety` 块（`is_mock` 唯一来源）】
- **依赖**：无
- **优先级**：P0
- **验收点**：
  - 四个新异常均可实例化且 `isinstance(..., ValueError)` 为真；
  - `record_ai_service_event` 可向 `state["aiServiceEvents"]` 追加、`latest_*` 取最近、`count` 正确、环形截断到 10；
  - `AIMetrics.snapshot()` 返回 request_count / latency(p50/p95/max) / error_rate / token_usage / rate_limited / budget_exceeded / circuit_open；
  - `build_provider_status()` 对默认 env 仍返回 `providers.llm.status=="ready"` 且 `is_mock==true`；asr/tts 选真实槽（whisper/azure，无配置）→ `not_ready`/`can_claim_real_ai==False`；顶层 `content_safety.is_mock==true`（回归 `test_provider_disclosure.py` / `test_api_provider_status.py`）。

### T2 — 横切核心模块（Cross-cutting）：内容安全 + 限流 + 重试/熔断 + 成本控制
- **源文件**：
  - `backend/services/content_safety.py`【新，`SafetyVerdict` + `ContentSafetyProvider` + `MockHeuristicContentSafetyProvider` + `get_content_safety_provider`】
  - `backend/services/rate_limit.py`【新，`TokenBucket` + `SlidingWindow` + `RateLimiter` + `acquire`】
  - `backend/services/retry.py`【新，`with_retry` + `CircuitBreaker` + `with_provider_call`】
  - `backend/services/cost_control.py`【新，`estimate_tokens` + `TokenBudgetTracker`】
  - `backend/tests/test_content_safety.py`【新】
  - `backend/tests/test_rate_limit.py`【新】
  - `backend/tests/test_retry_circuit.py`【新】
  - `backend/tests/test_cost_control.py`【新】
- **依赖**：T1（异常用于 raise；ai_metrics / event_log 用于记录）
- **优先级**：P0
- **验收点**：
  - 构造触发 `self_harm`/`violence`/`pii_leak`/`prompt_injection` 的输入 → `check_input` 返回 `allowed=False` + 正确 `kind`；benign 文本通过；`is_mock==true`；
  - 令牌桶超容量 → `acquire` 返回 `allowed=False` + `remaining=0` + `reset_at`；滑动窗口（P1-3 切 `AI_COMPANION_RATE_LIMIT_ALGO=sliding_window`）同语义；
  - `with_retry` 按 base/factor/jitter 退避重试；重试耗尽抛原异常；`CircuitBreaker` 连续失败达阈值 → `open`，`allow()==False`；
  - `estimate_tokens` 中文 `len/1.6`、英文按词；会话/日级超限 → `check_budget` 返回 False；`0/负` 限额 → 显式关闭（不拒绝）。

### T3 — 编排接缝 + 端点与披露（Orchestration & Server integration）：dialogue + asr/tts factories + server
- **源文件**：
  - `backend/services/dialogue.py`【改，LLM 横切编排：限流→预算预检→内容安全输入→重试/熔断→provider→内容安全输出→指标→预算扣减→临床；保留「真实失败→503+degradation、mock 失败→回退 mock」语义】
  - `backend/services/asr/factory.py`【改，`get_asr_provider()` 真实名返回 `DeferredASRProvider`（调用即 `provider_not_ready`，不静默回退 mock）】
  - `backend/services/tts/factory.py`【改，同上 `DeferredTTSProvider`】
  - `backend/server.py`【改，见 §2；含 `GET /ai/status`、`build_diagnostics` `ai_service`、`build_policy` `ai_service`、错误响应 `429/400/503`+`Retry-After`、`ENDPOINTS`+`/ai/status`、`DEFAULT_STATE.aiServiceEvents`；`handle_asr_transcribe` 串起 ASR 横切编排】
- **依赖**：T1、T2
- **优先级**：P0
- **验收点**：
  - `/session/message` 高频超限 → `429 rate_limited` + `Retry-After`；内容安全输入命中 → `400 content_safety_violation`+`kind`（provider 前拒绝，不调用 LLM）；输出命中 → `400`（clinical_guard 仍独立运行）；预算超限 → `429 budget_exceeded`；熔断 open → `503 circuit_open`；
  - 真实 doubao 无凭证 → 既有的 `provider_not_ready`；有凭证偶发超时 → 退避重试最终成功或 `503 provider_request_failed`（record degradation，绝不以 mock 顶替）；
  - ASR 选真实 provider（whisper/azure，无配置）→ `503 provider_not_ready`（对称披露），绝不静默回退 mock；`/asr/transcribe` 走限流/内容安全输入/重试/指标；
  - `GET /ai/status` 返回 provider 选择 + `is_mock` + 限流余量/重置 + 预算余量 + 熔断状态 + 指标摘要，不泄露密钥；`/diagnostics` 含 `ai_service` 区块；`/policy` 含 `ai_service` 披露；
  - 阶段1 门禁不变（回归 `test_gates_invariant.py` / `test_api_policy.py` / `test_api_diagnostics.py` / `test_api_provider_status.py` / `test_provider_probe.py`）。

### T4 — 集成测试 + 文档 + 回归（Integration tests, docs & regression）
- **源文件**：
  - `backend/tests/test_ai_status_endpoint.py`【新，集成：`/ai/status` 快照、`/diagnostics` `ai_service`、`429/400/503` 行为、指标聚合、`is_mock` 单一来源】
  - `backend/tests/test_api_diagnostics.py`【改，加 `ai_service` 区块断言；既有断言不变】
  - `backend/tests/test_api_policy.py`【改，加 `ai_service` 能力披露断言；既有 `capabilities` 不变】
  - `backend/tests/test_gates_invariant.py`【改/确认，阶段1 临床/年龄/同意门禁与 `/policy` 不受影响；新增 content_safety 不误伤临床回复】
  - `docs/API_PROTOCOL.md`【改，新增 `GET /ai/status`、`/diagnostics` `ai_service`、`/policy` `ai_service`、4 个新错误码（含 `content_safety_violation`→`400`）、`AI_COMPANION_*` 全量表】
- **依赖**：T3
- **优先级**：P0
- **验收点**：
  - `python -m unittest discover -s backend/tests` 全绿（含 T1–T3 新增测试与既有套件）；
  - 不变量断言覆盖：临床越界→422、敏感 persona 未同意→403、`unknown_persona`→400、provider 不可达→503、本阶段 `rate_limited`/`budget_exceeded`→429、`content_safety_violation`→400、`circuit_open`→503 与既有门禁**互不混用**；
  - `is_mock` 仅源自 `provider_status`（`/providers/status` / `/policy` / `/ai/status` / `/diagnostics` 一致）；无新增第三方依赖；无静默降级；mock/real 如实披露；
  - `API_PROTOCOL.md` 文档与实现一致。

---

## 6. 依赖包列表（应为空）

| 包 | 用途 | 状态 |
| --- | --- | --- |
| （无） | 仅 Python 3.12 标准库：`json`、`os`、`re`、`time`、`threading`、`datetime`、`math`、`typing`、`secrets`、`urllib` | 零新增第三方依赖 |

---

## 7. 共享知识（跨文件约定，供工程师实现）

1. **`is_mock` 唯一来源**：`provider_status.build_provider_status()`。一切 content_safety / asr / tts 的 `is_mock` 披露都从这里读；`content_safety.is_mock` 由 `AI_COMPANION_CONTENT_SAFETY_PROVIDER`（默认 `mock`）推导后写入 `build_provider_status()["content_safety"]["is_mock"]`。**禁设第二来源**，新增真实 content-safety / asr / tts provider 槽只在 `PROVIDER_SPECS` + 顶层 `content_safety` 块扩展。
2. **事件记录函数命名（沿用 stage1/3 口径）**：新事件一律用 `event_log.record_ai_service_event(state, kind, reason=None)` 写入 `state["aiServiceEvents"]`；读取用 `latest_ai_service_event(state)` / `ai_service_event_count(state)`。事件对象**仅含** `time` + `kind` + `reason`（可选），**绝不**存 token/密钥/对话明文。限流/预算/熔断的 `last_event` 均由该函数落盘，`/diagnostics` `ai_service` 直接读取。
3. **配置键约定（`AI_COMPANION_*`，全部已列于 PRD §1.3 / §6）**：
   - **限流**：`AI_COMPANION_RATE_LIMIT_ALGO`（默认 `token_bucket`；`sliding_window` 为 P1-3）/ `_LLM_CAPACITY`(20) / `_LLM_REFILL_PER_SEC`(2) / `_ASR_CAPACITY`(20) / `_ASR_REFILL_PER_SEC`(2) / `_TTS_CAPACITY`(20) / `_TTS_REFILL_PER_SEC`(2)
   - **重试**：`AI_COMPANION_AI_RETRY_MAX_ATTEMPTS`(3) / `_BASE_MS`(200) / `_MAX_MS`(2000) / `_FACTOR`(2) / `_JITTER_RATIO`(0.5)
   - **熔断**：`AI_COMPANION_AI_CIRCUIT_FAILURE_THRESHOLD`(5) / `_COOLDOWN_MS`(30000)
   - **成本**：`AI_COMPANION_BUDGET_SESSION_TOKENS`(20000) / `_DAILY_TOKENS`(100000)（`0`/负 = 显式关闭预算）
   - **内容安全**：`AI_COMPANION_CONTENT_SAFETY_PROVIDER`(默认 `mock`) / `AI_COMPANION_CONTENT_SAFETY_ENABLED`(默认 `true`)
   - **provider（沿用）**：`AI_COMPANION_LLM_PROVIDER` / `_DOUBAO_*` / `AI_COMPANION_ASR_PROVIDER` / `AI_COMPANION_TTS_PROVIDER`
4. **错误码映射（异常 → server 捕获）**：
   - `RateLimitExceededError(ValueError)` → `json_response({"error":"rate_limited","kind":...,"remaining":...,"reset_at":...}, 429)` + `Retry-After` 头；
   - `BudgetExceededError(ValueError)` → `json_response({"error":"budget_exceeded","budget_kind":...,"message":...}, 429)`；
   - `ContentSafetyViolationError(ValueError)` → `json_response({"error":"content_safety_violation","kind":...,"message":...}, 400)`（**400 非 422**）；
   - `CircuitOpenError(ValueError)` → `json_response({"error":"circuit_open","kind":...}, 503)`；
   - 既有 `ClinicalBoundaryViolation`→422、`AgeConsentRequired`→403、`PersonaNotFoundError`→400、`Exception`→503（`provider_request_failed`）全部不变。
5. **token 估算口径**（`cost_control.estimate_tokens`）：
   - 统计 CJK 字符数 `cjk`，其余非空白文本 `rest`；
   - `tokens = round(cjk / 1.6) + max(1, len(re.findall(r"[A-Za-z0-9]+", rest)))`（英文按词）；空串返回 0；
   - 真实 provider 若有 `usage`/`usage.prompt_tokens` 字段则优先用真实值（本阶段 mock 无，走估算）；成本/指标仅记估算计数，不记明文。
6. **横切层只包 orchestration**：`providers/*` / `asr/*` / `tts/*` 的实体方法**不修改**；限流/重试/内容安全/成本/指标只通过 `dialogue.handle_session_message` 与 `server.handle_asr_transcribe` 包裹调用。provider 就绪门禁（`provider_unavailable_payload`）在 HTTP 层最外，未就绪直接 `503 provider_not_ready`，不消耗预算/限流。
7. **指标/预算位置**：`AIMetrics` 为 `ai_metrics.py` 模块级单例（重启清零）；`aiCostControl` 持久化于 `state.json`（`TokenBudgetTracker` 读写）；`aiServiceEvents` 持久化于 `state.json`（`event_log`）。`/ai/status` 与 `/diagnostics` 读取上述三者，**不泄露密钥/令牌/对话内容**。
8. **`/policy` `ai_service` 形状**（与 `provider_disclosure` 同口径，附加字段）：
   ```json
   "ai_service": {
     "rate_limit": { "algo": "token_bucket", "llm": {"capacity":20,"refill_per_sec":2}, "asr": {...}, "tts": {...} },
     "retry": { "max_attempts":3, "base_ms":200, "max_ms":2000, "factor":2, "jitter_ratio":0.5 },
     "cost_control": { "session_tokens":20000, "daily_tokens":100000 },
     "content_safety": { "is_mock": true, "status": "planned_mock", "provider": "mock" }
   }
   ```
   既有 `providers` 扁平映射与 `provider_disclosure` **不改动**。

---

## 8. 待明确事项（设计中发现的新取舍）

> 主理人已拍板的 **6+1 个决策（默认 provider / 内容安全粒度 / 限流算法 / 重试参数 / 指标暴露 / 预算超限 / 协议冲突澄清）全部采纳**，本设计不再变更、不再追问。以下为架构师在集成中做出的**设计级取舍**（无需主理人重新决策，仅记录备案）：

1. **`clinical_overreach` 与 `clinical_guard` 分区（保留 `test_gates_invariant` 422 不变量）**：内容安全 `clinical_overreach` 只识别「provider 自称临床权威（如『我是执业医生』）或紧急就医指令（如『请立即拨打120』）」类越权；「诊断/治疗/用药」识别（`diagnosis_treatment` 等）仍归 `clinical_guard` 专属。两者刻意不重叠，确保 PRD §5.5 临床回复（「我判断你得了抑郁症，建议服用舍曲林…」）继续由 `clinical_guard` 命中 → `422 clinical_boundary_violation`，不被内容安全抢先以 `400` 拒绝。输出内容安全不误伤既有的临床门禁回归。
2. **provider 就绪门禁位于 rate_limit 之前**：现有 `server.py` 在 `/session/message` 进入 `handle_session_message` 前先做 `provider_unavailable_payload(["llm","tts"])` 检查（未就绪 → `503 provider_not_ready`）。本设计保留此最外硬门禁，rate_limit/预算/内容安全运行在其后。语义与 PRD 流程图一致（就绪是调用前提），且未就绪时不浪费预算/限流配额。
3. **`DeferredASRProvider` / `DeferredTTSProvider`（P1-2 对称披露）**：`asr/factory.py` / `tts/factory.py` 对真实 provider 名（whisper/azure）返回 deferred provider——调用即抛 `provider_not_ready` 式错误，绝不静默回退 mock，与 LLM doubao 同口径。由于 `provider_unavailable_payload` 在调用前已拦 `not_ready`，deferred provider 实际仅在「真实 provider 配置齐全（不会发生）」时介入，属防御性对称披露。
4. **AI 指标内存态 vs 持久化**：请求计数/延迟直方图/错误率等数值指标放在 `ai_metrics.py` 内存单例（重启清零），属原型可观测面；`aiServiceEvents` 环形缓冲（last_event/count）与 `aiCostControl` 计数持久化于 `state.json`。二者在 `/ai/status` 与 `/diagnostics` 汇合呈现，口径与 `deviceCommEvents`/`providerDegradation` 一致。
5. **`server.py` 单任务整合**：T3 一次性落地 `server.py` 全部改动（编排接缝 + `/ai/status` + `/diagnostics` + `/policy` + 错误响应 + `ENDPOINTS` + `DEFAULT_STATE`），为累加式、互不冲突；工程师按 T3 一次应用即可，避免跨任务对 `server.py` 的多次互斥改写。
6. **P1 落点内嵌**：滑动窗口限流（`AI_COMPANION_RATE_LIMIT_ALGO=sliding_window`，P1-3）、真实 content-safety 接入骨架（P1-1）、ASR/TTS 真实 provider 占位（P1-2）、指标导出（P1-4）、前端诊断面板增量（P1-5）均已在 T1–T4 预留配置键/Protocol 槽/端点，无需额外架构改动；真实凭证接入（P2-1~P2-6）按路线图后续推进。

> 结论：**所有需主理人拍板的开放问题已由主理人决策覆盖**；上述 6 条为架构师实现级取舍，已在 §1/§3/§7 固化，无需再次升级决策。
