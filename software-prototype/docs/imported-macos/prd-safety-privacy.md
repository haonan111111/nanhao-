# 增量 PRD：安全与隐私策略层（Stage 1 收口）

> 本文只描述相对现状的**缺口**，不重写已存在的部分。代码核查基于
> `backend/server.py`、`backend/services/dialogue.py`、`backend/services/provider_status.py`、
> `backend/tests/*`、`index.html` / `app.js` / `styles.css`（2026-07 现状）。

---

## 0. 现状已具备（本增量不重复做）

- **后端 `build_policy()`**：已返回 `schema_version: "policy.v1"`，含：
  - `privacy`：`full_history_default_enabled=False`、`full_history_requires_explicit_opt_in=True`、`full_history_can_be_deleted=True`、`raw_audio_storage="not_stored_by_prototype"`、`summary_memory_scope`。
  - `capabilities`：7 项能力均带 `status` 与 `boundary` 文本（含 `romantic_companion.status="restricted_requires_age_consent_and_review"`）。
  - `provider_disclosure`：`mock_disclosure_required`、`can_claim_real_ai`。
- **`GET /policy`** 端点已实现。
- **`provider_status.py`** 已暴露 `mock_disclosure_required` / `can_claim_real_ai`。
- **Provider 状态面板（前端）**：已渲染 LLM/ASR/TTS 的 mock/real 标签、`can_claim_real_ai` 横幅、ASR 回退横幅。
- **全量历史默认关闭**：`DEFAULT_STATE["fullHistoryEnabled"]=False`；`dialogue.py` 仅在 `full_memory=True` 时写 `fullHistory`。
- **历史开关/删除端点已存在**：`POST /memory/full-history`（设 `enabled`）、`DELETE /memory/full-history`（清空数组）、`GET /memory/full-history`。
- **测试已存在**：`test_api_policy.py`（断言 privacy / capabilities / provider_disclosure）、`test_frontend_policy.py`（断言 `policyList`、`/policy`、`syncPolicy`、`renderPolicy`、`psychological_diagnosis`、`full_history_default_enabled`）。
- **`build_safety(persona)`**：`intimate` 时已返回 `notes:["adult_opt_in_required"]`。

---

## 1. 本增量目标 + 成功标准

**目标**：让路线图「Software MVP Demo 第 1 阶段：安全与隐私策略层」三项要求**真正达标**，而非仅在 `/policy` 声明。

- 要求 1：能力边界在**后端与前端**都可见 → 前端必须展示每条能力的 `boundary` 文本（现状只展示 status 标签）。
- 要求 2：全量对话历史**默认关闭且真正受控** → opt-in 必须被后端强制（现状 session 端点可被请求体绕过），且「可删除」在前端有真实操作入口。
- 要求 3：显式披露 mock provider → 披露必须出现在**对话气泡本身**，而非仅状态面板。

**成功标准（可验收）**：
1. 前端「安全策略」面板逐条展示全部 7 项能力的 `status` + `boundary` 文本，无省略。
2. 任意客户端仅凭 session 请求体 `fullMemory:true` **无法**开启全量历史；开启必须经显式 opt-in 端点/标志。
3. 前端提供「清空完整历史」按钮，调用 `DELETE /memory/full-history`，且关闭开关时历史仍可被显式删除。
4. 每条 AI 回复气泡底部带有来源披露芯片（`mock LLM` / `真实 AI` / `本地模拟`），离线本地回退时明确标注。
5. `intimate`（romantic_companion）关系模式在**未通过年龄+同意门禁**时在前端不可选/被拦截，且后端 session 调用在缺同意时拒绝或降级为受限回复。
6. 上述行为被 `test_api_policy.py` / `test_frontend_policy.py` 的新增断言覆盖。

---

## 2. 用户故事

- **终端用户（默认）**：打开测试台即看到「本产品仅用模拟 AI、完整历史默认关闭、成人亲密模式需同意」的清晰提示；开启完整历史前被明确询问并确认；随时能一键清空历史。
- **终端用户（选 intimate）**：选择成人亲密模式前需先确认年龄≥18 并勾选同意；未确认时该模式被禁用并看到原因。
- **开发者**：后端对「全量历史开关」与「成人内容同意」有单一可信状态源，session 链路不再私自改写这些状态。
- **测试**：可用自动化断言验证「能力边界文本已展示、opt-in 不可被 session 绕过、DELETE 真正清空、气泡带披露、intimate 门禁生效」。

---

## 3. 需求池（仅缺口）

### P0（让第 1 阶段真正达标的最小必做）

**P0-1 前端展示能力边界 `boundary` 文本**
- 修改 `app.js` 的 `renderPolicy()`：遍历 `policy.capabilities` 全部键，逐条渲染 `capabilityStatus` + `boundary` 文本（含当前被省略的 `companionship`、`office_assistant`）。
- 用状态色区分：`blocked`/`restricted_*` → 红/琥珀；`prototype_allowed` → 绿；`planned_*` → 琥珀。
- 不改造后端（后端已提供 `boundary`）。

**P0-2 后端强制全量历史 opt-in（堵住 session 绕过）**
- `backend/server.py` 的 `handle_session_message` 调用处（`/session/message`、`/session/voice-message`）**不再**用请求体 `fullMemory` 直接写 `state["fullHistoryEnabled"]`。
- 改为：`full_memory = bool(state.get("fullHistoryEnabled", False))`（仅读状态中的显式 opt-in 标志）。
- 显式 opt-in 只能通过 `POST /memory/full-history`（`{enabled:true, acknowledged:true}`）；后端在该端点校验 `acknowledged===true` 才置 `fullHistoryEnabled=True`，否则拒绝（400）。
- 保持 `dialogue.py` 仅在 `full_memory=True` 时写 `fullHistory` 的逻辑不变。
- 影响：`/session/message` 与 `/session/voice-message` 中 `full_memory = bool(body.get("fullMemory", ...))` 两处需改。

**P0-3 前端「清空完整历史」入口 + 开关语义澄清**
- 在「记忆策略」面板 `#fullMemoryStatus` 附近新增「清空完整历史」按钮，调用 `DELETE /memory/full-history`，成功后刷新状态与计数。
- 明确两种操作语义：开关 = 停止/恢复记录；清空 = 抹除已存历史。状态文案区分展示。
- 复用语义：关闭开关时**不**自动删除已存数组（与 `full_history_can_be_deleted` 一致，删除需显式）。

**P0-4 对话气泡来源披露芯片**
- `addMessage(role, text, meta)` 增加来源参数：`meta.source ∈ {api, api_voice, local}`，`meta.provider_mock ∈ {true,false}`，`meta.can_claim_real_ai`。
- 气泡底部渲染披露芯片：`mock LLM（模拟）` / `真实 AI` / `本地模拟（未连接后端）`。
- `requestAiReply` 返回时携带 `debug.source`、`provider.is_mock`、`can_claim_real_ai` 透传给 `addMessage`。
- 离线本地回退（`source==="local"`）必须明确标注「本地模拟」，满足「不静默降级、UI 显式披露 mock/real」。

**P0-5 romantic_companion 年龄/同意门禁（声明→强制）**
- 后端 `state` 新增 `consents`：`{"adult_content": {"granted":false,"age_confirmed":false,"granted_at":null,"method":"ui"}}`。
- 新增端点 `POST /policy/consent`（body：`{scope:"adult_content", age_confirmed:true, granted:true}`），校验 `age_confirmed && granted` 后才置位；`GET /policy/consent` 读取。
- `build_policy()` 的 `privacy`/`capabilities` 增加 `adult_content_consent_granted` 字段，便于前端与测试读取。
- `handle_session_message`：当 `persona=="intimate"` 且 `state.consents.adult_content.granted != true` 时，**拒绝**生成亲密回复（返回受限/安全兜底回复，并在 `reply.safety` 标注 `blocked_missing_consent`），不再静默放行。
- 前端：`personaSelect` 选择 `intimate` 时，若未同意则弹出年龄确认 + 同意勾选模态；同意后才写 `POST /policy/consent` 并允许该模式。未同意时该选项禁用并展示原因。

### P1（增强，非达标必需）

- **P1-1 用户可读「隐私与安全说明」面板**：新增一个面板/轻量页，用白话汇总 `/policy`（存了什么、没存什么、mock 披露、能力边界、年龄门禁、删除权）。可复用现有 `policy` 数据，无需新后端。
- **P1-2 opt-in 确认文案**：`POST /memory/full-history` 开启时，前端弹一次「完整历史将被本地保存，可随时关闭/清空」确认，再带 `acknowledged:true` 发送（配合 P0-2）。
- **P1-3 `/policy` 增加 `age_verified` 透出**：把 `consents.adult_content` 摘要进 `/policy`，便于诊断面板与测试断言。

### P2（后续）

- 同意/年龄状态的「重置」控制与审计日志（谁、何时授予/撤销）。
- 数据导出端点（`GET /memory/export`）满足「用户可取回数据」。
- 真实 provider 接入后，将 `can_claim_real_ai` 与气泡披露联动做更细分级。

---

## 4. 配置 / 状态 Schema（增量新增）

**state.json 增量字段**（位于根级）：
```json
{
  "consents": {
    "adult_content": {
      "granted": false,
      "age_confirmed": false,
      "granted_at": null,
      "method": "ui"
    }
  }
}
```

**新增端点 `POST /policy/consent`**（请求体）：
```json
{ "scope": "adult_content", "age_confirmed": true, "granted": true }
```
成功：`200 {consent:{...}, policy_version:"policy.v1"}`；非法：`400`。

**`POST /memory/full-history` 扩展**（请求体）：
```json
{ "enabled": true, "acknowledged": true }
```
开启时 `acknowledged` 必须为 `true`，否则 `400 {error:"explicit_opt_in_required"}`。

**`GET /policy` 增量字段**（privacy 内）：
```
adult_content_consent_granted: bool   # = state.consents.adult_content.granted
```

> 密钥仍仅来自环境变量（硬约束不变），本增量不引入任何新密钥。

---

## 5. UI 设计稿（文字）

- **安全策略面板（改造）**：每项能力一行——左侧状态徽标（色块：绿=允许/琥珀=受限或规划中/红=阻断），右侧 `boundary` 文本（如「不宣称有真实情感；不提供临床建议」）。新增一行「成人亲密模式：需年龄≥18 与明确同意（当前：未授予）」。
- **记忆策略面板（改造）**：`完整历史` 开关保留；其下新增「清空完整历史」按钮（secondary 样式，带确认）；状态文案区分「已开启·记录中 / 已关闭·不再记录 / 已存 N 条·可清空」。
- **对话气泡（改造）**：AI 气泡 `<small>` 下方新增来源芯片，例如 `● 模拟 LLM`、本地回退时 `● 本地模拟（未连接后端）`、真实时 `● 真实 AI`。芯片颜色复用 `--muted`/琥珀/绿。
- **intimate 同意模态**：选择「成人亲密模式」触发；含「我确认已满 18 岁」勾选 + 「我理解并同意成人内容边界」勾选 + 确认按钮；两框未勾选时确认禁用。

---

## 6. 待确认问题

1. **P0-2 的 session 行为**：当客户端仍传 `fullMemory:true` 但未经 opt-in，后端应直接 `400` 拒绝，还是「忽略该字段、按当前状态处理」？建议忽略字段并返回 200（保持兼容），仅以状态为准。需主理人确认。
2. **P0-5 后端拦截强度**：`intimate` 未获同意时，是返回安全兜底回复（推荐，体验连续）还是直接 `403`？建议兜底回复 + `reply.safety.blocked_missing_consent`。
3. **全量历史持久化**：`state.json` 中 `fullHistoryEnabled` 在重启后是否应保持（目前会持久化）。若用户曾 opt-in，重启后默认仍开是否符合「默认关闭」精神？建议 opt-in 仅在本次运行有效、重启回落默认关闭（更贴合路线图）。待确认。
4. **P1-1 说明页形态**：独立路由页还是现有面板内折叠区？原型无构建工具，建议面板内新增一节（低成本）。
5. **测试落点**：新增断言应并入现有 `test_api_policy.py` / `test_frontend_policy.py`，还是新建 `test_safety_enforcement.py`？建议并入现有文件以保持单一真相。

---

## 7. 验收/测试缺口小结（供工程师）

- 新增/扩展断言建议：
  - `test_api_policy.py`：`POST /memory/full-history` 无 `acknowledged` 返回 400；session 带 `fullMemory:true` 但状态未 opt-in 时不写入 `fullHistory`；`POST /policy/consent` 后 `intimate` 不再被拦截；`GET /policy` 含 `adult_content_consent_granted`。
  - `test_frontend_policy.py`：`renderPolicy` 渲染 `boundary` 文本；存在清空历史按钮标识；气泡披露芯片相关 DOM/class。
