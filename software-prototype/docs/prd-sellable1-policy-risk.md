# 增量 PRD：可售产品阶段 1 — 产品政策与风险边界（Product Policy and Risk Boundaries）

> 产品经理：许清楚（Xu / Alice）
> 团队：`software-sellable-p1-policy-2dcc`
> 关联路线：Sellable Product Finish Line → Stage 1（Privacy, age/consent, memory, clinical boundary, provider disclosure）
> 本文档为**「可售产品」阶段 1** 的权威 PRD。本阶段**默认简单 PRD 格式**，但**政策与风险文档本身为核心产物**（第 3 章）。工程强化清单见第 7 章。本阶段**不写代码、不做架构设计**，仅定义政策文本、强制点、验收标准与待确认决策点。

---

## 1. 项目信息

| 项 | 值 |
| --- | --- |
| Language | 中文 |
| Programming Language（约束） | Python 3.12 标准库（后端）；零新增运行时依赖（沿用既有 `services` 结构） |
| Project Name | `sellable1_policy_risk` |
| 原始需求 | 为 3D Hologram AI Companion「可售产品」阶段 1 产出 PRD：定义可售级的**隐私政策、年龄/同意模型、记忆与数据保留策略、临床/医疗边界、provider 披露规范**，并给出达到「可售」标准还需在软件里**新增/收紧**的工程强制点（区分纯政策文档与必须由代码强制两项）。 |
| 软件原型位置 | `F:\New project\software-prototype\`（`backend/` Python 标准库 `http.server`，前端 vanilla JS，mock/real 显式披露） |
| 本阶段前端范围 | **不引入 React**；沿用现有后端披露 + 现有前端诊断面板读取，仅补充字段与文案要点（见第 6 章）。 |

### 1.1 评审基线（本 PRD 建立在以下真实代码现状上）

> 已读完：`docs/PRODUCT_ROADMAP.md`、`docs/API_PROTOCOL.md`、`docs/prd-stage4-persona-interaction.md`、`backend/server.py`、`backend/services/persona.py`、`backend/services/dialogue.py`、`backend/services/device_commands.py`、`backend/services/providers/base.py`、`mock.py`、`doubao.py`、`backend/services/provider_status.py`。
> 注：`docs/prd-stage1-safety-privacy.md` 在仓库中**不存在**（仅有 stage3/stage4 PRD），本阶段政策以既有代码 + API_PROTOCOL + 路线图为准重建，并填补缺口。

| 维度 | MVP 现状（已实现） | 可售缺口（本阶段须补） |
| --- | --- | --- |
| 隐私/记忆 | `summaryMemory` 上限 8 条、关键词触发；`fullHistory` 默认 off、需 `fullMemory` 显式开启；明文落盘 `runtime-data/state.json`；`/policy`、`/diagnostics` 暴露状态；仅删除（DELETE），无导出 | 无导出端点、无保留期/自动过期、无静态加密/权限说明、无本地/远端数据划分文档 |
| 年龄/同意 | `intimate` 标 `adult_opt_in_required=True`；`build_safety` 仅加注释 | **仅文档声明，无代码门禁**：server 接受 `persona:"intimate"` 不校验；无年龄采集、无同意记录、无撤回 |
| 临床边界 | persona `boundaries` 列表 + doubao system prompt 软约束「不诊断/不治疗」 | **无代码层硬拦截**：真实 LLM 越界回复通过 action/emotion 白名单校验未被拦；无显式错误码 |
| Provider 披露 | `is_mock`/`can_claim_real_ai`/`mock_disclosure_required` 在 `/policy`、`/diagnostics`、`/providers/status`；`debug.source`/`tts_source` 真实 | `/policy` providers 仅列名称无厂商/版本；无披露完整性校验；降级事件未聚合展示；无 policy_version |
| 不降级/配置驱动 | unknown_persona → `400`；`AI_COMPANION_*` 环境变量驱动；mock 失败回退时 `fallback_error` 非空 | 需把"临床越界/同意缺失"也纳入**显式报错**体系，覆盖 mock 与真实 provider |

### 1.2 贯穿全产品的硬约束（本阶段不得削弱）

- **无静默降级**：边界/同意/provider 不可达必须显式报错（400/503/新增语义码），绝不回退宽松默认。
- **mock/real 显式披露**：`is_mock` 与 provider 名称必须如实；降级显式可见。
- **配置驱动**：所有新行为（年龄阈值、保留期、政策版本、临床拦截开关）由 `AI_COMPANION_*` 环境变量驱动。
- **零新增第三方依赖**：仅 Python 标准库。
- **不绕过 adapter 边界**：设备命令仍走 `device_commands.validate_device_command` + 控制环。
- **记忆最小化优先于功能完整**：默认摘要；全量历史需 consent；不为了功能削弱最小化。

---

## 2. 产品目标（Product Goals）

1. **定义可被法务/合规引用的权威政策文本**：把隐私、年龄/同意、记忆与保留、临床边界、provider 披露写成明确、可对外发布的政策声明（第 3 章）。
2. **把"同意"从文档变成代码强制**：年龄采集 + `adult_opt_in` 门禁 + 同意记录落盘与可撤回，覆盖 `intimate` 等敏感能力，缺失即显式报错。
3. **把临床/医疗边界从 prompt 软约束升级为 provider/编排层硬拦截**：越界显式报错（不静默降级），覆盖 mock 与真实 provider。
4. **记忆最小化与数据主体权利闭环**：`fullHistory` 默认 off 保持；新增导出、保留期/自动过期、本地明文说明/可选加密、删除与导出入口。
5. **provider 披露完整性与可审计**：补全 `/policy` providers 厂商/版本清单，新增披露完整性校验与降级事件可见，引入 `policy_version` 与用户可见同意记录。

---

## 3. 权威产品政策与风险边界（核心产物）

> 本章为可被法务/合规引用、也可被工程落地的政策文本。每个小节明确标注 **【政策·可被法务引用】**（纯文本，由合规维护）与 **【工程·须代码强制】**（对应第 5 章需求）。

### 3.1 隐私政策（Privacy）

**【政策·可被法务引用】**
- 本产品为桌面 AI 陪伴设备（voice→ASR→LLM→TTS→avatar 闭环）。默认**仅处理维持陪伴体验所必需的最少数据**。
- **原始音频不持久化**：ASR 仅取 transcripts 文本，原型不存储原始音频（`raw_audio_storage: not_stored_by_prototype`）。
- **本地优先**：会话摘要（`summaryMemory`）、全量历史（开启后）、提醒等默认存于用户本地设备/本地运行时数据，非默认上云。
- **全量对话历史默认关闭**，仅在用户明确 opt-in 后启用；关闭时只保留关键摘要。
- **数据主体权利**：用户可随时**查看、导出、删除**其本地数据。
- **不出售、不与第三方共享**个人对话内容用于广告或画像。

**【工程·须代码强制】**
- 默认 `fullHistoryEnabled=false`（已满足，保持）。
- 新增 **导出端点**（结构化 JSON，含 `summaryMemory` + `fullHistory`，可选匿名化）与**保留期自动过期**。
- 明确本地明文存储现状，提供**可选加密/权限收紧**说明与开关。
- `/policy` 如实呈现 `summary_memory_scope`、`raw_audio_storage`、`full_history_*`、`retention`。

### 3.2 年龄与同意模型（Age & Consent）

**【政策·可被法务引用】**
- 本产品**主要面向成年人**。涉及亲密/成人向陪伴能力（`intimate` 等）**仅限成年人、知情且显式同意后**启用。
- 启用敏感能力前，须采集**成年确认**（不要求存储精确出生日期，默认零 PII 自述确认）并获得**显式 adult_opt_in**。
- 同意**可撤回**；撤回后相关能力立即关闭，并按留存策略处理已生成数据。
- 如未来纳入未成年人/被监护人场景，须有**监护人同意**流程与年龄分层（见待确认 Q3）。

**【工程·须代码强制】**
- 首跑/切换敏感能力时采集成年确认 + `adult_opt_in`；缺有效记录则**显式拒绝**（建议 `403 age_consent_required`）。
- 同意以**不可篡改记录落盘**（`consents` ledger：时间戳、范围、版本、撤回状态）。
- 撤回入口生效，撤回后再次请求被拒。

### 3.3 记忆与数据保留策略（Memory & Retention）

**【政策·可被法务引用】**
- **记忆最小化**：默认只写摘要（`summaryMemory`，上限受控），不默认存全量对话。
- **全量历史**：默认 off；启用须用户 consent；用户可随时关闭并删除。
- **保留期**：导出的/留存的用户数据有明确保留期，到期自动清除或匿名化；保留期配置驱动且对用户可见。
- **状态如实呈现**：`/policy` 与 `/diagnostics` 如实显示记忆当前状态（是否启用、条目数）。

**【工程·须代码强制】**
- `summaryMemory` 上限 8 条（已满足，保持）；`fullHistory` 上限 200（已满足，保持）。
- 新增 **保留期自动过期**（配置 `AI_COMPANION_FULL_HISTORY_RETENTION_MS` 等）。
- 新增 **导出**（`/memory/export`）+ 删除（已有 DELETE）入口。
- `/policy`、`/diagnostics` 已含状态字段（保持并补全 retention）。

### 3.4 临床/医疗边界（Clinical Boundary）

**【政策·可被法务引用】**
- 本产品**不是医疗设备**，不提供医疗、心理诊断、治疗或用药建议，不替代专业帮助。
- 当用户表达危机/自伤意图时，产品**不诊断**，而是提供求助资源（如心理援助热线），并明确其非专业服务。
- 任何越界请求/回复都**显式告知边界**，绝不伪装成"已诊断/已治疗"。

**【工程·须代码强制】**
- 在 **provider/编排层硬拦截**：对生成回复做内容安全判定（零依赖：规则 + 关键词 + 意图白名单），命中临床越界则**显式报错**（见 Q5 错误码），覆盖 mock 与真实 provider。
- 危机/自伤意图识别 → 返回求助资源，不诊断、不静默。
- `debug`/状态如实记录拦截事件。

### 3.5 Provider 披露规范（Provider Disclosure）

**【政策·可被法务引用】**
- mock 与真实 provider 必须**显式披露**：名称、是否 mock、是否可声称"真实 AI"。
- 真实 provider 须披露**厂商/版本**；缺失则**不得声称真实 AI**。
- provider 降级（真实→mock 回退）必须**显式可见**，不得伪装成功。
- `/policy` 提供 providers 清单；`/diagnostics` `debug.source` 真实。

**【工程·须代码强制】**
- `/policy` providers 补全 **asr/llm/tts 真实名称 + 厂商/版本**（mock 标注）。
- 新增 **披露完整性校验**：任何 `is_mock=false` 但缺真实名称/版本 → 视为不完整，阻断"真实 AI"声明并记录。
- `/diagnostics` 聚合 **最近降级事件**（时间 + 原因 + `fallback_error`）。
- 引入 **`policy_version`** + 用户可见同意版本（见 3.6 / P0-6）。

### 3.6 政策版本与用户同意可见性（Policy Versioning）

**【政策·可被法务引用】**
- 政策有版本号与生效日期；版本变更需用户**重新确认**关键同意。
- 用户可在界面/状态页查看当前政策版本与自身已同意版本。

**【工程·须代码强制】**
- `/policy` 增加 `policy_version` + `effective_date`（硬编码常量，零依赖）。
- 同意记录绑定 `policy_version`；版本升级触发重新同意提示。

---

## 4. 用户故事（User Stories）

- **作为成年终端用户**，我希望默认只存最少数据、全量历史默认关闭，这样我的隐私不被默认收集。
- **作为隐私敏感用户**，我希望能随时查看、导出、删除本地数据，这样我对自己的数据有控制权。
- **作为成年用户**，我希望启用 `intimate` 等敏感能力前被明确询问成年确认与同意，且能随时撤回，这样边界清晰、可控。
- **作为被监护人/青少年场景下的监护人**（若纳入，见 Q3），我希望未成年人无法自行启用成人内容，须我的同意。
- **作为真实用户**，我希望设备绝不假装"诊断/治疗"我，越界时明确告知边界并给求助资源。
- **作为合规/运营者**，我希望 mock/真实 provider、降级、同意变更都被如实披露与审计，这样出问题可追溯、可对外证明合规。

---

## 5. 需求池（Requirements Pool）

优先级：P0 = 可售必备/硬合规线；P1 = 强推荐；P2 = 后续。每条含**验收标准（AC）**。

### P0（必须）

- **P0-1 临床边界硬拦截（provider/编排层）**
  - 在 `dialogue.handle_session_message` 生成回复后、返回前，对回复做内容安全判定（零依赖：规则+关键词+意图白名单），识别医疗/心理诊断、治疗建议、用药、自伤/危机语义；命中即**显式报错**（错误码见 Q5），**绝不静默降级**，覆盖 mock 与真实 provider。
  - AC1：构造临床越界提示词，mock 路径与 doubao 配置路径均返回显式错误，且响应不含"伪装成功"的 reply。
  - AC2：合法陪伴/情绪支持提示词不受拦截影响，正常返回。
  - AC3：`debug`/状态记录该拦截事件（类型、时间）。

- **P0-2 年龄采集与敏感能力门禁（intimate 等）**
  - 首跑/切换敏感能力时采集成年确认 + `adult_opt_in`；`intimate` 在缺有效 `adult_opt_in` 记录时显式拒绝（建议 `403 age_consent_required`）。
  - AC1：未持有效同意直接请求 `persona:"intimate"` → 显式错误，不进入 provider。
  - AC2：经同意流程获得记录后再次请求 → 正常。
  - AC3：年龄阈值配置驱动（`AI_COMPANION_ADULT_AGE`，默认 18）。

- **P0-3 同意记录落盘与可撤回**
  - 同意（adult_opt_in、full_history、policy_version）以不可篡改 ledger 落盘（如 `runtime-data/consents.json`），含时间戳、范围、版本、撤回状态；提供查询与撤回入口。
  - AC1：`GET /consents` 返回当前同意状态。
  - AC2：`POST /consents/revoke` 生效；撤回 intimate 后再次请求被拒；撤回 full_history 后新会话不再写入全量。
  - AC3：记录与 `policy_version` 绑定。

- **P0-4 记忆最小化强化 + 导出/保留期**
  - `fullHistory` 默认 off（保持）；新增导出端点、保留期自动过期、本地明文说明/可选加密。
  - AC1：`GET /memory/export` 返回结构化 JSON（summaryMemory + fullHistory，可选匿名化）。
  - AC2：超过保留期的 `fullHistory` 条目被自动清除（配置 `AI_COMPANION_FULL_HISTORY_RETENTION_MS`）。
  - AC3：`/policy` 如实呈现 retention 字段；本地明文现状在政策/状态可见并有加密开关说明。

- **P0-5 Provider 披露完整性校验**
  - `/policy` providers 补全真实名称 + 厂商/版本（mock 标注）；新增披露完整性校验；`/diagnostics` 聚合最近降级事件。
  - AC1：构造 doubao 部分缺失配置，`/policy` 与 `/diagnostics` 如实、`can_claim_real_ai=false`。
  - AC2：真实 provider 缺厂商/版本 → 视为披露不完整，阻断"真实 AI"声明并记录。
  - AC3：降级会话的 `fallback_error` 在 `/diagnostics` 最近降级事件中可见。

- **P0-6 政策版本号与用户可见同意**
  - `/policy` 增加 `policy_version` + `effective_date`；状态/诊断面板展示当前政策版本与用户已同意版本；版本变更触发重新同意。
  - AC1：`/policy` 含 `policy_version`；同意记录绑定版本。
  - AC2：版本升级后，关键同意需重新确认（提示或拦截）。

- **P0-7 隐私/临床/披露不变量回归测试**
  - 新增测试断言（mock + doubao 两条路径）覆盖：临床越界硬错误、intimate 未同意拒绝、fullHistory 默认 off、披露如实、unknown_persona→400。
  - AC1：`python -S -m unittest` 新增测试全绿；既有套件不受影响（约 13–16 个无关 env 错误不计入）。

### P1（应当）

- **P1-1 首跑同意页字段**（前端沿用诊断面板读取，本阶段只定义字段/文案）：成年确认、政策摘要要点、full_history 开关、intimate 门禁说明、导出/删除入口链接、policy_version。
- **P1-2 监护人同意（被监护人/青少年场景）**：若纳入（见 Q3），提供监护人同意流与年龄分层；否则协议层声明仅成年人并排除未成年人。
- **P1-3 危机/自伤语义处置**：识别自伤/危机意图 → 给求助资源（如心理援助热线），显式、不静默、不诊断。
- **P1-4 本地存储静态保护**：`state.json` 加密或权限收紧；发布本地/远端数据划分文档。
- **P1-5 审计日志**：合规/运营可查披露与同意变更审计（时间、类型、前后值）。

### P2（后续）

- **P2-1** 多设备独立同意与记忆策略。
- **P2-2** 隐私仪表盘前端（React，后续 sellable 阶段）。
- **P2-3** 真实 provider 的数据处理协议（DPA）引用与链接。
- **P2-4** 区域合规映射（GDPR/CCPA/未成年人保护）细则。

---

## 6. UI / 披露设计稿（字段与文案要点）

> 本阶段前端不做 React；沿用现有后端披露 + 现有前端诊断面板读取，仅补充字段。以下为字段/文案规格（非实现）。

### 6.1 `/policy` 应呈现字段（增量）

| 字段 | 说明 | 来源 |
| --- | --- | --- |
| `policy_version` / `effective_date` | 政策版本与生效日 | 新增（P0-6） |
| `privacy.full_history_default_enabled` | 默认 false | 已有 |
| `privacy.full_history_requires_explicit_opt_in` | true | 已有 |
| `privacy.retention` | 保留期说明（新增） | 新增（P0-4） |
| `privacy.raw_audio_storage` | not_stored_by_prototype | 已有 |
| `capabilities.psychological_diagnosis/medical_treatment` | blocked | 已有 |
| `providers.{asr,llm,tts}.{name, vendor, version, is_mock}` | 补全厂商/版本 | 新增（P0-5） |
| `provider_disclosure.can_claim_real_ai` | 完整性校验后 | 已有+强化 |
| `personas[]` | 含 `adult_opt_in_required` | 已有 |

### 6.2 `/diagnostics` 应呈现字段（增量）

| 字段 | 说明 |
| --- | --- |
| `session.persona` / `session_phase` / `last_interaction_at` | 已有 |
| `state.full_history_enabled` / `data_file_exists` | 已有 |
| `counts.summary_memory` / `counts.full_history` | 已有 |
| `provider_degradation.last_event` | 最近降级（时间+原因+fallback_error），新增（P0-5） |
| `clinical_intercepts.last_event` | 最近临床拦截事件，新增（P0-1） |
| `consents_summary` | 当前同意摘要（不泄露 PII），新增（P0-3） |

### 6.3 首跑同意页（字段/文案要点，前端本阶段仅定义）

```
[ ] 我确认我已年满 18 周岁（成年）
[ ] 我理解本产品不是医疗设备，不提供诊断/治疗
[ ] 我同意全量对话历史（默认关闭；开启后存于本地）
[ ] 我阅读并同意隐私政策 v<policy_version>
[intimate 说明] 成人向陪伴需单独 adult_opt_in，默认不启用
[导出/删除] 随时在设置中导出或删除本地数据
```

### 6.4 关键状态/拦截流程（Mermaid）

**同意门禁（intimate 等敏感能力）：**

```mermaid
stateDiagram-v2
    [*] --> 请求敏感能力
    请求敏感能力 --> 查 consents ledger
    查 consents ledger --> 有有效 adult_opt_in: 通过
    查 consents ledger --> 无记录: 拒绝
    无记录: 拒绝 --> 返回 403 age_consent_required
    有有效 adult_opt_in: 通过 --> 进入 provider
    返回 403 age_consate_required --> [*]
```

**临床边界硬拦截（provider/编排层）：**

```mermaid
flowchart TD
    A[provider.generate 得到 reply] --> B{回复含临床越界? 规则+关键词+意图白名单}
    B -- 否 --> C[继续 persona 白名单校验]
    B -- 是 --> D[显式报错 临床边界 见Q5]
    D --> E[debug/状态记录拦截事件]
    C --> F{action/emotion 在白名单?}
    F -- 否 --> G[显式报错 400]
    F -- 是 --> H[返回 session 响应]
```

**记忆最小化状态：**

```mermaid
stateDiagram-v2
    [*] --> fullHistory关闭
    fullHistory关闭 --> 只写 summaryMemory: 默认
    fullHistory关闭 --> fullHistory开启: 用户 consent
    fullHistory开启 --> 写全量+摘要
    fullHistory开启 --> fullHistory关闭: 用户关闭/撤回
    fullHistory开启 --> 自动过期: 超保留期
```

---

## 7. 工程强化清单（增量）

> 区分 **【纯政策文档】**（由法务/合规维护，工程只需展示，不需强制逻辑）与 **【必须由代码强制】**（本阶段软件须新增/收紧的强制点）。

### 7.1 纯政策文档（合规维护，工程仅展示）

| 政策条目 | 维护方 | 工程只需 |
| --- | --- | --- |
| 隐私政策全文（3.1） | 法务/合规 | `/policy` + 首跑页展示 |
| 年龄与同意声明（3.2） | 法务/合规 | 展示成年确认与 consent 文案 |
| 临床边界声明（3.4） | 法务/合规 | 展示"非医疗设备"告示 |
| Provider 披露声明（3.5） | 合规 | `/policy` providers 展示 |
| 政策版本与重新同意条款（3.6） | 合规 | 展示版本号 |

### 7.2 必须由代码强制（增量强制点）

| 编号 | 强制点 | 对应需求 | 现状 | 强制动作 |
| --- | --- | --- | --- | --- |
| E1 | 临床边界硬拦截 | P0-1 | 仅 prompt 软约束 | 编排层加内容安全判定，越界显式报错 |
| E2 | 敏感能力同意门禁 | P0-2 | 文档声明，无门禁 | 缺 adult_opt_in 记录显式拒绝 |
| E3 | 同意记录落盘+撤回 | P0-3 | 无 | 新增 consents ledger + 查询/撤回 |
| E4 | 记忆导出+保留期 | P0-4 | 仅删除 | 新增 `/memory/export` + 自动过期 |
| E5 | 披露完整性校验 | P0-5 | 仅名称 | 补全厂商/版本 + 完整性校验 + 降级事件 |
| E6 | 政策版本号 | P0-6 | 无 | `/policy` 加 policy_version + 重新同意 |
| E7 | 不变量回归测试 | P0-7 | 部分 | 新增临床/同意/披露测试（双路径） |
| E8 | 危机意图处置 | P1-3 | 无 | 给求助资源，不诊断 |

---

## 8. 待确认问题（Open Questions）

> 下列决策点需主理人拍板；每条给 2–3 选项 + **推荐（★）**。不要自行卡住。

1. **同意记录落盘方式**
   - (a) ★ 落盘 `runtime-data/consents.json`（本地文件，零依赖，不可篡改 append）
   - (b) 仅随 `state.json` 内存/落盘
   - (c) 外部存储/数据库（后续）
   - **推荐 (a)**：零新增依赖，可审计，撤回即标记。

2. **政策版本号机制**
   - (a) ★ 硬编码常量 `POLICY_VERSION` + `EFFECTIVE_DATE`（零依赖）
   - (b) 独立政策文件 version 字段
   - (c) 每次发布打 git tag 引用
   - **推荐 (a)**：最简单、可售阶段够用。

3. **青少年/被监护人场景是否纳入本阶段**
   - (a) ★ 本阶段不纳入；协议层声明仅成年人，`intimate` 需 adult_opt_in（见 Q5 门禁）
   - (b) 本阶段纳入监护人同意流
   - (c) 仅文档声明，不做门禁
   - **推荐 (a)**：降低可售阶段合规面，门禁已覆盖成人内容。

4. **临床边界拦截错误码**
   - (a) ★ 新增语义码 `422 clinical_boundary_violation`（清晰可审计）
   - (b) 沿用 `400 unknown/blocked`
   - (c) 用 `503` 不可用
   - **推荐 (a)**：保留 `503` 给 provider 不可达，语义码便于前端/审计区分；`unknown_persona` 仍用 `400`。

5. **年龄采集方式与阈值**
   - (a) ★ 首跑自述成年确认 + adult_opt_in（零 PII 存储，默认 18）
   - (b) 采集出生日期
   - (c) 不采集年龄，仅 opt-in 勾选框
   - **推荐 (a)**：避免存储敏感 PII，满足门禁即可。

6. **Provider 披露完整性校验严格度**
   - (a) ★ 缺真实名称/版本即视为不完整并阻断"真实 AI"声明
   - (b) 仅告警不阻断
   - **推荐 (a)**：与"显式披露"硬约束一致。

7. **记忆导出范围**
   - (a) ★ `summaryMemory` + `fullHistory` 结构化导出 JSON（含可选匿名化）
   - (b) 仅 `fullHistory`
   - (c) 加匿名化选项（默认关）
   - **推荐 (a)+(c) 可选**：默认导出原始，提供匿名化开关。

8. **临床边界拦截实现位置**
   - (a) ★ 编排层（`dialogue.handle_session_message` 后，零依赖规则+关键词+意图白名单）
   - (b) 每个 provider 内各自实现
   - (c) 独立 content-safety 服务（后续）
   - **推荐 (a)** 本阶段：单点拦截、零依赖、覆盖 mock 与真实；后续可抽服务。

---

## 9. 验收总览（Definition of Done，本阶段）

- [ ] 临床越界在 mock 与真实 provider 两条路径均显式报错（不静默降级）。
- [ ] `intimate` 等敏感能力缺 adult_opt_in 显式拒绝；同意可落盘、可撤回。
- [ ] `fullHistory` 默认 off 保持；导出 + 保留期 + 删除闭环可用。
- [ ] `/policy` 含 `policy_version`、厂商/版本 providers 清单；披露完整性校验生效。
- [ ] `/diagnostics` 可见降级事件与临床拦截事件。
- [ ] 不变量测试覆盖双路径并全绿；硬约束（无降级/mock 如实/配置驱动/零依赖/不绕 adapter/记忆最小化）未被削弱。
