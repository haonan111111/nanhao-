# 增量 PRD：可售产品阶段 6 — 用户体验与应用控制（User Experience and App Control）

> 项目：3D Hologram AI Companion（软件原型）
> 阶段：Sellable Product Finish Line → Stage 6（First-run setup / permissions / device pairing / settings / memory controls / delete controls）
> 日期：2026-07-21
> 作者：许清楚（Xu / Alice）
> 版本：v1（简单 PRD，不做竞品分析）
> 团队：`software-sellable-p6-ux-appcontrol`
> 本文档为「可售产品」阶段 6 的**简单 PRD**（默认格式）。仅定义产品目标、用户故事、需求池（含验收标准）、UI 设计稿与待确认决策点；工程实现由后续架构文档分解。

---

## 1. 项目信息

| 项 | 值 |
| --- | --- |
| Language | 中文 |
| Programming Language（约束） | 后端：Python 3.13 标准库 `http.server`（**零新增运行时依赖**，沿用既有 `services/` 结构）；前端：原生 JS（**无框架，不引入 React/Vite/MUI/Tailwind**）—— 本约束覆盖默认技术栈，因仓库铁律是「零新运行时依赖」 |
| Project Name | `sellable6_ux_appcontrol` |
| 原始需求 | 为「3D Hologram AI Companion」可售产品阶段 6 产出一份简单 PRD，聚焦**用户体验与应用控制闭环**：首次运行设置、权限授予、设备配对（诚实呈现）、设置页、记忆开关、删除/导出数据控制。把产品从「能跑的 demo / 测试台」变成「用户可控、可信任的可售产品」。 |
| 软件原型位置 | `F:\New project\software-prototype\`（`backend/` Python 标准库 `http.server`；前端 `index.html` / `app.js` / `styles.css` 原生 JS + `frontend/` 模块；mock/real 显式披露） |
| 本阶段范围 | **只做 UX / 应用控制层**，复用既有后端能力，不新建后端端点（除非待确认问题拍板）、不引入新依赖、不改任何源码 |

### 1.1 评审基线（本 PRD 建立在以下真实代码现状上）

> 已读完：`docs/PRODUCT_ROADMAP.md`、`backend/server.py`（端点注册）、`backend/services/provider_status.py`、`backend/services/policy_version.py`、`backend/services/consent_ledger.py`、`backend/services/device_adapter_status.py`、`backend/services/memory_export.py`、`index.html`、`app.js`、`styles.css`。

| 维度 | 现状（已实现，可直接复用） | 阶段 6 缺口（本阶段须补 = UX 闭环） |
| --- | --- | --- |
| 记忆控制 | 后端已暴露 `GET/POST /memory/full-history`（enabled 开关）、`GET /memory/summary`、`GET /memory/export`（JSON，支持 `anonymize`）；`MemoryExporter` 默认 `fullHistory=OFF`，保留窗口 30 天（`AI_COMPANION_FULL_HISTORY_RETENTION_MS`）。前端已有 `fullMemoryToggle`（完整历史）与摘要列表。 | 开关散落在测试台面板，缺乏「我在控制什么数据」的诚实说明与保留期提示；未与用户同意（consent）联动。 |
| 删除 / 导出 | 后端 `GET /memory/export` 已可导出结构化 JSON；CORS 已允许 `DELETE`；`memory_export.purge_expired` 已实现保留期清理。 | **前端无用户入口**：导出下载、删除确认弹窗、删除范围说明均缺失。 |
| 诚实披露（Provider） | `provider_status.build_provider_status()` 是 `is_mock` 单一事实来源；`/ai/status`、`/diagnostics` 已含 per-provider `is_mock / not_ready / can_claim_real_ai`、`mock_disclosure_required`。前端已有 `providerStatusBadge` 与列表、`Local` 离线徽标、`离线演示模式（Local）` 开关（不静默）。 | 披露信息散落在测试台多个面板，未收敛到「设置 / 关于」这样的可信用户视图；普通用户难一眼判断「这是 mock 还是真 AI」。 |
| 权限 / 同意 | 后端 `consent_ledger.py`（schema `consents.v1`，append-only、防篡改）已定义作用域 `adult_opt_in` / `full_history` / `policy_agreement`，并绑定 `policy_version`（v1.0.0，生效 2026-07-20）；政策升级自动失效旧同意、强制重新授权。 | **前端无首次运行授权流程**：同意仅后端结构，用户从未被要求确认；年龄 / 政策门禁未在前端落地。 |
| 设备配对 | 后端 `device_pairing.py` 已暴露 `POST /device/pair`、`/device/pair/confirm`、`POST /device/unpair`、`POST /device/trust`；`device_adapter_status.py` 已暴露 `mock/http/bluetooth/serial` 适配器与 `is_mock`。当前默认 `mock` 运行器（无真实硬件）。 | 前端仅有一个「硬件抽象层」说明面板，**无配对入口、无诚实状态呈现**；若直接做配对按钮易误导用户以为已连真实硬件（违反 Decision Rule）。 |
| 设置聚合 | 当前 `index.html` 把所有能力平铺为一堆测试台面板（Device Simulator / Memory / Tools / Hardware Adapter / Safety Policy / Provider Readiness / Diagnostics / Logs）。 | 缺少面向「用户」而非「测试者」的整合设置页与信息架构。 |

### 1.2 贯穿全产品的硬约束（本阶段不得削弱，继承自全局 + 阶段 1/3/4/5）

- **无静默降级 / 诚实披露（Decision Rule）**：任何缺失能力（真实 provider、真实硬件、SDK）都必须**显式呈现、停下记录、由用户知情感知**，绝不把 mock 伪装成真实、绝不把离线伪装成在线。UX 层同样贯彻：Local 离线徽标、mock 标识、设置里如实展示 provider / 设备状态。
- **mock/real 显式披露**：provider 状态必须来自 `provider_status.build_provider_status()` 单一来源；设备状态必须来自 `device_adapter_status`，前端不自行发明 `is_mock`。
- **配置驱动 / 零新增依赖**：仅 Python 3.13 标准库 + 原生 JS；不引入 React / 构建工具 / UI 框架 / 动画库。新依赖必须先显式申请。
- **复用权威来源**：记忆读写走既有 `/memory/*`；同意走既有 `consent_ledger`；政策版本走 `policy_version`；不新建平行状态。
- **数据最小化**：设置/导出只暴露用户已存于本地的数据；导出 `anonymize=true` 时用稳定哈希替换对话明文，丢弃昵称类字段（沿用 `MemoryExporter` 既有行为）。

---

## 2. 产品目标（Product Goals）

**一句话**：阶段 6 把产品从「工程师/测试者可见的能跑 demo」升级为「终端用户可控、可信任的可售产品」——通过**首次运行授权、用户侧记忆控制、数据删除/导出、诚实的能力披露、以及不虚构硬件的设备配对入口**，把既有后端能力真正交到用户手里，并让「我在和什么、以什么状态交互」对普通人透明。

1. **闭合信任闭环**：把已在后端落地但散落在测试台的能力（记忆开关、导出/删除、provider/设备状态、同意账本）收敛为面向用户的**设置页 + 首次运行向导**，让用户在进入主界面之前先完成知情授权，并能在任何时候查看/撤回/清除自己的数据与同意。
2. **让「诚实」成为可感知的 UX**：provider 的 `is_mock / not_ready`、Local 离线态、设备是 `mock runner` 还是真实硬件，都必须**在用户视图里一眼可见**，呼应全局 Decision Rule——产品宁可显式标注「这是原型 / mock / 离线」，也不冒充「真实在线 AI / 已连硬件」。
3. **设备配对入口诚实化**：硬件在路线 Stage 3 已搭架构但当前是 mock 运行器，因此阶段 6 的 device pairing 只做**UI 壳 + 诚实状态展示 + 真实的配对/解绑动作接线**，绝不虚构硬件能力或静默降级。

---

## 3. 用户故事（User Stories）

- **作为新用户**，我希望首次打开时有一个简短的设置向导（了解边界 → 同意政策 v1.0.0 → 确认我已成年），以便我在知情后再进入主界面，而不是被直接丢进一个不知边界的产品。
- **作为用户**，我希望能清楚看到产品收集 / 不收集什么（隐私、记忆、年龄与临床边界），以便我做出知情的授权决定，而不是默认被采集。
- **作为用户**，我希望能一键开启 / 关闭「完整历史记忆」，并看到「只保留摘要与用户确认信息」的诚实说明和 30 天保留期提示，以便我真正控制自己的数据。
- **作为用户**，我希望能导出我的数据（JSON）并彻底删除，以便我在离开产品时拿回或清除我的信息，而不是被锁死。
- **作为用户**，我希望在设置里清楚看到 AI 是 mock 还是 real、是否 not_ready、是否 Local 离线，以便我不被误导为「真实在线 AI」。
- **作为拥有硬件的用户**，我希望有设备配对入口，并诚实看到当前是 mock 运行器还是真实硬件已连接，以便我知道能力边界、不被虚假「已连接」欺骗。
- **作为用户**，我希望能撤回先前授予的同意（如完整历史），以便我随时收回数据授权，且撤回后产品重新门禁而不是偷偷继续记。
- **作为演示者**，我希望在后端不可达时明确使用 Local 离线演示（徽标显示 Local），以便演示不冒充真实服务、也不静默降级。

---

## 4. 需求池（Requirements Pool）

> 优先级：P0 = 不可妥协核心（Stage 6 必须交付）；P1 = 应做增强；P2 = 可选打磨。
> 横切需求 **「诚实披露」贯穿 P0‑4 / P0‑5 / P1‑4**，呼应 Decision Rule。

### 4.1 P0 — 不可妥协核心

| 编号 | 需求 | 优先级 | 验收标准 | 关联用户故事 |
| --- | --- | --- | --- | --- |
| P0‑1 | **首次运行设置向导**：首次启动强制走向导（边界说明 → 同意 `policy_version` v1.0.0 → 年龄确认），完成后才进入主界面；政策版本升级时强制重新授权。 | P0 | 1) 首次访问检测无 `policy_agreement` 记录即拦截主界面，仅显示向导；2) 向导三步可完成，步骤含政策版本号与生效日期；3) 提交后向 `consent_ledger` 写入 `policy_agreement` + `adult_opt_in`；4) `GET /policy` 返回版本升级时，下次启动判定旧同意失效、强制重走向导（复用账本绑定版本机制）；5) 不降级、不默认勾选。 | US1, US2 |
| P0‑2 | **记忆开关（用户可控制）**：在用户视图提供「完整历史」开关，接线既有 `POST /memory/full-history {enabled}`，默认 OFF，并诚实说明保留内容。 | P0 | 1) 开关初始态来自 `GET /memory/full-history`（默认 OFF）；2) 切换即调后端并回显；3) 文案明示「仅保留摘要与你确认保存的信息；开启后保留 ≤30 天」；4) 开启动作同时向 `consent_ledger` 写入 / 更新 `full_history` 同意；撤回见 P1‑3。 | US3, US7 |
| P0‑3 | **删除 / 导出控制**：提供数据导出（JSON 下载）与彻底删除入口，删除须二次确认。 | P0 | 1) 导出按钮调用 `GET /memory/export`（默认原始 JSON，可选 `anonymize=true`）并触发浏览器下载；2) 删除按钮弹出确认弹窗（见 §6.4），要求用户输入确认词后才发 `DELETE`；3) 删除后摘要清空、完整历史 purge，并提示「删除不可恢复」；4) 删除不悄悄保留影子副本。 | US4 |
| P0‑4 | **诚实披露 Provider 状态（横切）**：设置页如实展示每个 provider 的 `is_mock / not_ready / can_claim_real_ai` 与 `mock_disclosure_required`，Local 离线态始终可见。 | P0 | 1) 设置页读取 `/ai/status`（= `build_provider_status()` 输出），逐 provider 显示 mock / limited / real-ready；2) `not_ready` 显式标注「缺少配置，未伪装成功」；3) 顶部 `Local` 徽标始终反映后端可达性，离线即显示 `Local only / Local 演示`；4) 任何「real AI」声明仅在 `can_claim_real_ai=true` 时出现，否则绝不出现。 | US5, US8 |
| P0‑5 | **诚实设备配对入口（UI 壳 + 状态展示）**：提供配对入口与状态视图，接线既有 `/device/pair*` + `device_adapter_status`，但**绝不虚构硬件能力**。 | P0 | 1) 入口读取 `device_adapter_status`：若 `is_mock=true` 明确标注「模拟运行器（无真实硬件）」；2) 提供「配对 / 解绑 / 信任」动作并接线后端（不实现新硬件协议）；3) 配对成功后状态如实反映，mock 下不显示「已连接真实设备」；4) 无静默降级——缺失真实适配器时停下并显式说明，不假装成功。 | US6 |

### 4.2 P1 — 应做增强

| 编号 | 需求 | 优先级 | 验收标准 | 关联用户故事 |
| --- | --- | --- | --- | --- |
| P1‑1 | **设置页整合**：把散落的测试台面板（Provider / Policy / Diagnostics / Memory / Persona / 昵称）收敛为面向用户的整合设置页（信息架构见 §6.2）。 | P1 | 1) 单一「设置」入口覆盖记忆、AI 接入状态、设备、数据与隐私、关于；2) 测试台诊断细节保留在「关于 / 诊断」子页，普通用户不被技术字段淹没；3) 不删既有能力，仅重组视图。 | US1, US5 |
| P1‑2 | **导出格式选项**：导出时提供「原始 JSON / 匿名化 JSON」选择，接线 `anonymize` 参数。 | P1 | 1) 弹窗含匿名化开关；2) 匿名化导出复用 `MemoryExporter` 稳定哈希替换与昵称丢弃；3) 两种格式均给出文件下载。 | US4 |
| P1‑3 | **同意撤回**：提供撤回 `full_history` / `adult_opt_in` 的入口，撤回后重新门禁。 | P1 | 1) 撤回 `full_history` → 调 `POST /memory/full-history {enabled:false}` 并追加 `revoked` 账本记录；2) 撤回后记忆开关回到 OFF、主界面相关能力按边界收敛；3) 撤回不编辑历史账本（append-only）。 | US3, US7 |
| P1‑4 | **设备配对诚实详情**：配对视图展示适配器传输方式（wifi/ble/serial）、配对记录、解绑动作。 | P1 | 1) 显示 `transport` 与 `is_mock`；2) 列出配对记录（若存在）；3) 解绑动作接线 `/device/unpair` 并刷新状态。 | US6 |
| P1‑5 | **昵称 / 关系模式控制入设置**：把既有昵称、关系模式（persona）控制移入设置页，并诚实说明其写入摘要记忆。 | P1 | 1) 设置页可改昵称 / 关系模式；2) 变更如实反映到 `summaryMemory`；3) 明确「昵称可能被存入摘要」的披露。 | US2 |

### 4.3 P2 — 可选打磨

| 编号 | 需求 | 优先级 | 验收标准 | 关联用户故事 |
| --- | --- | --- | --- | --- |
| P2‑1 | **向导可稍后（非强制）模式**：若主理人拍板「不强制完成才能进主界面」，提供「稍后设置」入口，但首次对话前仍弹出最小边界提示。 | P2 | 1) 提供跳过入口；2) 跳过仍展示一行边界提示；3) 不削弱 P0‑1 的同意记录。 | US1 |
| P2‑2 | **多配对记录列表**：支持查看 / 管理多条设备配对记录。 | P2 | 1) 列表展示多条记录；2) 单条可解绑。 | US6 |
| P2‑3 | **自动 / 定时导出**：提供导出到本地的定时任务（仍零依赖，用既有调度或手动触发）。 | P2 | 1) 可设定周期；2) 产出与手动导出同构的 JSON。 | US4 |
| P2‑4 | **向导无障碍**：向导与设置页键盘可达、ARIA 标签完整、焦点管理正确。 | P2 | 1) 全键盘可完成向导；2) 关键控件有 `aria-label`。 | US1 |
| P2‑5 | **设置页英文 / i18n 骨架**：为设置页预留语言切换骨架（不引入 i18n 库，用既有字符串表）。 | P2 | 1) 至少中/英两语言切换；2) 不新增运行时依赖。 | — |

---

## 5. 前后端边界建议（关键，本 PRD 拍板建议）

> Stage 6 是 UX 闭环，后端能力大多已就绪。以下为**推荐边界**，供架构文档落地；不自行卡住。

### 5.1 后端职责（最小改动 / 复核现状）

- **优先复用既有端点**，不新建：记忆 `GET/POST /memory/full-history`、`GET /memory/summary`、`GET /memory/export`；同意账本（内部 `consent_ledger`）；政策 `GET /policy`（v1.0.0）；状态 `GET /ai/status`、`GET /diagnostics`；设备 `GET /device/adapter/status`、`POST /device/pair*`。
- **仅当待确认问题拍板后才补后端**，例如：若删除范围需含「设备配对记录」，可能需新增 `DELETE /device/unpair-all` 或扩展既有删除端点（见 §7 Q1）。
- **诚实披露零改动**：`is_mock` 仍只来自 `provider_status` 与 `device_adapter_status`；前端只渲染、不新造。

### 5.2 前端职责（原生 JS，整合视图 + 诚实渲染）

- **实现首次运行向导**：在 `app.js` 增加向导状态机（读取 `consent_ledger` 是否已有 `policy_agreement`；提交写账本）。
- **实现整合设置页**：在 `index.html` 增加「设置」入口与面板，把既有 `providerStatusList` / `policyList` / `diagnosticsList` / 记忆控件重组进用户视图；保留 `Local` 徽标与 `离线演示模式` 开关。
- **记忆 / 删除 / 导出控件**：接线 P0‑2 / P0‑3 端点，删除走 `DELETE`（CORS 已允许），导出触发下载。
- **设备配对 UI 壳**：展示 `device_adapter_status`，mock 下显式「模拟运行器」，配对 / 解绑接线既有端点，绝不声称真实硬件。

---

## 6. UI 设计稿（Wireframes，文本 / ASCII）

> 风格：沿用现有测试台原生 CSS（`styles.css` / `frontend/avatar-state.css`），不引入框架。以下为线框，落地由前端实现。

### 6.1 首次运行设置向导（P0‑1）

```
┌─────────────────────────────────────────────┐
│  欢迎使用 桌面 AI 陪伴舱（软件原型）          │
│  ── 步骤 1 / 3：这是什么 ──                 │
│  • 这是原型：AI 由 mock 或你配置的供应商驱动  │
│  • 不收集病历；不替代专业医疗建议            │
│  • 数据默认最小化，完整历史需你主动开启       │
│  [ 下一步 ]                                  │
├─────────────────────────────────────────────┤
│  ── 步骤 2 / 3：同意政策（v1.0.0 · 2026…）──│
│  ☑ 我已阅读并同意《产品政策 v1.0.0》         │  ← 不默认勾选
│  ☑ 我确认我已成年（adult_opt_in）            │
│  [ 上一步 ] [ 开始使用 ]                     │
├─────────────────────────────────────────────┤
│  ── 步骤 3 / 3：完成 ──                      │
│  ✓ 你的同意已记录（policy_agreement / adult） │
│  [ 进入主界面 ]                              │
└─────────────────────────────────────────────┘
```

### 6.2 设置页布局（P1‑1，整合视图）

```
┌──────────────── 设置 ────────────────┐
│ [Local · 已连接 API]   [关闭设置]      │  ← Local 徽标始终反映离线态
│                                       │
│ ▸ 账户与同意                          │
│   政策版本 v1.0.0 · 生效 2026-07-20   │
│   成年确认：已授权 ✓   撤回            │
│                                       │
│ ▸ 记忆控制  (P0-2)                    │
│   [开关] 完整历史记忆  状态：关        │
│   说明：仅保留摘要与你确认的信息；      │
│   开启后保留 ≤30 天。  撤回            │
│                                       │
│ ▸ AI 接入状态  (P0-4 诚实披露)         │
│   LLM : mock / limited / real-ready   │
│   ASR : mock        (mock 标识)        │
│   TTS : mock        (mock 标识)        │
│   ⚠ mock_disclosure_required=true      │
│                                       │
│ ▸ 设备  (P0-5 诚实配对入口)            │
│   适配器：mock runner（无真实硬件）     │
│   [ 配对 ]  [ 解绑 ]  [ 信任 ]         │
│                                       │
│ ▸ 数据与隐私  (P0-3)                   │
│   [ 导出数据 JSON ]  [ 导出(匿名) ]     │
│   [ 删除我的数据… ]  ← 危险操作，红     │
│                                       │
│ ▸ 关于 / 诊断                         │
│   版本、provider 原始状态、diagnostics │
└───────────────────────────────────────┘
```

### 6.3 记忆控制行（P0‑2 / P1‑3）

```
┌─ 记忆控制 ─────────────────────────────┐
│ [●─────] 完整历史记忆     当前：关      │
│ 默认仅保留「摘要记忆」与你确认保存的信息。│
│ 开启后，对话完整历史保留 ≤30 天，可随时  │
│ 导出或删除。                            │
│ 同意状态：未授权（开启即授权 full_history）│
│ [ 开启并授权 ]   [ 撤回授权 ]           │
└────────────────────────────────────────┘
```

### 6.4 删除 / 导出确认弹窗（P0‑3 / P1‑2）

```
┌─ 删除我的数据（不可恢复）─────────────┐
│ 将删除：☐ 摘要记忆  ☑ 完整历史         │  ← 范围见待确认 Q1
│ 导出格式（删除前可先导出）：            │
│   (•) 原始 JSON   ( ) 匿名化 JSON      │
│   [ 先导出 ]                           │
│                                        │
│ 请输入「删除」以确认： [ _________ ]    │
│ [ 取消 ]            [ 确认删除 ]        │  ← 输错禁用
└────────────────────────────────────────┘
```

### 6.5 诚实设备配对状态（P0‑5 / P1‑4）

```
┌─ 设备 ────────────────────────────────┐
│ 适配器：mock runner                     │
│ 传输：mock（无真实硬件）   is_mock=true │
│ 说明：当前为软件原型模拟运行器，未连接   │
│       任何真实显示/麦克风/扬声器硬件。    │
│                                        │
│ [ 配对 ]  [ 解绑 ]  [ 信任 ]           │
│ 配对记录：无                            │
└────────────────────────────────────────┘
```

### 6.6 关键流程（Mermaid）

**首次运行授权门禁（P0‑1）**

```mermaid
flowchart TD
    A[启动应用] --> B{consent_ledger 有<br/>policy_agreement?}
    B -- 否 --> C[显示首次向导 步骤1-3]
    C --> D[用户勾选政策+成年确认]
    D --> E[写入 policy_agreement / adult_opt_in<br/>绑定 policy_version]
    E --> F[进入主界面]
    B -- 是 --> G{policy_version 是否<br/>高于已记录版本?}
    G -- 是 --> C
    G -- 否 --> F
```

**诚实设备配对入口（P0‑5，绝不虚构硬件）**

```mermaid
flowchart TD
    P[打开设备页] --> Q[GET /device/adapter/status]
    Q --> R{is_mock?}
    R -- true --> S[标注: 模拟运行器 无真实硬件]
    R -- false --> T[标注: 真实适配器 transport=wifi/ble/serial]
    S --> U[配对/解绑动作照常接线后端<br/>但绝不显示"已连真实设备"]
    T --> U
    U --> V[状态如实刷新, 无静默降级]
```

---

## 7. 待确认问题（Open Questions，需主理人 / 用户拍板）

1. **删除范围**：「删除我的数据」是仅删对话记忆（摘要 + 完整历史），还是**同时含设备配对记录 / 同意账本**？若含后者，是否需新增后端删除端点（如 `DELETE /device/unpair-all`）或扩展既有 `DELETE`？账本是否因「防篡改 append-only」而只追加 `revoked`、不物理删除？
2. **导出格式**：默认导出是否就是 JSON（后端 `MemoryExporter` 已产出 JSON）？是否默认提供「匿名化」选项（P1‑2）？文件命名 / 字段结构是否需要与未来 Stage 7（数据安全与隐私实现）对齐？
3. **首次设置是否强制完成才能进主界面**：P0‑1 默认「强制」；是否允许 P2‑1「稍后设置」？若允许，主界面在未经同意前应如何收敛能力（例如禁用完整历史）？
4. **设备配对在纯软件原型里如何诚实呈现**：当前默认 `mock` 运行器、无真实硬件。配对按钮在 mock 下点击后呈现什么？（建议：照常接线后端、但 UI 明确「模拟配对成功，无真实硬件」，**不**显示「已连接设备」。）是否需要隐藏配对入口直到真实适配器接入？
5. **同意撤回的下游门禁**：撤回 `full_history` 后，主界面是否同时禁用相关功能、还是仅停止新写入？撤回 `adult_opt_in` 是否应退回首次向导（视为未授权）？
6. **设置页与既有测试台的关系**：阶段 6 是否**替换**掉 `index.html` 的散落面板、还是新增「设置」入口而保留测试台用于开发调试？建议：面向用户的设置页为新入口，测试台诊断细节降级到「关于 / 诊断」子页。
7. **记忆开关与 `fullMemory` 字段的对应**：前端既有 `fullMemoryToggle` 已接线 `POST /memory/full-history`，阶段 6 是否直接复用该接线并补全诚实说明与同意联动，还是重构？建议直接复用、仅补 UX 与同意。
8. **Local 离线演示与删除/导出的交集**：在 `Local 演示` 模式（无后端）下，删除/导出是否作用于本地 `state`（`runtime-data/state.json`）？还是仅在有后端时可用？需明确离线态的数据控制边界。

---

> 文档结束。本 PRD 仅定义产品层需求与 UX 闭环，不涉及架构推导与代码实现；后端能力以 §1.1 基线为准，优先复用、不新建依赖。待确认问题拍板后，由后续架构文档分解为实施任务。
