# 架构设计：安全与隐私策略层（Stage 1 收口）

> 增量架构设计 + 任务分解，**不含实现代码**。
> 配套 PRD：`docs/prd-safety-privacy.md`。代码基线：`backend/server.py`、`backend/services/dialogue.py`、`backend/services/provider_status.py`、`index.html` / `app.js` / `styles.css`、`backend/tests/*`。

---

## 1. 实现方案 + 框架

**沿用现有技术栈，零新增依赖**：

- 后端：`backend/server.py` 基于 Python 标准库 `http.server`（`ThreadingHTTPServer` + `SimpleHTTPRequestHandler`）。本增量不引入任何 Web 框架、ORM 或第三方库。
- 前端：`index.html`（结构）+ `app.js`（原生 JS，无任何打包/框架）+ `styles.css`（原生 CSS 变量主题）。
- 状态：单文件 `runtime-data/state.json`，由 `load_state()` / `save_state()` 读写（已有）。
- 测试：沿用 `unittest` + 线程内 `ThreadingHTTPServer`，无新测试框架。

**核心架构原则（贯穿全部 P0）**：

1. **单一可信源（Single Source of Truth）**：`fullHistoryEnabled` 与 `consents` 只能由专属端点（`POST /memory/full-history`、`POST /policy/consent`）改写；`/session/*` 链路**只读**这两个标志，绝不自行写入。这是堵住 P0-2 绕过与 P0-5 静默放行的根本手段。
2. **显式披露、绝不静默降级**：mock/real/本地回退在 UI 对话气泡上一律可见（P0-4），与既有「状态面板披露」形成双重保险。
3. **声明即强制**：`/policy` 已声明的边界（能力 boundary、opt-in、年龄同意）必须在运行时被后端真正拦截，而非仅文档约束。
4. **无密钥引入**：密钥仍仅来自环境变量（硬约束），本增量不新增任何密钥/配置项；`consents`/`fullHistoryEnabled` 仅为运行时状态。

---

## 2. 文件清单（相对 `software-prototype/`）

| 操作 | 文件 | 对应缺口 |
|------|------|----------|
| 修改 | `backend/server.py` | P0-2（session 只读）、P0-5（consent 端点 + session 拦截）、P0-3（DELETE 已存在，无需改） |
| 修改 | `backend/services/dialogue.py` | P0-2（移除写标志）、P0-5（intimate 门禁 + `safety.blocked_missing_consent`） |
| 修改 | `app.js` | P0-1（renderPolicy 重写）、P0-3（清空按钮 + 开关语义）、P0-4（addMessage meta + requestAiReply 透传）、P0-5（personaSelect 同意模态） |
| 修改 | `index.html` | P0-3（清空按钮 DOM）、P0-5（同意模态 DOM）、P1-1（折叠说明区，可选） |
| 修改 | `styles.css` | P0-1（boundary 状态色）、P0-4（来源芯片样式）、P0-5（模态样式） |
| 修改 | `backend/tests/test_api_policy.py` | 全部 P0 后端断言 |
| 修改 | `backend/tests/test_frontend_policy.py` | 全部 P0 前端断言 |
| 新增 | `docs/architecture-safety-privacy.md` | 本文档 |

无新增后端/前端源文件；全部增量在既有文件内落地。

---

## 3. 数据结构 / 接口

### 3.1 `state.json` 增量字段

根级新增 `consents`（用于 P0-5）；`fullHistoryEnabled` 行为在 §3.4 重新定义。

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

- 迁移兼容：`load_state()` 之后调用 `_ensure_state_defaults(state)`，对缺失的 `consents` / `adult_content` 字段用默认值补齐，避免旧 state.json 报 `KeyError`。

### 3.2 新增端点 `POST /policy/consent`

- 请求体：
  ```json
  { "scope": "adult_content", "age_confirmed": true, "granted": true }
  ```
- 校验：
  - `scope == "adult_content"`（其余 scope 视为非法 → 400 `unsupported_scope`）；
  - `age_confirmed is True` 且 `granted is True`；否则 → **400 `{error:"age_and_consent_required"}`**。
- 成功（200）：
  ```json
  {
    "consent": { "scope":"adult_content", "granted":true, "age_confirmed":true, "granted_at":"<utc>", "method":"ui" },
    "policy_version": "policy.v1"
  }
  ```
- 副作用：`state["consents"]["adult_content"]` 置位并 `save_state()`。

### 3.3 新增端点 `GET /policy/consent`

- 成功（200）：返回 `state["consents"]["adult_content"]` 当前快照。
- 用于前端初始化 `personaSelect` 是否禁用 intimate、以及测试断言。

### 3.4 `POST /memory/full-history` 扩展（P0-2 强制 opt-in）

既有端点（server.py ~815）原仅读 `enabled`。扩展：

- 请求体：
  ```json
  { "enabled": true, "acknowledged": true }
  ```
- 行为：
  - `enabled == true` 且 `acknowledged is True` → 置 `state["fullHistoryEnabled"]=True`，保存，返回 200 `{enabled:true}`。
  - `enabled == true` 但 `acknowledged != True` → **400 `{error:"explicit_opt_in_required"}`**（堵住「未经确认即开启」）。
  - `enabled == false` → 总是允许（停止/恢复记录，无需 acknowledged），置 `False`，返回 200 `{enabled:false}`。**不删除** `fullHistory` 数组（删除需显式 DELETE）。
- **关键**：`/session/message` 与 `/session/voice-message` 不再以请求体 `fullMemory` 写该标志；session 只读取 `state["fullHistoryEnabled"]`（见 §4a）。

### 3.5 `build_policy()` 增量字段（P0-5 / P1-3）

`privacy` 内新增：
```
adult_content_consent_granted: bool   # = state.consents.adult_content.granted
```
`capabilities.romantic_companion` 内新增：
```
adult_content_consent_granted: bool
```
（便于前端与测试一处读取，与 PRD §4 对齐。）

### 3.6 `dialogue.handle_session_message` 返回结构增量（P0-5）

- `build_safety(persona, *, blocked_missing_consent=False)` 新增可选参数；返回 `reply.safety` 增加字段：
  ```
  safety.blocked_missing_consent: bool   # intimate 且未同意时为 true
  ```
- 当 `persona=="intimate"` 且 `state.consents.adult_content.granted != true`：
  - 不调用真实/模拟 LLM 生成亲密内容；
  - 构造**安全兜底回复**（中性文本，如「需先确认年龄≥18 并同意成人内容边界，才能进入该模式」）；
  - `reply.safety.blocked_missing_consent = true`、`notes` 含 `adult_opt_in_required`；
  - 该轮跳过 `fullHistory` 写入与提醒/记忆提取（兜底不记私聊）。
- `build_session_response` 增加透传参数 `safety_blocked_missing_consent: bool = False`，注入 `reply.safety`。

### 3.7 前端 `addMessage(role, text, meta)` 来源披露参数（P0-4）

- 签名：`addMessage(role, text, meta = {})`
- `meta` 字段：
  | 字段 | 类型 | 含义 |
  |------|------|------|
  | `source` | `"local" \| "api" \| "api_voice"` | 来源通道 |
  | `isMock` | `bool` | provider 为 mock（`debug.provider_is_mock`） |
  | `canClaimRealAi` | `bool` | `providerStatus.can_claim_real_ai` |
  | `mockFallback` | `bool` | 本次真实调用失败显式回退（红/琥珀强调） |
- 气泡底部渲染**来源芯片**（见 §3.8）。

### 3.8 来源芯片文案约定（单一常量，见 §7）

| 条件 | 芯片文本 | 颜色变量 |
|------|----------|----------|
| `source=="local"`（离线本地回退） | `● 本地模拟（未连接后端）` | `--red` |
| `isMock==true`（mock LLM） | `● 模拟 LLM` | `--amber` |
| `canClaimRealAi==true`（真实 AI） | `● 真实 AI` | `--green` |
| `mockFallback==true` | 在以上基础上追加 `（回退）` | `--red` 强调 |

---

## 4. 调用流程（Mermaid）

### (a) session 读 `fullHistoryEnabled`，不再被请求体改写（P0-2）

```mermaid
flowchart TD
  A[Client POST /session/message<br/>body 可能含 fullMemory:true] --> B[server.do_POST]
  B --> C["full_memory = bool(state.fullHistoryEnabled)<br/>（忽略请求体 fullMemory 字段）"]
  C --> D["handle_session_message(full_memory)"]
  D --> E["dialogue: 仅用 full_memory 决定<br/>是否写 fullHistory 数组"]
  E -. 不再写 .-> F["state.fullHistoryEnabled"]
  G["Client POST /memory/full-history<br/>{enabled:true, acknowledged:true}"] --> H["校验 acknowledged→置 state.fullHistoryEnabled=True"]
  H --> C
  I["Client DELETE /memory/full-history"] --> J["清空数组，不影响 enabled 标志"]
```

### (b) intimate 门禁在 session → dialogue 的拦截流（P0-5）

```mermaid
flowchart TD
  A[POST /session/message<br/>persona=intimate] --> B["handle_session_message"]
  B --> C{"state.consents.<br/>adult_content.granted == true?"}
  C -->|是| D["正常生成回复<br/>safety.notes=[adult_opt_in_required]"]
  C -->|否| E["构造安全兜底回复<br/>（不调用 LLM 生成亲密内容）"]
  E --> F["reply.safety.<br/>blocked_missing_consent = true"]
  D --> G["build_session_response"]
  F --> G
  G --> H[前端渲染受限回复<br/>+ 来源芯片]
```

### (c) 气泡来源芯片从 `requestAiReply` → `addMessage` 的透传（P0-4）

```mermaid
flowchart TD
  A["requestAiReply(text)"] --> B{"state.backendOnline?"}
  B -->|否| C["return {source:'local', ...}"]
  B -->|是| D["POST /session/voice-message"]
  D --> E["session.debug:<br/>provider_is_mock, mock_fallback"]
  E --> F["meta = {source, isMock, canClaimRealAi, mockFallback}<br/>（canClaimRealAi 取自 state.providerStatus）"]
  C --> F
  F --> G["addMessage('ai', text, meta)"]
  G --> H["气泡底部渲染来源芯片<br/>（local→红 / mock→琥珀 / real→绿 / 回退→红强调）"]
```

---

## 5. 任务列表（有序、含依赖、按实现顺序）

> 顺序原则：先后端状态/端点（单一可信源），再 session 拦截，再前端，最后测试与 P1。
> P0-2 与 P0-5 都改 session 调用点，**由同一开发轮次在 `server.py` + `dialogue.py` 内协调完成**，避免分头改动冲突。

| # | 任务 | 对应 | 依赖 | 落点 |
|---|------|------|------|------|
| T1 | `state` 增加 `consents` 结构 + `load_state` 迁移补齐 + `fullHistoryEnabled` 改为「启动时回落默认关闭」（ephemeral opt-in） | P0-5, P0-2(#3) | — | `server.py` DEFAULT_STATE / load_state / `_ensure_state_defaults` |
| T2 | `POST /policy/consent` + `GET /policy/consent` 端点（含 400 语义） | P0-5 | T1 | `server.py` do_POST / do_GET |
| T3 | `build_policy()` 增量 `adult_content_consent_granted`（privacy + romantic_companion） | P0-5, P1-3 | T1 | `server.py` build_policy |
| T4 | `POST /memory/full-history` 增加 `acknowledged` 校验（开启必须 acknowledged） | P0-2 | — | `server.py` do_POST |
| T5 | `dialogue.handle_session_message`：移除 `state["fullHistoryEnabled"]=full_memory` 写入；session 只传入读取值 | P0-2 | T1, T4 | `dialogue.py` |
| T6 | `dialogue`：intimate 未同意门禁（安全兜底 + `safety.blocked_missing_consent`）；`build_safety`/`build_session_response` 扩展 | P0-5 | T1, T2 | `dialogue.py` |
| T7 | `server.py` 两处 session 调用点（:753、:268）改为 `full_memory = bool(state.fullHistoryEnabled)`，不再读 body | P0-2 | T5 | `server.py` |
| T8 | 前端 `renderPolicy()` 重写：遍历全部 capabilities 渲染 `status` + `boundary`，含 `companionship`/`office_assistant`；状态色映射；新增成人同意状态行 | P0-1 | T3 | `app.js` + `styles.css` |
| T9 | 前端 `addMessage(role,text,meta)` 来源芯片 + `requestAiReply` 透传 `meta`（isMock / canClaimRealAi / mockFallback / local） | P0-4 | T6(debug 字段) | `app.js` + `styles.css` |
| T10 | 前端「清空完整历史」按钮 + 开关语义澄清（开启走 acknowledged 确认、关闭不删数组、清空调 DELETE） | P0-3 | T4 | `index.html` + `app.js` |
| T11 | 前端 `personaSelect` intimate 同意模态：未同意时禁用 + 触发年龄确认 + 勾选同意 → `POST /policy/consent` | P0-5 | T2 | `index.html` + `app.js` + `styles.css` |
| T12 | 测试：扩展 `test_api_policy.py`（acknowledged 400、session 绕过不写、consent 后 intimate 不拦截、`/policy` 含 consent 字段） | 全部 P0 | T1–T7 | `test_api_policy.py` |
| T13 | 测试：扩展 `test_frontend_policy.py`（renderPolicy boundary 文本、清空按钮标识、来源芯片 DOM/class） | 全部 P0 | T8–T11 | `test_frontend_policy.py` |
| T14 | P1-1 说明页：在「安全策略」面板内新增折叠区，白话汇总 `/policy`（存了什么/没存什么/mock 披露/年龄门禁/删除权） | P1-1 | T3, T8 | `index.html` + `app.js` + `styles.css` |

**关键依赖说明**：T5/T6/T7 围绕同一 `dialogue.py` + `server.py` session 调用点，必须同一轮次实现（避免 P0-2 与 P0-5 在 session 路径上互相覆盖）。T9 依赖 T6 在 `build_session_response.debug` 中新增 `provider_is_mock` 字段（见 §3.6 扩展点，由 T6 一并补 `debug.provider_is_mock = not provider.is_real`）。

---

## 6. 依赖包

**无新增依赖。**

| 层 | 既有依赖 | 本增量 |
|----|----------|--------|
| 后端 | Python 3 标准库（`http.server`、`json`、`os`、`threading`、`unittest`） | 不新增任何包 |
| 前端 | 原生 JS / CSS，无构建工具 | 不新增任何库 |
| 测试 | `unittest` + 标准库 `urllib` | 不新增任何包 |

密钥仍仅来自环境变量（`AI_COMPANION_*`），本增量不引入新密钥或新配置项。

---

## 7. 共享知识（跨文件约定）

1. **状态唯一可信源**：`fullHistoryEnabled` 与 `consents` 由专属端点（`POST /memory/full-history`、`POST /policy/consent`）改写；`/session/*` 仅读，不写。任何「客户端请求体直接置位敏感状态」均为回归，须在 code review 拦截。
2. **披露文案常量（建议抽为前端常量 + 后端返回一致）**：
   - mock LLM：`模拟 LLM`
   - 本地回退：`本地模拟（未连接后端）`
   - 真实 AI：`真实 AI`
   - 回退强调后缀：`（回退）`
   - 成人未同意受限提示（后端兜底文本与前端模态文案保持一致语义）。
3. **状态色映射（CSS 变量，前后端共用语义）**：
   - `blocked` / 本地回退 → `--red`
   - `restricted_*` / `planned_*` / mock → `--amber`
   - `prototype_allowed` / 真实 AI / 同意已授予 → `--green`
   - 中性/未决 → `--muted`
4. **不引入密钥**：所有新增字段均为运行时状态，无 `secret`/`key`；provider 配置继续只走环境变量。
5. **opt-in 生命周期**：`fullHistoryEnabled` 为**本次运行有效**，进程重启经 `load_state` 回落默认关闭（保留已存 `fullHistory` 数组，需显式 DELETE 才清）。`consents.adult_content` 同样不跨重启持久授权（重启回落未授予），以贴合「默认关闭 / 显式同意」精神。
6. **错误码约定**：`explicit_opt_in_required`（P0-2 缺 acknowledged）、`age_and_consent_required`（P0-5 缺同意）、`unsupported_scope`（consent scope 非法）。

---

## 8. 待确认事项（架构师拍板 + 理由，引 PRD §6）

**1. P0-2 session 仍传 `fullMemory:true` 但未 opt-in：忽略字段、按当前状态返回 200（保持兼容），而非 400。**
- 理由：PRD §6(1) 建议项。前端 `requestAiReply` 目前仍发送 `fullMemory: state.fullMemory`；若直接 400 会破坏既有前端调用与「体验连续」。改为服务端忽略该字段、仅以 `state.fullHistoryEnabled` 为准，既堵住绕过又零破坏性。配套：前端发送该字段改为仅作兼容占位，实际开关由 `/memory/full-history` 控制。

**2. P0-5 intimate 未同意：返回安全兜底回复 + `reply.safety.blocked_missing_consent`，而非 403。**
- 理由：PRD §6(2) 建议项。403 会中断对话体验且前端需特殊处理；兜底回复保持通道可用并显式标注拦截原因，符合「不静默降级、UI 显式披露」的硬约束，同时后端已在 `safety` 中机器可读地标记。

**3. 全量历史持久化：opt-in 仅本次运行有效，重启回落默认关闭。**
- 理由：PRD §6(3) 建议项 + 路线图「默认关闭」精神。实现：`load_state()` 强制 `state["fullHistoryEnabled"] = DEFAULT_STATE["fullHistoryEnabled"]`（=False），但**保留 `fullHistory` 数组**（已存数据不丢，删除需显式 DELETE）。避免「曾 opt-in 即永久开」违背默认关闭。

**4. P1-1 说明页：现有「安全策略」面板内新增折叠区，不新建路由。**
- 理由：PRD §6(4) 建议项。原型无构建工具，复用既有 `policyList` 数据与折叠组件成本最低，且避免新增路由与既有 `translate_path` 白名单冲突。

**5. 测试落点：并入现有 `test_api_policy.py` / `test_frontend_policy.py`，不新建文件。**
- 理由：PRD §6(5) 建议项。保持单一真相源，新增断言复用既有 server 线程与文件静态扫描，降低维护面。

---

## 9. 关键风险

1. **T5/T7 与 T6 同改 session 路径**：P0-2 与 P0-5 都触及 `server.py` session 调用点与 `dialogue.py`，若分头实现易互相覆盖或产生不一致的中间态。→ 缓解：T5/T6/T7 同一开发轮次完成（见 §5 依赖说明）。
2. **`fullHistoryEnabled` ephemeral（风险 3 拍板）与既有持久化测试假设冲突**：若未来有测试假定 opt-in 跨重启保留，会失败。→ 缓解：本增量明确该语义，并在 `test_api_policy.py` 注明 opt-in 不跨重启持久。
3. **前端 `requestAiReply` 仍发 `fullMemory` 字段**：后端忽略后，前端 `state.fullMemory` 须严格以 `/memory/full-history` 的 `enabled` 为准同步，避免 UI 开关状态与后端不一致。→ 缓解：T10 重构开关逻辑，删除对 session 请求体写标志的依赖。
4. **intimate 兜底回复被误写入 `fullHistory`**：T6 需确保兜底轮次**不写** `fullHistory`（即使 `full_memory=True`），否则受限内容仍落库。→ 缓解：T6 在拦截分支跳过写入与记忆提取。
5. **来源芯片 `canClaimRealAi` 取值时机**：`requestAiReply` 应在每次调用时取最新 `state.providerStatus.can_claim_real_ai`（已随 `syncProviderStatus` 刷新），避免 stale。→ 缓解：T9 直接使用同步后的 `state.providerStatus`。
6. **回归现有测试**：`renderPolicy` 重写、`addMessage` 签名变更需同步更新 `test_frontend_policy.py` 既有断言（如仍引用旧 DOM 结构）。→ 缓解：T12/T13 一并扩展与校正既有断言。
