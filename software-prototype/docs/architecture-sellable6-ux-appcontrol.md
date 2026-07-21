# 架构设计：可售产品阶段 6 — 用户体验与应用控制（User Experience and App Control）

> 项目：3D Hologram AI Companion（软件原型，可售产品）
> 阶段：Sellable Product Finish Line → Stage 6（First-run setup / permissions / device pairing / settings / memory controls / delete controls）
> 日期：2026-07-21
> 作者：高见远（Bob / software-architect）
> 版本：v1
> 团队：`software-sellable-p6-ux-appcontrol`
> 上游 PRD：`docs/prd-sellable6-ux-appcontrol.md`（增量 PRD v1）
> 路线依据：`docs/PRODUCT_ROADMAP.md`（Stage 6 = User experience and app control）
> 本文档**只做架构设计 + 任务分解，不含实现代码、不 git commit**。主理人（齐活林）已拍板 **8 个待确认问题全部采纳**（见 §0），本设计严格按此落地。

---

## 0. 主理人 8 决策落点（设计硬基线）

| # | 主理人决策 | 本设计落点 |
| --- | --- | --- |
| 1 | **删除范围**：仅删对话记忆（摘要+完整历史）；设备配对 `unpair` 后保留、同意账本 append-only 只追加 `revoked`；不新增后端删除端点，复用 `DELETE /memory/*` 与 `POST /device/unpair` | 删除控件在线下走 `DELETE /memory/full-history` + （摘要见 §8 待明确 #2）；离线走 `LocalStateStore.clearAll()`（清摘要+完整历史，保留配对与账本 `revoked`）。后端改动见 §8。 |
| 2 | **导出**：默认原始 JSON，提供匿名化选项（P1-2）；文件名 `companion-data-export-<ts>.json` | `DataControls` 调 `GET /memory/export[?anonymize=true]` 触发 Blob 下载；离线从 `LocalStateStore.exportAll()` 构建同构 JSON。 |
| 3 | **首次向导**：强制完成才能进主界面（本次不做 P2-1 稍后模式） | `SetupWizard` 为强制门禁：`AppController.maybeShowWizard()` 在 boot 时检测 `GET /consents` 的 `policy_agreement.active` 且 `policy_version` 匹配，否则拦截主界面只显向导。 |
| 4 | **设备诚实呈现**：mock 下标注「模拟配对成功，无真实硬件」，不显示「已连接设备」；保留配对入口不隐藏 | `DevicePairingView` 读 `GET /device/adapter/status` 的 `adapter.is_mock`/`transport`；mock 下显式「模拟运行器（无真实硬件）」且**绝不**渲染「已连接真实设备」。`DisclosureHelper` 为唯一渲染出口。 |
| 5 | **撤回门禁**：撤回 `full_history` → `POST /memory/full-history {enabled:false}` + 追加 `revoked`；撤回 `adult_opt_in` → 退回首次向导（视为未授权） | `ConsentController.withdrawFullHistory()` / `withdrawAdultOptIn()`；`adult_opt_in` 撤回触发 `SetupWizard.show()` 重新门禁。 |
| 6 | **设置页**：新增「设置」入口，测试台诊断降级到「关于/诊断」子页，不删既有能力 | `SettingsView` 新增「设置」入口与整合面板；既有 `index.html` 测试台面板保留，重组为「关于/诊断」子页内容，能力不删。 |
| 7 | **记忆开关**：直接复用既有 `fullMemoryToggle` 接线，补全诚实说明与同意联动，不重构 | `app.js` 既有 `fullMemoryToggle` change 监听**不改其 `POST /memory/full-history` 接线**，仅补充诚实文案（`SettingsView` 记忆行）与同意联动（T3 在 `ConsentController` 写/撤 `full_history`）。 |
| 8 | **离线边界**：Local 演示模式（无后端）下，删除/导出作用于本地 `state`；有后端走后端端点 | `state.backendOnline`（来自 `checkBackend()`）为路由开关：true→后端端点；false→`LocalStateStore`（localStorage 镜像）。“本地 `runtime-data/state.json`”在浏览器离线态映射为 `companion.local.v1`（见 §8 #3）。 |

**贯穿硬约束（继承自全局 + 阶段 1/3/4/5，不可削弱）**：零新增依赖；无静默降级（诚实披露）；`is_mock` 仍只来自 `provider_status.build_provider_status()` 与 `device_adapter_status`，前端只渲染、不新造；复用权威来源（记忆走 `/memory/*`、同意走 `consent_ledger`、政策走 `policy_version`）；数据最小化（导出 `anonymize=true` 用稳定哈希替换、丢弃昵称）；记忆最小化（状态机不持久化对话明文）。

---

## 1. 实现方案 + 框架选型

### 1.1 技术约束（与阶段 5 一致，不可削弱）

| 约束 | 本阶段落点 |
| --- | --- |
| 零新增第三方依赖 | 后端仅 Python 3.13 标准库（`http.server`）；前端仅原生 JS（**不引入 React / Vite / MUI / Tailwind / 构建工具**）。阶段 6 **不新增任何后端文件**（例外见 §8，需破例）。新增纯 `.js`/`.css` 文件于 `frontend/`。 |
| 无静默降级 / 诚实披露 | mock/real/离线 一律显式呈现；前端 `DisclosureHelper` 为唯一诚实渲染出口，消费后端 `build_provider_status()` 与 `device_adapter_status` 单一来源；沿用阶段 5 `avatar.applyError`/`toOffline` 的“诚实降级”思路（不变量：非 2xx 不回退本地 mock 假回复）。 |
| 复用权威来源 | 记忆读写走既有 `/memory/*`；同意走既有 `consent_ledger`（经 `GET /consents`、`POST /consents/revoke`）；政策版本走 `GET /policy`；设备走 `/device/*` + `device_adapter_status`。前端不新造 `is_mock`。 |
| 数据最小化 | 导出 `anonymize=true` 复用 `MemoryExporter` 稳定哈希替换与昵称丢弃；删除仅清对话记忆，不删配对记录、不物理删账本。 |

### 1.2 关键设计决策

1. **本阶段本质是「前端视图整合 + 少量前端状态机」，后端改动趋近于零**
   - 阶段 6 后端能力（记忆开关/导出/同意账本/政策版本/provider 状态/设备配对/adapter 状态）**均已就绪并暴露为端点**（见 §3 端点契约表）。产品缺口在“用户从未被要求授权、无设置页、无删除/导出入口、披露散落测试台”这层 **UX 闭环**，因此工作量集中在前端。
   - 新增前端模块均为**纯原生 JS 类/状态机**，挂在 `window` 供 `app.js` 编排，加载顺序在 `avatar.js` 之后、`app.js` 之前（见 §2）。

2. **强制门禁 = `SetupWizard` 状态机（前端）**
   - 三步状态机：① 边界说明 → ② 同意政策 v1.0.0 + 年龄确认（不默认勾选）→ ③ 完成。
   - 门禁判定只读后端：调用 `GET /consents`（取 `scopes.policy_agreement.active` + `policy_version`）与 `GET /policy`（取当前 `policy_version`）；当 `policy_agreement.active && 版本匹配` 才放行主界面，否则 `SetupWizard.show()` 拦截。
   - 提交：调用 `ConsentController.grant(...)` 写 `policy_agreement` + `adult_opt_in`（**端点缺口见 §8 #1**）。

3. **整合设置页 = `SettingsView`（前端容器）**
   - 新增「设置」入口按钮（保留测试台面板，将其内容降级为「关于/诊断」子页）。
   - `SettingsView` 聚合 6 个分区：账户与同意 / 记忆控制 / AI 接入状态（诚实披露）/ 设备（诚实配对壳）/ 数据与隐私 / 关于·诊断。
   - 各分区由独立前端模块（`ConsentController` / `MemoryControl` / `DisclosureHelper` / `DevicePairingView` / `DataControls`）渲染，`SettingsView` 负责挂载与刷新。

4. **诚实披露收敛 = `DisclosureHelper`（前端纯函数 + 唯一渲染出口）**
   - 提供 `renderProviderDisclosure(providerStatus)`、`renderDeviceDisclosure(adapterStatus)`、`renderTransportBadge(isMock, transport)`。
   - 所有“mock / limited / real-ready / not_ready / 已连接真实设备”文案**只**由 `DisclosureHelper` 依据后端 `providerStatus`/`adapterStatus` 字段生成；前端任何模块**不得**自行发明 `is_mock` 或“已连接”状态。

5. **离线数据边界 = `LocalStateStore`（前端 localStorage 镜像）**
   - 由 `state.backendOnline`（来自既有 `checkBackend()`）路由：`true` → 后端端点；`false` → `LocalStateStore`（键 `companion.local.v1`，镜像后端 `state.json` 相关字段）。
   - 导出/删除/记忆/配对在离线态全部经 `LocalStateStore`；在线态全部经既有端点。两条路径接口一致，由 `app.js` 路由（`routeDataControl()`）。

6. **记忆开关不重构（决策 #7）**
   - `app.js` 既有 `fullMemoryToggle` 的 `POST /memory/full-history` 接线**保留**；T3 仅在其 change 监听中补充：开启→`ConsentController.grant(full_history)`；关闭→`ConsentController.revoke(full_history)`（P1-3 撤回）；并在 `SettingsView` 记忆行补全诚实说明与 30 天保留提示。

7. **诚实降级不变量（复用阶段 5 `with_avatar_error` 思路）**
   - 设置/设备/数据视图遇后端非 2xx → 显式错误提示（中性文案 + 技术细节进「关于/诊断」），**绝不**用本地 mock 假数据冒充成功；网络不可达 → 显式「后端未连接」徽标（复用 `avatar.toOffline()` 与 `connectionLabel()` 的 Local 语义）。

### 1.3 后端改动清单（预计极少）

- **默认：0 个新文件、0 个新端点**（完全复用既有端点，见 §3）。
- **需破例的 2 处最小改动（列为 §8 待明确，由主理人最终拍板）**：
  1. 新增 `POST /consents`（grant）薄端点（~15 行，`consent_ledger.grant()` 已就绪）→ 否则向导无法落盘 `policy_agreement`/`adult_opt_in`，P0-1 验收 #3 不可达。
  2. 扩展既有 `DELETE /memory/full-history` 同时清 `summaryMemory`（1 行）或新增 `DELETE /memory/summary` → 否则“摘要清空”不可达（Lead 决策 #1 + P0-3 验收 #3）。

---

## 2. 文件列表（区分【新建】/【修改】）

### 【新建】

| 文件（相对 `software-prototype/`） | 职责 |
| --- | --- |
| `frontend/setup-wizard.js` | `SetupWizard` 状态机：三步门禁（边界说明→政策+年龄→完成）；`show()/hide()/next()/back()/submit()`；提交时调 `ConsentController.grant()`；撤回 `adult_opt_in` 时被 `AppController` 重新调起。 |
| `frontend/consent.js` | `ConsentController`：读 `GET /consents` + `GET /policy` 判定门禁 `checkGate()`；`grant(scopes, policyVersion, evidence)`；`revoke(scope)`；`withdrawFullHistory()`（关记忆 + 追加 `revoked`）；`withdrawAdultOptIn()`（→ 退回向导）。 |
| `frontend/settings.js` | `SettingsView` + `MemoryControl`：设置页容器与导航（6 分区）；记忆控制行渲染（诚实说明 + 30 天保留 + 状态）；昵称/关系模式控制（P1-5）；挂载 `ConsentController`/`DevicePairingView`/`DataControls`/`DisclosureHelper`。 |
| `frontend/device-pairing-ui.js` | `DevicePairingView`：读 `GET /device/adapter/status` + `GET /device/trust`；`pair()/confirm(token)/unpair()` 接线后端；mock 下经 `DisclosureHelper` 标注「模拟运行器（无真实硬件）」，绝不显示「已连接真实设备」；列出配对记录（P1-4）。 |
| `frontend/data-controls.js` | `DataControls`：导出 `GET /memory/export[?anonymize=true]` → Blob 下载（`companion-data-export-<ts>.json`）；删除 `DELETE /memory/full-history`（+ 摘要，见 §8）+ 二次确认弹窗（输入「删除」才放行）；离线态分支委托 `LocalStateStore`。 |
| `frontend/disclosure.js` | `DisclosureHelper`（共享诚实渲染出口）：`renderProviderDisclosure(providerStatus)`、`renderDeviceDisclosure(adapterStatus)`、`renderTransportBadge(isMock, transport)`、`renderNotReady(isMock, missingConfig)`。纯函数，仅消费后端 `provider_status`/`device_adapter_status` 来源。 |
| `frontend/local-state.js` | `LocalStateStore`（离线边界）：localStorage 键 `companion.local.v1`，镜像后端 `state.json` 相关字段（`summaryMemory`/`fullHistory`/`fullHistoryEnabled`/`nickname`/`persona`/`consents` 摘要/`deviceTrust`/`policyVersion`）；`get/set/clearAll/exportAll`。仅在 `state.backendOnline===false` 时启用。 |
| `frontend/ux-control.css` | 新增样式：向导覆盖层、设置页布局/分区/折叠、删除确认弹窗、诚实披露徽标（mock/limited/real-ready/not_ready/transport）、危险操作红样式、aria 焦点环。 |
| `frontend/tests/ux-controls.test.mjs` | 零依赖纯函数单测（Node 内置 `node:test`+`node:assert`）：门禁判定 `checkGate`、撤回门禁、`DisclosureHelper` 映射（mock 不显示“已连接”）、导出文件名格式、离线 `LocalStateStore` 边界、删除范围常量。 |

### 【修改】

| 文件 | 改动要点 |
| --- | --- |
| `index.html` | `<head>` 引 `frontend/ux-control.css`；`<body>` 在 `avatar.js` 后、`app.js` 前引 `setup-wizard.js`/`consent.js`/`disclosure.js`/`local-state.js`/`device-pairing-ui.js`/`data-controls.js`/`settings.js`；新增「设置」入口按钮、向导覆盖层容器、设置面板容器、删除确认弹窗容器；既有测试台面板保留（重组进「关于/诊断」子页）；补 `aria-label`。 |
| `app.js` | 新增 `maybeShowWizard()`（boot 门禁）、`openSettings()`/`closeSettings()`（导航）、`routeDataControl()`（按 `state.backendOnline` 路由在线/离线）；既有 `fullMemoryToggle` change 监听补充同意联动（T3）；`renderProviderStatus()` 抽出供设置页复用（T5）；`checkBackend()` 已置 `state.backendOnline` 作为离线路由依据；撤回 `adult_opt_in` 触发 `SetupWizard.show()`。 |
| `styles.css` | 最小化改动：仅补充「设置」入口按钮与基础容器类；新视觉全部落 `frontend/ux-control.css`，不与既有冲突。 |

### 【后端 — 默认不改；例外见 §8】

| 文件 | 状态 | 说明 |
| --- | --- | --- |
| `backend/server.py` | **默认不改** | 仅当 §8 #1/#2 拍板破例时，新增 `POST /consents`（grant）与扩展 `DELETE /memory/full-history`。 |
| `backend/services/consent_ledger.py` | **不改** | `grant()` 已就绪，破例时仅由新端点调用。 |

---

## 3. 数据结构和接口（类图，Mermaid）

> 类图描述新增前端模块的状态/职责、与既有 `app.js`/`avatar.js` 的关系，以及它们消费的**既有后端端点契约**（请求/响应形状引用 `docs/API_PROTOCOL.md`）。所有 `is_mock` 仅来自后端 `build_provider_status()` / `device_adapter_status`。

```mermaid
classDiagram
    class AppController {
        <<frontend: app.js (existing, modified)>>
        -state: object
        -els: object
        +checkBackend() void
        +maybeShowWizard() void
        +openSettings() void
        +closeSettings() void
        +routeDataControl() void
        +renderProviderStatus() void
    }

    class SetupWizard {
        <<frontend: frontend/setup-wizard.js>>
        -currentStep: int
        -policyVersion: str
        +show() void
        +hide() void
        +next() void
        +back() void
        +submit(policyAgreed, adultAgreed) void
    }

    class ConsentController {
        <<frontend: frontend/consent.js>>
        +checkGate() bool
        +grant(scopes, policyVersion, evidence) void
        +revoke(scope) void
        +withdrawFullHistory() void
        +withdrawAdultOptIn() void
    }

    class SettingsView {
        <<frontend: frontend/settings.js>>
        -open: bool
        +open() void
        +close() void
        +renderAccountConsent() void
        +renderMemoryControl() void
        +renderDeviceSection() void
        +renderDataSection() void
    }

    class MemoryControl {
        <<frontend: frontend/settings.js>>
        +renderMemoryRow(enabled, retentionMs) void
        +onToggle(enabled) void
    }

    class DevicePairingView {
        <<frontend: frontend/device-pairing-ui.js>>
        +loadStatus() void
        +pair() void
        +confirm(token) void
        +unpair() void
        +renderRecords() void
    }

    class DataControls {
        <<frontend: frontend/data-controls.js>>
        +exportData(anonymize) void
        +requestDelete() void
        +confirmDelete(confirmText) void
    }

    class DisclosureHelper {
        <<frontend: frontend/disclosure.js>>
        +renderProviderDisclosure(providerStatus) str
        +renderDeviceDisclosure(adapterStatus) str
        +renderTransportBadge(isMock, transport) str
        +renderNotReady(isMock, missingConfig) str
    }

    class LocalStateStore {
        <<frontend: frontend/local-state.js>>
        -key: str
        +get(field) any
        +set(field, value) void
        +clearAll() void
        +exportAll() object
    }

    class AvatarStateMachine {
        <<frontend: frontend/avatar.js (existing, reused)>>
        +applyError(error, kind, message) void
        +toOffline() void
    }

    class BackendAPI {
        <<reused endpoints (API_PROTOCOL.md)>>
        GET /consents
        POST /consents/revoke
        GET /policy
        GET /ai/status
        GET /providers/status
        GET /device/adapter/status
        GET /device/trust
        POST /device/pair
        POST /device/pair/confirm
        POST /device/unpair
        GET /memory/summary
        GET /memory/full-history
        POST /memory/full-history
        GET /memory/export
        DELETE /memory/full-history
    }

    AppController ..> SetupWizard : boot gate
    AppController ..> SettingsView : nav
    AppController ..> LocalStateStore : offline routing
    AppController ..> AvatarStateMachine : honest degrade
    SetupWizard ..> ConsentController : submit grant
    ConsentController ..> BackendAPI : GET /consents, POST /consents(revoke)
    SettingsView ..> ConsentController : read/revoke
    SettingsView ..> MemoryControl : memory row
    SettingsView ..> DevicePairingView : device section
    SettingsView ..> DataControls : data section
    SettingsView ..> DisclosureHelper : honest render
    DevicePairingView ..> BackendAPI : /device/adapter/status, /device/pair*
    DevicePairingView ..> DisclosureHelper : mock badge
    DataControls ..> BackendAPI : /memory/export, DELETE /memory/full-history
    DataControls ..> LocalStateStore : offline branch
    DisclosureHelper ..> BackendAPI : provider/device status (single source)
    ConsentController ..> SetupWizard : withdrawAdultOptIn -> re-show
```

**端点契约要点（引用 `API_PROTOCOL.md`，本阶段不再重复定义、只消费）：**
- `GET /consents` → `{policy_version, record_count, scopes:{policy_agreement:{granted,active,policy_version}, adult_opt_in:{...}, full_history:{...}}}`（门禁判定依据）。
- `POST /consents/revoke` `{scope}` → 追加 `revoked` 记录（append-only）。
- `GET /policy` → `{policy_version, effective_date, privacy:{retention:{full_history_retention_ms,...}}, provider_disclosure:{mock_disclosure_required, can_claim_real_ai}}`（当前版本 + 保留期 + 披露）。
- `GET /ai/status` / `GET /providers/status` → 每 provider `is_mock`/`not_ready`/`can_claim_real_ai`/`missing_config`（诚实披露单一来源）。
- `GET /device/adapter/status` → `{adapter:{selected,status,is_mock,transport,missing_config,...}}`（设备诚实呈现单一来源）。
- `GET /device/trust` → `{paired_devices:[{device_id,paired_at}]}`（配对记录列表）。
- `POST /device/pair` → `{pairing_token}`；`POST /device/pair/confirm` `{device_id,token}` → `{paired:true}`；`POST /device/unpair` → `{unpaired:true}`（append `revoked`，保留记录）。
- `GET /memory/export[?anonymize=true]` → `{schema_version:"memory.export.v1", exported_at, anonymized, summaryMemory, fullHistory}`。
- `GET/POST /memory/full-history` → `{enabled}`；`DELETE /memory/full-history` → 清 `fullHistory`（摘要删除见 §8 #2）。

---

## 4. 程序调用流程（时序图，Mermaid）

### 4.1 首次运行授权门禁（P0-1，决策 #3）

```mermaid
sequenceDiagram
    participant U as User
    participant App as AppController(app.js)
    participant W as SetupWizard
    participant C as ConsentController
    participant B as BackendAPI

    App->>C: checkGate()
    C->>B: GET /consents
    C->>B: GET /policy
    B-->>C: {scopes.policy_agreement.active, policy_version}
    B-->>C: {policy_version(current)}
    alt 无有效 policy_agreement 或版本过期
        App->>W: show()  %% 拦截主界面，仅显向导
        U->>W: 步骤1 边界说明 -> 步骤2 勾选政策+成年 -> 步骤3
        W->>C: grant([policy_agreement, adult_opt_in], policyVersion, evidence)
        C->>B: POST /consents (grant)  %% 见 §8 #1
        B-->>C: 200 {scopes...}
        W->>App: hide() -> 进入主界面
    else 已授权且版本匹配
        App->>U: 直接进入主界面
    end
```

### 4.2 记忆开关切换（P0-2，决策 #7 + P1-3）

```mermaid
sequenceDiagram
    participant U as User
    participant S as SettingsView/MemoryControl
    participant A as AppController(fullMemoryToggle)
    participant C as ConsentController
    participant B as BackendAPI

    U->>A: 切换 完整历史 开关
    A->>B: POST /memory/full-history {enabled}
    B-->>A: 200 {enabled}
    alt 开启
        A->>C: grant(full_history, policyVersion)
        C->>B: POST /consents (grant)
        B-->>C: 200
        S->>U: 记忆行显示「已授权·保留≤30天」
    else 关闭(撤回)
        A->>C: revoke(full_history)
        C->>B: POST /consents/revoke {scope:full_history}
        B-->>C: 200 {revoked}
        S->>U: 记忆行回到「关·仅保留摘要」
    end
```

### 4.3 删除 / 导出（P0-3，决策 #1/#2）

```mermaid
sequenceDiagram
    participant U as User
    participant D as DataControls
    participant App as AppController(routeDataControl)
    participant L as LocalStateStore
    participant B as BackendAPI

    Note over U,D: 导出
    U->>D: 导出(原始/匿名)
    alt backendOnline
        D->>B: GET /memory/export?anonymize=<bool>
        B-->>D: memory.export.v1 JSON
    else 离线
        D->>L: exportAll()
        L-->>D: 同构 JSON
    end
    D->>U: Blob 下载 companion-data-export-<ts>.json

    Note over U,D: 删除(二次确认)
    U->>D: 删除我的数据 -> 弹窗
    D->>U: 输入「删除」确认词
    U->>D: 输入「删除」
    D->>App: routeDataControl()
    alt backendOnline
        D->>B: DELETE /memory/full-history (+ 摘要,见 §8 #2)
        B-->>D: 200 {deleted:true}
        Note over D,B: 配对记录保留; 账本仅追加 revoked(不物理删)
    else 离线
        D->>L: clearAll()  %% 清摘要+完整历史; 保留配对与 revoked
    end
    D->>U: 提示「删除不可恢复」
```

### 4.4 设备配对诚实呈现（P0-5，决策 #4）

```mermaid
sequenceDiagram
    participant U as User
    participant V as DevicePairingView
    participant H as DisclosureHelper
    participant B as BackendAPI

    U->>V: 打开设备分区
    V->>B: GET /device/adapter/status
    B-->>V: {adapter:{is_mock, transport, status, missing_config}}
    V->>H: renderDeviceDisclosure(adapterStatus)
    alt is_mock == true
        H-->>V: 「模拟运行器（无真实硬件）」+ transport=mock
        V->>U: 显式标注; 保留[配对][解绑][信任]入口; 绝不显「已连接真实设备」
    else is_mock == false
        H-->>V: 「真实适配器 transport=wifi/ble/serial」
        V->>U: 如实标注真实传输
    end
    U->>V: [配对]
    V->>B: POST /device/pair {device_id}
    B-->>V: {pairing_token}
    V->>B: POST /device/pair/confirm {device_id, token}
    B-->>V: {paired:true}
    V->>B: GET /device/trust
    B-->>V: {paired_devices:[...]}
    V->>U: 状态刷新(无静默降级)
```

### 4.5 Local 离线态数据控制边界（决策 #8）

```mermaid
sequenceDiagram
    participant App as AppController
    participant U as User
    participant D as DataControls
    participant L as LocalStateStore(localStorage)

    App->>App: checkBackend() -> state.backendOnline=false (Local 演示)
    Note over U,D: 离线导出
    U->>D: 导出数据
    D->>L: exportAll()
    L-->>D: 同构 JSON(摘要+完整历史+昵称/关系)
    D->>U: Blob 下载 companion-data-export-<ts>.json
    Note over U,D: 离线删除
    U->>D: 删除(二次确认)
    D->>L: clearAll()
    L-->>D: 清空 summaryMemory + fullHistory
    Note over L: 配对记录(若有)/consent revoked 保留, append-only
    D->>U: 提示「删除不可恢复」
```

---

## 5. 任务列表（T1–T8，按实现顺序，覆盖 P0-1~P0-5 + P1 + P2-4）

> 结构说明：主理人明确枚举 T1→T8 八条工作流，故本阶段任务数 = 8（略超 Bob 默认 5 任务上限，属主理人显式拍板的例外）。每个任务 ≥3 个相关文件；依赖链最短化；前端模块在 `app.js` 前加载。后端默认零改动（例外见 §8）。

### T1 — 向导状态机与 consent 接线（P0-1，决策 #3）
- **源文件**：
  - `frontend/setup-wizard.js`【新，`SetupWizard`：三步门禁 `show/hide/next/back/submit`】
  - `frontend/consent.js`【新，`ConsentController`：`checkGate`/`grant`/`revoke`/`withdrawFullHistory`/`withdrawAdultOptIn`】
  - `index.html`【改，向导覆盖层容器 + 在 `app.js` 前引新模块】
  - `app.js`【改，`maybeShowWizard()` 在 boot 检测 `GET /consents` 门禁】
- **依赖**：无
- **优先级**：P0
- **验收点**：
  - 首次访问无有效 `policy_agreement` → 拦截主界面仅显向导；三步可完成，步骤含政策版本号与生效日期，不默认勾选。
  - 提交后向 `consent_ledger` 写入 `policy_agreement` + `adult_opt_in`（绑定 `policy_version`）；`GET /policy` 版本升级 → 下次启动旧同意失效、强制重走（复用账本版本机制）。
  - 撤回 `adult_opt_in` → `SetupWizard.show()` 重新门禁（视为未授权）。

### T2 — 设置页骨架与导航（P1-1，决策 #6；P0-4 容器）
- **源文件**：
  - `frontend/settings.js`【新，`SettingsView`：6 分区容器 + 导航 + `MemoryControl` 渲染位】
  - `index.html`【改，「设置」入口按钮 + 设置面板容器 + 测试台面板降级为「关于/诊断」子页】
  - `frontend/ux-control.css`【新，设置页/分区/折叠/徽标样式】
- **依赖**：T1（设置页需展示同意状态）
- **优先级**：P1
- **验收点**：
  - 单一「设置」入口覆盖：账户与同意 / 记忆控制 / AI 接入状态 / 设备 / 数据与隐私 / 关于·诊断。
  - 既有测试台诊断细节保留在「关于/诊断」子页，普通用户不被技术字段淹没；不删既有能力。
  - Local 徽标（`connectionLabel()`）在设置页顶部始终反映离线态。

### T3 — 记忆控件接线 + 诚实说明 + 同意联动（P0-2，P1-3，决策 #7）
- **源文件**：
  - `app.js`【改，既有 `fullMemoryToggle` change 监听补充：开启→`ConsentController.grant(full_history)`；关闭→`ConsentController.revoke(full_history)`，并回显】
  - `frontend/settings.js`【改，`MemoryControl.renderMemoryRow`：诚实文案「仅保留摘要与你确认的信息；开启后保留 ≤30 天」+ 同意状态 + 撤回入口】
  - `frontend/consent.js`【改，`withdrawFullHistory()`（`POST /memory/full-history {enabled:false}` + `revoke(full_history)`）；`withdrawAdultOptIn()`】
- **依赖**：T1, T2
- **优先级**：P0
- **验收点**：
  - 开关初始态来自 `GET /memory/full-history`（默认 OFF）；切换即调后端并回显。
  - 文案明示保留内容与 30 天保留期；开启动作同时写/更新 `full_history` 同意；撤回 → 记忆开关回 OFF、主界面相关能力按边界收敛、账本追加 `revoked`（append-only、不编辑历史）。

### T4 — 删除 / 导出控件（P0-3，P1-2，决策 #1/#2）
- **源文件**：
  - `frontend/data-controls.js`【新，`DataControls`：`exportData(anonymize)`→Blob 下载；`requestDelete`/`confirmDelete(confirmText)`→`DELETE` + 二次确认】
  - `index.html`【改，删除确认弹窗容器（含确认词输入、导出格式选项）+ 数据与隐私分区挂载点】
  - `app.js`【改，`routeDataControl()` 按 `state.backendOnline` 路由在线/离线】
- **依赖**：T2, T7（离线分支依赖 `LocalStateStore`）
- **优先级**：P0
- **验收点**：
  - 导出调 `GET /memory/export`（默认原始 JSON，可选 `anonymize=true`）触发下载，文件名 `companion-data-export-<ts>.json`。
  - 删除弹窗要求输入确认词「删除」才发 `DELETE`；删除后摘要清空、完整历史 purge、提示「不可恢复」、不悄悄保留影子副本。
  - 删除范围仅对话记忆（摘要+完整历史）；配对记录保留、账本 append-only 只追加 `revoked`（Lead 决策 #1）。

### T5 — 诚实披露渲染收敛（P0-4，P0-5 披露部分）
- **源文件**：
  - `frontend/disclosure.js`【新，`DisclosureHelper`：`renderProviderDisclosure`/`renderDeviceDisclosure`/`renderTransportBadge`/`renderNotReady`】
  - `frontend/settings.js`【改，「AI 接入状态」分区消费 `DisclosureHelper` 渲染每 provider `is_mock/not_ready/can_claim_real_ai`；「关于/诊断」子页收敛技术字段】
  - `app.js`【改，`renderProviderStatus()` 抽出供设置页复用；`GET /ai/status` 接入设置页诚实披露】
- **依赖**：T2
- **优先级**：P0
- **验收点**：
  - 设置页读 `/ai/status`（= `build_provider_status()` 输出），逐 provider 显示 mock/limited/real-ready；`not_ready` 显式「缺少配置，未伪装成功」。
  - `Local` 徽标始终反映后端可达性，离线即显 `Local only / Local 演示`；任何「real AI」声明仅当 `can_claim_real_ai=true` 出现。
  - 全站 `is_mock` 仅来自 `provider_status`/`device_adapter_status`，前端不新造。

### T6 — 设备配对 UI 壳（P0-5，P1-4，决策 #4）
- **源文件**：
  - `frontend/device-pairing-ui.js`【新，`DevicePairingView`：`loadStatus`/`pair`/`confirm`/`unpair`/`renderRecords`】
  - `frontend/disclosure.js`【改，`renderDeviceDisclosure` 供设备分区调用】
  - `frontend/settings.js`【改，设备分区挂载 `DevicePairingView`】
- **依赖**：T2, T5
- **优先级**：P0
- **验收点**：
  - 入口读 `device_adapter_status`：`is_mock=true` 明确标注「模拟运行器（无真实硬件）」；绝不显示「已连接真实设备」；保留[配对][解绑][信任]入口。
  - `pair/confirm/unpair` 接线后端（`/device/pair*` + `/device/unpair`），刷新 `GET /device/trust` 列出配对记录（P1-4）；缺失真实适配器时停下并显式说明，不假装成功。

### T7 — 离线边界与本地 state 处理（决策 #8）
- **源文件**：
  - `frontend/local-state.js`【新，`LocalStateStore`：localStorage 键 `companion.local.v1`，镜像后端相关字段；`get/set/clearAll/exportAll`】
  - `app.js`【改，`state.backendOnline`（`checkBackend()` 已置）作为路由开关；`routeDataControl()` 在线→端点、离线→`LocalStateStore`】
  - `frontend/data-controls.js`【改，离线分支委托 `LocalStateStore`】
- **依赖**：无（独立基础，T4 依赖它）
- **优先级**：P0
- **验收点**：
  - `state.backendOnline===true` → 删除/导出/记忆/配对走后端端点；`false`（Local 演示）→ 走 `LocalStateStore`，且不冒充真实服务。
  - 离线删除清本地摘要+完整历史，保留配对与账本 `revoked`；离线导出产出与后端同构 JSON。

### T8 — 无障碍 / aria（P2-4，可选）
- **源文件**：
  - `frontend/setup-wizard.js`【改，全键盘可达 + `aria-label` + 焦点管理（步骤切换焦点移至面板）】
  - `frontend/settings.js`【改，分区折叠 `aria-expanded` + 控件 `aria-label`】
  - `index.html`【改，向导/设置/弹窗关键控件 `aria-label` 与 `role`】
- **依赖**：T1, T2
- **优先级**：P2
- **验收点**：
  - 向导与设置页全键盘可完成；关键控件有 `aria-label`；删除确认弹窗焦点陷阱正确；状态变化经既有 `aria-live` 同步。

---

## 6. 依赖包列表（应为空）

| 包 | 用途 | 状态 |
| --- | --- | --- |
| （无） | 后端仅 Python 3.13 标准库（`http.server`/`json`/`os`/`re`/`datetime` 等）；前端仅原生 JS + 浏览器 CSS + `localStorage`；前端测试用 Node 内置 `node:test`+`node:assert`（零第三方）。**不引入 React / Vite / MUI / Tailwind / 构建工具 / 动画库**。 | 零新增第三方依赖 |

**复用的既有模块（不重写）：**
- 前端：`frontend/avatar.js`（`AvatarStateMachine`：`applyError`/`toOffline` 诚实降级复用）、`frontend/asset-manifest.js`、`app.js` 既有 `apiFetch`/`checkBackend`/`renderProviderStatus`/`connectionLabel`/`syncProviderStatus`。
- 后端端点：§3 `BackendAPI` 列出的全部既有端点（记忆/同意/政策/provider/device/export），**零新端点（例外见 §8）**。

---

## 7. 共享知识（跨文件约定，供工程师实现）

1. **状态对象键命名（沿用 `app.js` `state`）**：`backendOnline`（来自 `checkBackend()`，离线路由依据）、`localDemoMode`（Local 演示占位回复开关，与数据控制无关）、`fullMemory`、`providerStatus`、`policy`、`consents`（T1 新增：`GET /consents` 摘要）、`deviceTrust`（T6 新增：`GET /device/trust`）。新增字段不得与既有冲突。
2. **localStorage / 本地 state 键约定（离线边界）**：离线态本地镜像键 = `companion.local.v1`，值为 JSON，字段同后端 `state.json` 相关项：`{summaryMemory, fullHistory, fullHistoryEnabled, nickname, persona, consents:{policy_version,scopes}, deviceTrust:{paired_devices}, policyVersion}`。`LocalStateStore` 为唯一写入方；在线态永远走后端，不写此键。
3. **诚实披露统一出口（硬红线）**：所有“mock / limited / real-ready / not_ready / 已连接真实设备 / transport”文案**只**由 `DisclosureHelper` 依据后端 `providerStatus`（`build_provider_status()`）与 `adapterStatus`（`device_adapter_status`）生成。任何模块**不得**自行发明 `is_mock` 或声明“已连接真实设备”。mock 下设备必显「模拟运行器（无真实硬件）」。
4. **错误/降级复用 `with_avatar_error` 思路（前端镜像）**：设置/设备/数据视图遇后端非 2xx → 显式错误提示（中性文案 + 技术细节进「关于/诊断」），**绝不**用本地 mock 假数据冒充成功；网络不可达 → `avatar.toOffline()` + `connectionLabel()` 显 `Local only/Local 演示`。`Local` 演示开关仅允许占位 AI 回复，不改变数据控制的诚实边界。
5. **同意门禁判定（单一逻辑）**：`ConsentController.checkGate()` = `GET /consents` 的 `scopes.policy_agreement.active === true` **且** `policy_version === GET /policy` 当前版本。版本升级 → 旧记录 `policy_version` 不匹配 → 门禁失败 → 向导重显（复用 `consent_ledger.has_active_consent` 语义）。
6. **撤回门禁（决策 #5）**：`withdrawFullHistory()` = `POST /memory/full-history {enabled:false}` + `POST /consents/revoke {scope:full_history}`（账本 append-only，不编辑历史）；`withdrawAdultOptIn()` = `POST /consents/revoke {scope:adult_opt_in}` 后 `SetupWizard.show()` 重新门禁。
7. **导出文件名与格式**：文件名固定 `companion-data-export-<ts>.json`（`<ts>` = `YYYYMMDDTHHMMSSZ` 本地时间戳）；导出 body 同 `memory.export.v1`（`summaryMemory`/`fullHistory`）；`anonymize=true` 复用 `MemoryExporter` 稳定哈希替换 + 昵称丢弃（后端已处理，前端只传参）。
8. **删除范围常量（决策 #1）**：删除 = 清对话记忆（摘要 + 完整历史）；**不**删设备配对记录（`unpair` 仅 append `revoked`，记录保留）；**不**物理删同意账本（仅追加 `revoked`）。离线态 `LocalStateStore.clearAll()` 同样只清摘要+完整历史。
9. **加载顺序（index.html）**：`asset-manifest.js` → `avatar.js` → `setup-wizard.js` → `consent.js` → `disclosure.js` → `local-state.js` → `device-pairing-ui.js` → `data-controls.js` → `settings.js` → `app.js`（最后，`app.js` 编排所有模块）。
10. **模块挂载约定**：各前端模块以 IIFE 挂在 `window`（如 `window.SetupWizard`、`window.ConsentController`、`window.SettingsView`、`window.DevicePairingView`、`window.DataControls`、`window.DisclosureHelper`、`window.LocalStateStore`），`app.js` 在 `DOMContentLoaded` 后实例化并编排；纯逻辑（门禁判定/披露映射/导出文件名/离线边界）保持可在 Node `node:test` 下无 DOM 单测。

---

## 8. 待明确事项（架构师认为仍需确认或可能需破例的点）

> 以下为架构级取舍与确需主理人拍板的破例点。默认立场是「零后端改动」，但下列 2 点若不破例，P0-1 / P0-3 关键验收不可达。

1. **【需破例 · 强烈建议】新增 consent GRANT 端点**：当前后端**仅**暴露 `GET /consents`（摘要）与 `POST /consents/revoke`（追加 `revoked`），**无**任何 HTTP 端点写 `active` 同意。`consent_ledger.grant()` 方法已实现但从未被任何端点调用。P0-1 验收 #3（“提交后向 `consent_ledger` 写入 `policy_agreement` + `adult_opt_in`”）与记忆同意联动（T3）**必须**有写入口。
   - **建议**：新增薄端点 `POST /consents`（请求 `{scope, policy_version, evidence?}`；多作用域可批量 `{scopes:[...], policy_version}`），内部调 `consent_ledger.grant()`，约 15 行，零新依赖。
   - **若不破例的代价**：向导只能在离线/local 模式落盘同意，P0-1 的“后端路径授权”验收不可达，且记忆同意联动无写入口。不推荐。

2. **【需破例 · 建议最小改动】摘要删除端点缺失**：既有 `DELETE /memory/full-history` 存在（清 `fullHistory`），但**无** `DELETE /memory/summary`。主理人决策 #1 与 P0-3 验收 #3 明确要求删除范围含“摘要+完整历史”并“删除后摘要清空”。
   - **建议（二选一，均极小）**：(a) 扩展既有 `DELETE /memory/full-history` handler 同时 `state["summaryMemory"]=[]`（1 行，单端点完成删除范围）；或 (b) 新增 `DELETE /memory/summary`。推荐 (a)，不新增端点、符合“不新增删除端点”精神。
   - **若不破例的代价**：删除仅清完整历史、摘要残留，与验收冲突。

3. **【需确认】离线态“本地 `runtime-data/state.json`”的落地形式**：浏览器在 `file://` 或后端不可达时**无法直接写**仓库内 `runtime-data/state.json`（无后端即无文件写入通道）。本设计将离线本地态映射为 `localStorage` 键 `companion.local.v1`（字段同构）。若主理人要求离线也必须落盘到真实 `runtime-data/state.json`，则“Local 演示模式（无后端）”自相矛盾，需至少保留一个最小写入后端——请确认采用 localStorage 映射即可。

4. **【已确认·仅记录】`GET /consents` 摘要足以门禁**：门禁只需 `scopes.policy_agreement.active` + `policy_version`，二者均已在 `GET /consents` 返回；与 `GET /policy` 当前版本比对即可触发重新授权。无需新增字段。

5. **【已确认·仅记录】P2-1 稍后模式本次不做**：决策 #3 明确强制门禁，向导为必经流程，无“稍后设置”入口。

6. **【可延后】i18n 骨架（P2-5）/ 多配对列表（P2-2）/ 定时导出（P2-3）**：均 P2，本阶段不实现；字符串内联、`GET /device/trust` 已返回 `paired_devices` 列表供将来扩展，设备 UI 壳预留列表渲染位。

---

## 9. 任务依赖图（Mermaid graph）

```mermaid
graph TD
    T1[T1 向导状态机+consent接线] --> T2[T2 设置页骨架与导航]
    T1 --> T3[T3 记忆控件接线+同意联动]
    T1 --> T8[T8 无障碍/aria P2]
    T2 --> T3
    T2 --> T5[T5 诚实披露渲染收敛]
    T2 --> T4[T4 删除/导出控件]
    T2 --> T6[T6 设备配对UI壳]
    T2 --> T8
    T5 --> T6
    T7[T7 离线边界+本地state] --> T4
```

> 注：T7 为独立基础（提供 `LocalStateStore`），T4 依赖它实现离线分支；T1 为根；T8（P2 可选）依赖 T1/T2 的 aria 补全。后端默认零改动（§8 #1/#2 为待拍板破例）。
