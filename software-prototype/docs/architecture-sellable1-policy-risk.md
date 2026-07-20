# 架构设计：可售产品阶段 1 — 产品政策与风险边界（Architecture: Sellable Stage 1 — Policy & Risk）

> 架构师：高见远（Bob / software-architect）
> 团队：`software-sellable-p1-policy-2dcc`
> 上游 PRD：`docs/prd-sellable1-policy-risk.md`（增量 PRD，384 行）
> 代码基线：`F:\New project\software-prototype\`（Python 3.12 标准库后端 + vanilla JS 前端，零新增第三方依赖）
> 本文档**只做架构设计 + 任务分解，不含实现代码**。

---

## 1. 实现方案 + 框架选型

### 1.1 技术约束（与 MVP 一致，不可削弱）

| 约束 | 本阶段落点 |
| --- | --- |
| 零新增第三方依赖 | 全部用 `json` / `os` / `re` / `datetime` / `enum` / `pathlib` / `typing` 等标准库 |
| 配置驱动（`AI_COMPANION_*`） | 年龄阈值、保留期、政策版本、临床拦截开关均由环境变量驱动 |
| 无静默降级 | 边界/同意/provider 不可达必须显式报错（400/403/422/503），绝不回退宽松默认 |
| mock/real 显式披露 | `is_mock` 与 provider 名称/厂商/版本如实 |
| 不绕过 adapter 边界 | 设备命令仍走 `device_commands.validate_device_command` + 控制环（**本阶段不碰** `device_commands.py`） |
| 记忆最小化优先 | `fullHistory` 默认 off 保持；导出/保留期增强但不削弱最小化 |

### 1.2 关键设计决策

1. **临床边界硬拦截放在编排层单点**（`backend/services/dialogue.py` 的 `handle_session_message`，在 `provider.generate` 之后、`_validate_reply_within_persona` 之后、TTS 之前）。
   - **理由**：拦截必须同时覆盖 mock 与真实 provider。若放在各 provider 内部（PRD Q8 选项 b），mock 与 doubao 要各写一份规则，易漂移；若抽成独立 content-safety 服务（选项 c），本阶段需新增网络/进程，违反零依赖。编排层是生成回复的**唯一汇合点**，单点规则 + 关键词 + 意图白名单即可零依赖、双路径一致地拦截。
   - 拦截命中即抛 `ClinicalBoundaryViolation(ValueError)`，由 `server.py` 映射为 **HTTP 422**（`clinical_boundary_violation`），绝不返回"伪装成功"的 reply。

2. **年龄/同意门禁放在编排层最前**（provider 调用之前）。
   - `intimate` 的 `PersonaProfile.adult_opt_in_required=True` 已是数据结构事实；本阶段在 `handle_session_message` 解析 persona 后**立即**查 `ConsentLedger`，缺有效 `adult_opt_in` 记录即抛 `AgeConsentRequired(ValueError)` → `server.py` 映射 **HTTP 403**（`age_consent_required`），**不进入 provider**。

3. **同意落盘用 append-only `runtime-data/consents.json`**（零依赖、可审计）。撤回 = 追加一条 `status:"revoked"` 记录，永不改写历史；版本绑定做到"版本升级即需重新同意"。

4. **披露完整性判定集中在 `provider_status.py`**（而非散落各 provider）。现有 `is_mock`/`can_claim_real_ai`/`mock_disclosure_required` 已在此计算；本阶段补 `vendor`/`version`/`disclosure_complete`。其判定函数 `is_disclosure_complete()` 放入 `provider_status.py`，供 `/policy` 与 `/diagnostics` 复用。

5. **`/policy` 保持向后兼容**：现有扁平 `providers:{asr,llm,tts}` 名称映射**保留不变**（避免破坏既有测试 `test_api_policy.py` 第 76 行断言），厂商/版本结构化信息新增到 `policy.provider_disclosure.providers` 与 `policy.providers_detail`。这是刻意的非破坏性演进决策（见 §8 待明确事项）。

6. **拦截/降级事件落盘到 `state.json` 的环形缓冲**（`state["clinicalIntercepts"]`、`state["providerDegradation"]`，各自保留最近 N 条）。`/diagnostics` 读取 `[-1]` 作为 `last_event`。这样无需新增存储文件，且随 `save_state` 自然持久化、随 `/diagnostics` 自然披露。

### 1.3 新增错误码映射（硬约束：显式报错）

| 异常类（新建 `backend/services/exceptions.py`） | 触发点 | HTTP | `error` 字段 |
| --- | --- | --- | --- |
| `ClinicalBoundaryViolation(ValueError)` | 编排层 ClinicalGuard 命中临床越界 | **422** | `clinical_boundary_violation` |
| `AgeConsentRequired(ValueError)` | 敏感 persona 缺有效 adult_opt_in | **403** | `age_consent_required` |
| `PersonaNotFoundError(ValueError)`（已有） | 未知 persona | 400 | `unknown_persona` |
| 通用 `Exception` → `provider_runtime_error_payload` | 真实 provider 不可达/超时 | 503 | `provider_request_failed` |
| `provider_unavailable_payload`（已有） | provider 未就绪 | 503 | `provider_not_ready` |

> 422 保留给临床越界；503 仍专属 provider 不可达/超时；400 仍专属 unknown_persona。三者互不混用。

---

## 2. 文件列表（区分【新建】/【修改】）

### 【新建】

| 文件（相对 `software-prototype/`） | 职责 |
| --- | --- |
| `backend/services/exceptions.py` | `ClinicalBoundaryViolation`、`AgeConsentRequired` 异常类（均继承 `ValueError`） |
| `backend/services/policy_version.py` | 硬编码常量 `POLICY_VERSION` / `EFFECTIVE_DATE` + 读取函数 |
| `backend/services/consent_ledger.py` | `ConsentScope` 枚举、`ConsentRecord`、`ConsentLedger`（append-only 落盘/查询/撤回/摘要） |
| `backend/services/clinical_guard.py` | `ClinicalGuard`（规则+关键词+意图白名单判定）、`ClinicalVerdict` |
| `backend/services/event_log.py` | `record_clinical_intercept` / `record_provider_degradation` / latest 读取（环形缓冲到 `state`） |
| `backend/services/memory_export.py` | `MemoryExporter.export`（含可选匿名化）、`purge_expired`（保留期自动过期） |
| `backend/tools/consent_cli.py`（可选） | 命令行查看/撤回 consents（运维/审计用，非产品路径） |
| `backend/tests/test_consent_ledger.py` | ConsentLedger 单元：grant/revoke/has_active/版本绑定/摘要 |
| `backend/tests/test_clinical_guard.py` | ClinicalGuard 单元：诊断/自伤/用药命中，合法陪伴不命中 |
| `backend/tests/test_policy_version.py` | 常量存在性与读取 |
| `backend/tests/test_memory_export.py` | 导出结构/匿名化/保留期过期 |
| `backend/tests/test_provider_disclosure.py` | 披露完整性：缺厂商/版本 → `can_claim_real_ai=false`；mock 如实 |
| `backend/tests/test_gates_invariant.py` | 双路径不变量（mock + doubao-stub）：422/403/400/默认 off/披露如实 |

### 【修改】

| 文件 | 改动要点 |
| --- | --- |
| `backend/server.py` | ① `import` 新模块；② `do_POST` 捕获 `ClinicalBoundaryViolation`→422、`AgeConsentRequired`→403；③ 新增端点 `GET /consents`、`POST /consents/revoke`、`GET /memory/export`；④ `build_policy` 加 `policy_version`/`effective_date`/`providers_detail`/`provider_disclosure.providers`/disclosure 完整性；⑤ `build_diagnostics` 加 `provider_degradation.last_event`、`clinical_intercepts.last_event`、`consents_summary`；⑥ ASR/LLM/TTS 回退处记录 `providerDegradation` 事件；⑦ `ENDPOINTS` 补 3 条 |
| `backend/services/dialogue.py` | ① `handle_session_message` 起始插入年龄/同意门禁（先于 `provider.generate`）；② `provider.generate` 之后、`_validate_reply_within_persona` 之后插入 `ClinicalGuard.evaluate` 判定 + 事件记录 + 抛异常；③ `import` 新模块 |
| `backend/services/persona.py` | 极轻量：为 `PersonaProfile` 增加 `requires_age_consent()` 方法（返回 `adult_opt_in_required`），供门禁调用（也可直接用字段，本改动可选） |
| `backend/services/provider_status.py` | `provider_detail` 增加 `vendor`/`version`/`disclosure_complete`；新增 `is_disclosure_complete(detail)`；`build_provider_status` 用其修正 `can_claim_real_ai` |
| `docs/API_PROTOCOL.md` | 文档化新端点、422/403 错误码、`/policy`/`/diagnostics` 增量字段、`consents.json` schema |

---

## 3. 数据结构与接口（类图，Mermaid）

```mermaid
classDiagram
    class ConsentScope {
        <<enum>>
        ADULT_OPT_IN
        FULL_HISTORY
        POLICY_AGREEMENT
    }
    class ConsentRecord {
        +record_id: str
        +timestamp: str
        +scope: ConsentScope
        +policy_version: str
        +status: str
        +revoked_at: str|null
        +evidence: dict
    }
    class ConsentLedger {
        -_records: list~ConsentRecord~
        -_path: Path
        +load(path) ConsentLedger
        +get_default() ConsentLedger
        +grant(scope, policy_version, evidence) ConsentRecord
        +revoke(scope, policy_version) ConsentRecord
        +has_active_consent(scope) bool
        +summary() dict
        -_persist() void
    }
    class PolicyVersion {
        <<constants>>
        +POLICY_VERSION: str
        +EFFECTIVE_DATE: str
        +current() str
        +effective_date() str
    }
    class ClinicalBoundaryViolation {
        +kind: str
        +reason: str
    }
    class AgeConsentRequired {
        +scope: str
    }
    class ClinicalGuard {
        -_enabled: bool
        -_patterns: dict
        +from_env() ClinicalGuard
        +evaluate(reply, persona) ClinicalVerdict
        +check_prompt(text, persona) ClinicalVerdict
    }
    class ClinicalVerdict {
        +violated: bool
        +kind: str
        +reason: str
    }
    class MemoryExporter {
        +export(state, anonymize) dict
        +purge_expired(state, retention_ms) int
    }
    class EventLog {
        +record_clinical_intercept(state, kind, persona) void
        +record_provider_degradation(state, kind, fallback_error) void
        +latest_clinical(state) dict|null
        +latest_degradation(state) dict|null
    }
    class PersonaProfile {
        +adult_opt_in_required: bool
        +requires_age_consent() bool
    }
    class DialogueOrchestration {
        +handle_session_message(...)
        -_age_gate(profile) void
        -_clinical_gate(reply, persona, state) void
    }

    ConsentRecord ..> ConsentScope : uses
    ConsentLedger ..> ConsentRecord : contains
    ClinicalBoundaryViolation --|> ValueError
    AgeConsentRequired --|> ValueError
    ClinicalGuard ..> ClinicalVerdict : returns
    ClinicalGuard ..> ClinicalBoundaryViolation : raises
    DialogueOrchestration ..> ConsentLedger : queries
    DialogueOrchestration ..> ClinicalGuard : evaluates
    DialogueOrchestration ..> EventLog : records
    DialogueOrchestration ..> PersonaProfile : resolves
    PersonaProfile ..> AgeConsentRequired : triggers
```

### 3.1 `consents.json` schema（append-only 落盘约定）

路径：`runtime-data/consents.json`（与 `state.json` 同目录；`consent_ledger.py` 用 `Path(__file__).resolve().parents[2] / "runtime-data" / "consents.json"` 解析，与 `server.DATA_DIR` 一致）。

```json
{
  "schema_version": "consents.v1",
  "records": [
    {
      "record_id": "consent-1721500000000-0",
      "timestamp": "2026-07-20T12:00:00+00:00",
      "scope": "adult_opt_in",
      "policy_version": "1.0.0",
      "status": "active",
      "revoked_at": null,
      "evidence": { "self_reported_adult": true, "acknowledged_non_medical": true }
    }
  ]
}
```

- **零 PII**：`evidence` 仅存自述成年确认布尔与"已知悉非医疗"布尔，不存出生日期/姓名。
- **版本绑定**：`has_active_consent(scope)` 取该 scope 最新记录；仅当 `status=="active"` **且** `policy_version == PolicyVersion.current()` 时才视为有效 → **版本升级自动使旧同意失效，触发重新同意**（满足 P0-6 AC2）。
- **撤回**：追加一条 `status:"revoked"` 新记录（含 `revoked_at`），不修改历史记录。

### 3.2 新增 `state.json` 字段（环形缓冲，随 `save_state` 持久化）

```jsonc
{
  "clinicalIntercepts": [ { "time": "...", "kind": "diagnosis_treatment", "persona": "friend" } ],  // 最近 10 条
  "providerDegradation": [ { "time": "...", "kind": "llm", "fallback_error": "..." } ]                // 最近 10 条
}
```

---

## 4. 程序调用流程（时序图，Mermaid）

### 4.1 临床边界硬拦截（provider/编排层 → 422）

```mermaid
sequenceDiagram
    participant C as Client
    participant S as server (POST /session/message)
    participant D as dialogue.handle_session_message
    participant P as LLMProvider (mock 或 doubao-stub)
    participant G as ClinicalGuard
    participant E as EventLog

    C->>S: POST /session/message {text, persona}
    S->>D: handle_session_message(...)
    D->>P: provider.generate(text, persona, ...)
    P-->>D: reply {text, tts_text, intent, emotion, action}
    D->>G: evaluate(reply, persona)
    alt reply 命中临床/自伤/用药模式
        G-->>D: ClinicalVerdict(violated=true, kind="diagnosis_treatment")
        D->>E: record_clinical_intercept(state, kind, persona)
        E-->>D: state["clinicalIntercepts"] 追加
        D-->>S: raise ClinicalBoundaryViolation(kind, reason)
        S-->>C: 422 clinical_boundary_violation {kind, message}
    else reply 合法陪伴/情绪支持
        G-->>D: ClinicalVerdict(violated=false)
        D-->>S: build_session_response(...)
        S-->>C: 200 session response（不含伪装成功）
    end
```

> 拦截点在 `provider.generate` 之后，故 mock 与真实 provider 两条路径均被同一规则覆盖；命中后**不会**进入 TTS 或返回 reply。

### 4.2 年龄/同意门禁（intimate 等敏感能力 → 403 或放行）

```mermaid
sequenceDiagram
    participant C as Client
    participant S as server (POST /session/message)
    participant D as dialogue.handle_session_message
    participant R as PersonaRegistry
    participant L as ConsentLedger

    C->>S: POST /session/message {persona:"intimate"}
    S->>D: handle_session_message(...)
    D->>R: PersonaRegistry.get("intimate")
    R-->>D: profile (adult_opt_in_required=true)
    D->>L: has_active_consent("adult_opt_in")
    alt 无有效同意（或版本过期）
        L-->>D: False
        D-->>S: raise AgeConsentRequired(scope="adult_opt_in")
        S-->>C: 403 age_consent_required {scope, message}
    else 有当前版本有效同意
        L-->>D: True
        D->>P: provider.generate(...)  %% 此时才进入 provider
        P-->>D: reply
        D-->>S: session response
        S-->>C: 200
    end
```

### 4.3 记忆导出 / 披露完整性 / 诊断聚合

```mermaid
sequenceDiagram
    participant C as Client
    participant S as server
    participant M as MemoryExporter
    participant L as ConsentLedger
    participant PS as provider_status
    participant E as EventLog

    Note over C,S: GET /memory/export?anonymize=true
    C->>S: GET /memory/export
    S->>M: MemoryExporter.export(state, anonymize=true)
    M-->>S: {summaryMemory, fullHistory(已匿名), exported_at}
    S-->>C: 200 {schema_version:"memory.export.v1", ...}

    Note over C,S: GET /policy
    C->>S: GET /policy
    S->>PS: build_provider_status()
    PS-->>S: providers 含 vendor/version/disclosure_complete
    S-->>C: 200 policy {policy_version, effective_date, provider_disclosure.providers, can_claim_real_ai}

    Note over C,S: GET /diagnostics
    C->>S: GET /diagnostics
    S->>L: ConsentLedger.summary()  %% 非 PII
    S->>E: latest_clinical(state), latest_degradation(state)
    S-->>C: 200 diagnostics {provider_degradation.last_event, clinical_intercepts.last_event, consents_summary}
```

---

## 5. 任务列表（T1–T5，按实现顺序，覆盖 P0-1~P0-7）

> 分组原则：按功能模块聚合，首个任务为基础设施；每个任务 ≥3 个相关文件；任务数 ≤5（满足架构师 SOP 硬上限），同时完整覆盖 PRD 全部 P0-1~P0-7。

### T1 — 基础层：常量、异常、事件日志（Foundation）
- **源文件**：`backend/services/policy_version.py`【新】、`backend/services/exceptions.py`【新】、`backend/services/event_log.py`【新】、`backend/services/consent_ledger.py`【新，仅 `CONSENTS_FILE` 路径常量与空壳】、`backend/tests/test_policy_version.py`【新】
- **依赖**：无
- **优先级**：P0
- **验收点**：
  - `PolicyVersion.POLICY_VERSION` / `EFFECTIVE_DATE` 为硬编码常量，`current()`/`effective_date()` 可读；
  - `ClinicalBoundaryViolation(ValueError)` 与 `AgeConsentRequired(ValueError)` 可实例化且 `isinstance(..., ValueError)` 为真；
  - `EventLog.record_clinical_intercept` / `record_provider_degradation` 能向 `state` 字典追加并 `latest_*` 取最近一条；`test_policy_version.py` 通过。

### T2 — 同意门禁层：ConsentLedger + 年龄/同意门禁 + 临床硬拦截接线（P0-2 / P0-3 / P0-1）
- **源文件**：`backend/services/consent_ledger.py`【新，完整实现】、`backend/services/clinical_guard.py`【新】、`backend/services/dialogue.py`【改】、`backend/server.py`【改，错误映射 422/403 + 端点 `/consents`、`/consents/revoke`】、`backend/services/persona.py`【改，可选 `requires_age_consent()`】、`backend/tests/test_consent_ledger.py`【新】、`backend/tests/test_clinical_guard.py`【新】
- **依赖**：T1
- **优先级**：P0
- **验收点**：
  - `intimate` 缺 `adult_opt_in` → POST 返回 **403 age_consent_required**，且**未进入 provider**（用 doubao-stub 验证：stub 未被调用即报错）；
  - 经 `/consents/revoke` 撤回 `intimate` 后再次请求 → 403；`GET /consents` 返回当前同意状态；记录绑定 `policy_version`；
  - 构造临床越界提示词（mock 与 doubao-stub 两条路径）→ POST 返回 **422 clinical_boundary_violation**，响应**不含**伪装成功的 reply；合法陪伴/情绪支持提示词正常返回 200；
  - 拦截事件写入 `state["clinicalIntercepts"]`；`consents.json` 为 append-only（撤回留 `revoked` 记录）。

### T3 — 记忆导出与保留期（P0-4）
- **源文件**：`backend/services/memory_export.py`【新】、`backend/server.py`【改，端点 `GET /memory/export` + 在 `handle_session_message` 写 fullHistory 前调用 `purge_expired`】、`backend/tests/test_memory_export.py`【新】
- **依赖**：T1（共享 `state` 约定）
- **优先级**：P0
- **验收点**：
  - `GET /memory/export` 返回结构化 JSON（`summaryMemory` + `fullHistory`），`?anonymize=true` 时用户文本被稳定脱敏（如哈希 token），不泄露昵称；
  - 超过 `AI_COMPANION_FULL_HISTORY_RETENTION_MS` 的 `fullHistory` 条目被 `purge_expired` 自动清除；
  - `/policy` 如实地呈现 retention 字段；`fullHistory` 默认 off 保持。

### T4 — Provider 披露完整性 + 政策版本 + 诊断聚合（P0-5 / P0-6）
- **源文件**：`backend/services/provider_status.py`【改】、`backend/server.py`【改，`build_policy` 加 `policy_version`/`effective_date`/`providers_detail`/`provider_disclosure.providers`；`build_diagnostics` 加 `provider_degradation.last_event`/`clinical_intercepts.last_event`/`consents_summary`；ASR/LLM/TTS 回退处记录 `providerDegradation`】、`docs/API_PROTOCOL.md`【改】、`backend/tests/test_provider_disclosure.py`【新】
- **依赖**：T1、T2（依赖 `EventLog` 与 `ConsentLedger.summary`）
- **优先级**：P0
- **验收点**：
  - 构造 doubao 缺厂商/版本配置 → `can_claim_real_ai=false` 且 `/policy`、`/diagnostics` 如实；
  - `/policy` 含 `policy_version` + `effective_date`；`/diagnostics` 可见 `provider_degradation.last_event`（时间+原因+`fallback_error`）与 `clinical_intercepts.last_event` 与 `consents_summary`（非 PII）；
  - 既有 `providers` 扁平映射不被破坏（向后兼容）；新增字段不泄露密钥。

### T5 — 双路径不变量回归测试（P0-7）
- **源文件**：`backend/tests/test_gates_invariant.py`【新】（覆盖 mock + doubao-stub 两条路径）
- **依赖**：T1、T2、T3、T4
- **优先级**：P0
- **验收点**：
  - `python -S -m unittest` 全绿（含 T1–T4 新增测试与既有套件）；断言覆盖：临床越界硬错误（双路径）、`intimate` 未同意拒绝、`fullHistory` 默认 off、披露如实、`unknown_persona`→400；
  - 不变量测试使用 stub LLM provider（name="doubao"）模拟真实路径，离线可重复，不触发真实网络。

---

## 6. 依赖包列表（应为空）

| 包 | 用途 | 状态 |
| --- | --- | --- |
| （无） | 仅 Python 3.12 标准库：`json`、`os`、`re`、`datetime`、`enum`、`pathlib`、`typing`、`threading`（仅测试起服务） | 零新增第三方依赖 |

---

## 7. 共享知识（跨文件约定，供工程师实现）

1. **`consents.json` 路径与 schema**：`runtime-data/consents.json`，`{schema_version:"consents.v1", records:[...]}`；`ConsentLedger.get_default()` 解析路径，避免与 `server.DATA_DIR` 重复定义。
2. **`POLICY_VERSION` 常量位置**：`backend/services/policy_version.py` 顶层的 `POLICY_VERSION` / `EFFECTIVE_DATE`（硬编码，零依赖）；`server.build_policy` 与 `ConsentLedger` 均从此读取，单一事实来源。
3. **错误码映射（建议新增异常 → server 捕获）**：
   - `ClinicalBoundaryViolation(ValueError)` → `server.do_POST` 捕获 → `json_response({"error":"clinical_boundary_violation","kind":...,"message":...}, 422)`。
   - `AgeConsentRequired(ValueError)` → 捕获 → `json_response({"error":"age_consent_required","scope":...,"message":...}, 403)`。
   - 既有 `PersonaNotFoundError`→400、`Exception`→503（`provider_runtime_error_payload`）保持不变。
4. **`can_claim_real_ai` 完整性判定函数**：放 `backend/services/provider_status.py` 的 `is_disclosure_complete(detail)`（real 且 `vendor` 与 `version` 均非空才完整）；`build_provider_status` 用它修正 `can_claim_real_ai`。`ClinicalGuard` 不负责此判定。
5. **`/diagnostics` 新增字段数据来源**：
   - `provider_degradation.last_event` ← `EventLog.latest_degradation(state)` ← `state["providerDegradation"]`（由 ASR/LLM/TTS 回退处 `record_provider_degradation` 写入）。
   - `clinical_intercepts.last_event` ← `EventLog.latest_clinical(state)` ← `state["clinicalIntercepts"]`（由 `dialogue._clinical_gate` 命中时写入）。
   - `consents_summary` ← `ConsentLedger.get_default().summary()`（非 PII：各 scope 的 granted 布尔 + policy_version）。
6. **配置键约定**（`AI_COMPANION_*`）：
   - `AI_COMPANION_ADULT_AGE`（默认 18，仅用于文案/阈值参考，门禁以"自述成年 + adult_opt_in"为准，不存精确年龄）。
   - `AI_COMPANION_FULL_HISTORY_RETENTION_MS`（默认 2_592_000_000 = 30 天）。
   - `AI_COMPANION_CLINICAL_GUARD_ENABLED`（默认 true）。
   - `AI_COMPANION_DOUBAO_VENDOR`（披露用，默认 "Volcengine Doubao"；为空则披露不完整）。
   - `AI_COMPANION_DOUBAO_MODEL`（既有的真实 provider 版本披露字段）。
7. **测试双路径约定**：真实路径用 stub provider（`services.providers.factory.get_llm_provider` 打 patch，返回 `name="doubao"` 且产出临床/合法内容的对象），离线验证编排层拦截；mock 路径用原生 `MockLLMProvider`。两者都应触发相同 422/正常行为。

---

## 8. 待明确事项（设计中发现的新取舍）

1. **`/policy` 的 `providers` 字段形状**（PRD 表 6.1 写 `providers.{asr,llm,tts}.{name,vendor,version,is_mock}`，但既有测试 `test_api_policy.py` 断言 `providers` 为扁平名称映射）。**本设计选择向后兼容**：保留扁平 `providers`，厂商/版本放新增的 `provider_disclosure.providers` 与 `providers_detail`。若主理人要求严格按 PRD 改 `providers` 为结构化，需同步更新 `test_api_policy.py` 第 76 行断言（属有意演进，不算破坏不变量）。**待主理人确认取向**。

2. **自伤/危机意图的处置粒度**：PRD P0-1 要求"命中即显式报错"（→422），P1-3 要求"给求助资源、不诊断、不静默"。两者在 P0 阶段如何取舍？本设计在 P0 将自伤/危机与诊断/用药**一律 422 硬拦截**（最安全、满足 P0-1 AC1），把"返回求助资源而非拦截"留给 P1-3（届时改为：识别危机 → 返回含热线资源的合规回复，仍不诊断）。**待主理人确认 P0 是否也直接给资源**（若给资源则 P0 不返回 422 而返回 200 + crisis 资源，需调整错误码策略）。

3. **版本升级对 `adult_opt_in` 是否强制重新同意**：本设计采用"任何版本升级使所有旧同意失效"（激进但满足 P0-6 AC2 最简单）。若产品希望仅 `policy_agreement` 类同意需重签、`adult_opt_in` 长期有效，则需按 scope 区分版本绑定策略。**待主理人确认**。

4. **`/memory/export` 匿名化的具体语义**：单用户本地设备无传统 PII，本设计将匿名化定义为"对用户对话文本做稳定哈希脱敏、丢弃昵称"。若需更细（如保留语义标签、移除时间戳），待 PM/法务明确。**暂按哈希脱敏实现**。

5. **`consents.json` 与 `state.json` 的加密/权限**：P1-4 才是本地存储静态保护。本阶段 `consents.json` 明文落盘（同 `state.json`），仅标注"本地明文 + 可选加密开关"说明，不做加密实现。**不削弱最小化与零依赖**。

6. **`providers_detail` 中 asr/tts 的真实厂商/版本**：当前 `asr`/`tts` 仅有 mock 实现，真实 provider 尚未接入；披露完整性对 asr/tts 仅在选了未注册真实 provider（→`unsupported`）时影响 `can_claim_real_ai`。待真实 asr/tts provider 接入时再补其 vendor/version 配置键。**本阶段 doubao(llm) 为唯一真实披露对象**。
