# 增量 PRD：可售产品阶段 8 — 可靠性与生产测试（Reliability and Production Testing）

> 项目：3D Hologram AI Companion（软件原型）
> 阶段：Sellable Product Finish Line → Stage 8（长时间运行测试 / 网络故障测试 / Provider 故障测试 / 回归测试自动化）
> 日期：2026-07-22
> 作者：许清楚（Xu / Alice）
> 版本：v1（简单 PRD，不做竞品分析）
> 团队：`software-sellable-p8-reliability`
> 本文档为「可售产品」阶段 8 的**简单 PRD**（默认格式）。仅定义产品目标、用户故事、需求池（含验收标准）、UI 设计稿（CLI 为主）与待确认决策点；工程实现由后续架构文档分解。本阶段交付物是**可重复的测试 / 故障注入 / 回归自动化能力**，而非新用户功能。

---

## 0. 零新增依赖与高风险例外（阶段 8 立场）

> **结论：Stage 8 无需任何新的运行时依赖，也无需突破「零新增依赖」铁律的高风险例外。**

- 后端测试与故障注入**全部基于 Python 3.13 标准库**（`http.server` / `threading` / `urllib` / `tracemalloc` / `subprocess` / `tempfile`），与既有 `qa_independent_verify_s*.py` 黑盒 harness 完全一致。
- 内存增长判定用标准库 **`tracemalloc`**（Python 分配级快照，无需 `psutil`）。进程级 RSS 仅作辅助观测。
- 网络/provider 故障注入**复用既有 stdlib 能力**：`AI_COMPANION_DEVICE_SIMULATE_TRANSPORT_DROP`（已落地的 transport 掉线旋钮）、进程内 `ThreadingHTTPServer` 桩（返回 500/超时，Stage 5 已验证可用）、环境变量驱动的限流/预算/内容安全闸门。
- 前端回归沿用 `node --test frontend/tests/*.test.mjs`（Node 22.22.2，零新增）。
- **唯一需要 Lead 拍板的「非依赖类」例外**：是否为了更真实地模拟延迟/乱序，**在产品源码的 stdlib adapter 里新增可注入的延迟/乱序旋钮**（属源码改动，不引入依赖）。若 Lead 不希望改源码，则由 harness 注入一个可替换的 mock transport 实现同等效果（见 §7 Q3）。

**贯穿要求（继承 Decision Rule）**：可靠性测试本身必须验证故障路径**诚实暴露**——当 provider 挂、网络断、ack 超时、密钥被篡改时，系统返回的必须是明确的 error/blocked/500 `data_unavailable`/诚实的 dropped 记录，**绝不伪装成正常对话或静默丢弃命令**。Stage 8 的测试若只验证「happy path 不崩」而放过「故障被静默掩盖」，即视为测试失败。

---

## 1. 项目信息

| 项 | 值 |
| --- | --- |
| Language | 中文 |
| Programming Language（约束） | 后端：Python 3.13 标准库 `http.server`（**零新增运行时依赖**，沿用既有 `services/` + `tools/` + `runtime-data/` 结构）；前端：原生 JS（无框架），测试用 `node --test`（Node 22.22.2，零新增）。故障注入/测试工具**仅用 stdlib + 已存在的测试基座**，不引入 pytest 插件、第三方 mock 库或 `psutil` 等。 |
| Project Name | `sellable8_reliability` |
| 原始需求 | 为「3D Hologram AI Companion」可售产品阶段 8 产出一份简单 PRD，聚焦**可靠性与生产测试**：长时间运行设备测试（long-run）、网络故障测试（network-failure）、provider 故障测试（provider-failure）、回归测试自动化（regression automation）。把阶段 1–7 已建能力转化为**可一键重复、CI 友好的可靠性证明**，并用故障注入验证「诚实暴露 / 不静默降级」在真实压力与故障下依然成立。 |
| 软件原型位置 | `F:\New project\software-prototype\`（`backend/` Python 标准库 `http.server`，硬编码端口 8787；前端 `index.html` / `app.js` / `frontend/` 原生 JS）。 |
| 本阶段范围 | **可靠性验证能力底座**：新增 4 类可重复测试/故障注入 harness（long-run / network-failure / provider-failure / regression 一键入口），不新增用户可见功能；不新增运行时依赖；所有 harness 沿用既有「独立黑盒 + 隔离 `runtime-data` + UTF-8 JSON 断言 + 非零退出码」范式。 |

### 1.1 评审基线（本 PRD 建立在以下真实代码与测试现状上）

> 已读完：`docs/PRODUCT_ROADMAP.md`、`backend/server.py`（端点与 `save_state`/`load_state`）、`backend/tools/device_control_loop.py`、`backend/services/device_adapters/{base,serial,bluetooth,mock,http}.py`、`backend/services/device_commands.py`、`backend/tests/qa_independent_verify_s5.py`（provider-failure 范式）、`qa_independent_verify_s6.py`、`qa_independent_verify_s7.py`（黑盒 harness 范式）、`backend/tests/test_device_commands_ack.py`、`test_device_transports.py`、`test_device_control_loop.py`、`test_retry_circuit.py`、`test_rate_limit.py`、`frontend/tests/*.test.mjs`，并参照 `docs/prd-sellable7-datasecurity.md` 写法与风格。

| 维度 | 现状（已实现，可直接复用） | 阶段 8 缺口（本阶段须补 = 可靠性验证能力） |
| --- | --- | --- |
| 黑盒测试范式 | `qa_independent_verify_s5/s6/s7.py`：独立 harness、自起 `ThreadingHTTPServer`（端口 8787，占用回退随机端口）、隔离 `runtime-data` 到 `tempfile`、UTF-8 JSON 断言、`check()` 收集器、`sys.exit(1 if fails)`。 | **无 long-run / network-failure 专项 harness**；须新增同类 harness 复刻该范式。 |
| 单元测试 | `backend/tests/test_*.py` 大量覆盖（device_pairing / device_control_loop / device_transports / retry_circuit / rate_limit / content_safety / cost_control / avatar_state / api_*.py 等），用 `python -S -m unittest discover -s tests`（从 `backend/`）跑。 | 缺「一段时间持续运行」与「故障注入下不静默」的独立长期断言。 |
| 设备命令 ack/超时 | `/device/commands` POST 创建；`/device/commands/ack`、`/device/commands/nack` 处理确认；`AI_COMPANION_DEVICE_ACK_TIMEOUT_MS` 控制 ack 超时；超时/拒绝/过期命令记入 `/diagnostics`（`command.ack_timeout` / `command.nack` / `command.expired`）的 `dropped[]`。 | 缺「网络抖动/中断/恢复」下 ack/重连/超时行为的**端到端故障注入 + 诚实记录断言**。 |
| 控制循环重连/退避 | `tools/device_control_loop.py`：指数退避（`BackoffController`，`max_attempts` 默认 10）、连接错误（`URLError`/`OSError`/`TimeoutError`/`DeviceTransportError`）进入 `RECONNECTING`+退避；`max_attempts` 达上限→`STOPPED`（诚实停止，不静默继续）；`AI_COMPANION_DEVICE_POLL_INTERVAL_MS` 默认 2000（200–60000）。 | 需在 harness 中**驱动并观测**该状态机在真实 transport 掉线下的诚实表现。 |
| Transport 掉线注入 | `serial.py`/`bluetooth.py`：`AI_COMPANION_DEVICE_SIMULATE_TRANSPORT_DROP=true` → 抛 `DeviceTransportError`（已落地，被控制循环判为连接错误）。 | 仅支持「掉线」；**延迟 / 乱序**无现成旋钮（见 §7 Q3）。 |
| Provider 故障注入 | Stage 5 harness 已证明：503（无凭据真实 provider / 失败桩服务器触发 `circuit_open`）、429（`rate_limit`/`budget` env）、400（内容安全）、422（临床边界）、403（年龄同意）均返回正确状态 + 诚实 `avatar`（`error`/`blocked`）+ **无 `reply` 字段**。 | 须把这些注入**固化为独立 harness**，并新增「provider 间歇抖动 soak」验证熔断恢复，且纳入回归。 |
| 前端测试 | `frontend/tests/crypto.test.mjs`、`ux-controls.test.mjs`，用 `node --test` 跑（Node 22.22.2）。Stage 7 harness 已示范独立重跑并解析 TAP 输出。 | 回归入口须包含前端测试；可选轻量「测试报告」页（P2）。 |
| 内存/可观测性 | 后端纯 stdlib；`/diagnostics` 已暴露 `avatar.render`、`device_events`、`provider` 等。 | 缺 long-run 下的**内存增长断言**（用 `tracemalloc`）+ 崩溃/诚实降级观测。 |
| 回归入口 | **无**统一的 `run_regression` 脚本。各 harness 需手动逐个跑。 | 须新增**一键入口**（推荐 `scripts/run_regression.py`），按序跑全部既有测试 + 新增 harness，汇总结论，非零退出码。 |

### 1.2 贯穿全产品的硬约束（本阶段不得削弱，继承自全局 + 阶段 1–7）

- **无静默降级 / 诚实披露（Decision Rule）**：故障路径必须**显式暴露**——provider 故障→error/blocked 且 body 无伪装 `reply`；网络断→命令进入 `dropped[]`（`ack_timeout`/`nack`/`expired`）且控制循环进入 `RECONNECTING`/`STOPPED`；密钥/文件篡改→500 `data_unavailable`；绝不静默丢弃命令或假装成功。
- **零新增依赖**：后端仅 Python 3.13 标准库 + 原生 JS/Node 测试；不引入 pytest、mock 库、`psutil`、chaos 工具等（源码内新增延迟旋钮属例外，见 §0 / §7 Q3）。
- **复用既有测试基座**：新 harness 复用 `qa_independent_verify_s*.py` 的隔离范式（独立进程端口 8787、隔离 `runtime-data`、`check()` 收集、`sys.exit` 非零）；不另起炉灶。
- **可重复 + CI 友好**：所有 harness 幂等、可重复执行；失败以**非零退出码**返回，便于接入 CI。
- **真诚测试**：harness 不信任工程师自己的 `test_*.py`——对关键不变量（诚实降级、状态一致、加密落盘稳定）做**独立黑盒真 HTTP 断言**（沿用 s5–s7 风格）。

---

## 2. 产品目标（Product Goals）

**一句话**：阶段 8 把阶段 1–7 的功能正确性，升级为**可在压力与故障下被证明的可靠性**——用「长时间运行 + 网络故障注入 + provider 故障注入 + 一键回归」四把尺子，反复验证产品在真实世界里**不崩、不漏、不伪装**，并且这套验证能**一键复跑、进 CI**。

1. **长时间运行稳定（Long-run）**：在受控 env 下让 server 持续运行 N 轮/分钟，周期性注入真实请求（对话 / 提醒 / 设备命令），断言无崩溃、内存无明显泄漏式增长、状态一致、加密落盘稳定可重载。
2. **故障诚实暴露（Fault honesty）**：通过 network-failure 与 provider-failure 注入，验证后端在「设备网络断/抖/恢复」「provider 503/429/400/422/403」时，设备命令与 avatar 状态**诚实上报错误**，绝不静默丢命令或伪装正常对话（回归阶段 5 行为）。
3. **可重复的回归自动化（Regression automation）**：提供一个**一键入口**，按序执行全部既有 `test_*.py` + `qa_independent_verify_s*.py` + 前端 `*.test.mjs`，汇总结论；任一失败即非零退出，便于 CI 持续守护「可售完成线」不回归。

---

## 3. 用户故事（User Stories）

- **作为 QA 工程师**，我希望一键跑完所有既有测试 + 阶段 8 新增故障注入，得到一份清晰的通过/失败汇总，以便我在每次合并前确信产品没回归、也没偷偷伪装故障。
- **作为 QA 工程师**，我希望有一个长时间运行的 harness，自动注入对话/提醒/设备命令并监控内存与崩溃，以便我不必手动守着进程 8 小时来证明它稳定。
- **作为 QA 工程师**，我希望能注入设备网络抖动/中断/恢复并断言后端诚实记录命令失败（`ack_timeout`/`nack`/`expired`）与重连状态，以便我证明「断网不会悄悄吞掉用户命令」。
- **作为 QA 工程师**，我希望能注入 provider 503/429/400/422/403 并断言 avatar 进入 error/blocked 且无伪装 `reply`，以便阶段 5 的诚实降级在故障压力下依然成立。
- **作为运维/发布负责人**，我希望回归入口以非零退出码失败，并能读到一个聚合报告，以便 CI 能在任何可靠性回归时立刻拦住发布。
- **作为用户（最终受益人）**，我期望产品在长时间运行、网络不稳定、或 AI provider 出问题时，**诚实地告诉我出了什么状况**，而不是假装一切正常或默默丢失我的指令。
- **作为安全审计方**，我希望可靠性测试本身就覆盖「加密落盘在长时间运行后仍可重载、密钥篡改仍诚实报 500」，以便数据安全（阶段 7）在压力下不被悄悄破坏。

---

## 4. 需求池（Requirements Pool）

> 优先级：P0 = 不可妥协核心（Stage 8 必须交付）；P1 = 应做增强；P2 = 可选打磨。
> 横切需求 **「诚实暴露 / 不静默降级」贯穿 P0‑2 / P0‑3 / P1‑1 / P1‑2**，呼应 Decision Rule。
> 所有 harness **零新增依赖**（§0 立场）；复用既有 stdlib 测试基座。

### 4.1 P0 — 不可妥协核心

| 编号 | 需求 | 优先级 | 验收标准 | 关联用户故事 |
| --- | --- | --- | --- | --- |
| P0‑1 | **长时间运行测试 harness（Long-run）**：新增 `backend/tests/qa_long_run.py`（沿用 s7 黑盒范式：自起 `ThreadingHTTPServer` 端口 8787、隔离 `runtime-data` 到 `tempfile`、`check()` 收集、`sys.exit` 非零）。在受控 env 下让 server 持续运行 N 轮（默认见 §7 Q1），周期性注入真实请求（对话 `POST /session/message`、提醒 `POST /memory/reminders`、设备命令 `POST /device/commands`），每轮断言：server 存活、响应 2xx 或诚实错误、无未捕获异常导致进程退出。 | P0 | 1) harness 可配置轮数/时长（env 或参数，默认推荐值见 §7 Q1）；2) 全程无崩溃（进程不退出、无未处理异常）；3) **内存增长断言**：用 `tracemalloc` 在首尾及定期快照，Python 分配峰值增长不超过阈值（推荐 < 15% 或绝对值阈值，见 §7 Q5），且进程 RSS 不单调失控；4) **状态一致**：每轮后 `state.json` 为合法密文信封（若已加密）且可重载、业务读取正常；5) **加密落盘稳定**：长时间运行后 `CryptoStore.is_envelope` 仍成立、`/security/status` 仍 `encryption_enabled`；6) 结束时 `check()` 汇总 Pass/Failed，非零退出码。 | US1, US2, US6 |
| P0‑2 | **网络故障注入 harness（network-failure）**：新增 `backend/tests/qa_network_failure.py`。复用 `AI_COMPANION_DEVICE_SIMULATE_TRANSPORT_DROP=true` 触发 transport 掉线；对延迟/乱序（若无源码旋钮）由 harness 注入可替换的 mock transport（stdlib 实现）模拟。验证后端对设备命令的 **ack / 重连 / 超时** 处理与**诚实报错**，不静默丢命令。 | P0 | 1) 掉线期间下发的命令，在恢复后或对端 nak 时，进入 `/device/commands/pending` 的 `dropped[]`（原因 `ack_timeout` / `nack` / `expired`，取实际语义），**绝不无记录消失**；2) 控制循环在连接错误时进入 `RECONNECTING` + 指数退避（`/diagnostics` 可见），`max_attempts` 耗尽后诚实 `STOPPED`（不静默继续）；3) 恢复后控制循环回到正常轮询、命令可重新下发；4) server 在掉线/恢复过程中不崩溃、不返回伪装成功；5) 复用 §0 的零依赖约束，可替换 mock transport 仅在本 harness 内定义；6) 非零退出码。 | US3, US5 |
| P0‑3 | **Provider 故障注入 harness（provider-failure）**：新增 `backend/tests/qa_provider_failure.py`。复用 Stage 5 已验证的注入手法：503（无凭据真实 provider / 进程内失败桩服务器触发 `circuit_open`）、429（`rate_limit`/`budget` env）、400（内容安全）、422（临床边界）、403（年龄同意）。断言 avatar 进入 error/blocked 且 **body 无伪装 `reply` 字段**，并回归阶段 5 行为。 | P0 | 1) 注入 503/429/400/422/403 各返回**正确状态码 + 正确 `error` + 诚实 `avatar.state∈{error,blocked}`**；2) 所有失败响应 body **不含 `reply` 字段**（不伪装正常对话）；3) `circuit_open` 后可恢复（冷却后新请求回到正常或明确状态，非永久卡死）；4) 额外「provider 间歇抖动 soak」：在 long-run 或独立场景中周期注入 503，断言熔断→恢复循环不崩溃、不静默；5) 非零退出码。 | US4, US5 |
| P0‑4 | **回归自动化一键入口（regression automation）**：新增 `scripts/run_regression.py`（stdlib-only）。按序执行：① 后端 `python -S -m unittest discover -s tests`（从 `backend/`）；② 全部既有独立 harness `python -S tests/qa_independent_verify_s*.py`（含 s4–s7 + 原 `qa_independent_verify.py`，范围见 §7 Q8）；③ 前端 `node --test frontend/tests/*.test.mjs`。聚合每段的通过/失败与退出码，任一失败则整体非零退出。 | P0 | 1) 单一命令跑完上述三段；2) 汇总输出每段的检查数 / 通过 / 失败 / 耗时，并打印整体结论（如 `REGRESSION: PASS` / `REGRESSION: FAIL`）；3) **任一子段失败即整体非零退出码**（CI 可拦截）；4) 不引入第三方依赖，纯 stdlib `subprocess` 编排；5) 路径/二进制解析兼容既有 `.workbuddy/binaries/{python,node}` 约定（与 s7 harness 一致）；6) 推荐同时提供 `npm run regression` 薄包装（见 §7 Q4，仅编排，不新增依赖）。 | US1, US5 |

### 4.2 P1 — 应做增强

| 编号 | 需求 | 优先级 | 验收标准 | 关联用户故事 |
| --- | --- | --- | --- | --- |
| P1‑1 | **崩溃自愈 / 重启一致性**：在 long-run 或独立 harness 中，模拟进程崩溃/重启（kill + 重新起 `ThreadingHTTPServer`），断言从既有（加密）`state.json` 仍可加载、密钥/账本仍可解密、不丢已落盘数据、不出现明文回退。 | P1 | 1) 重启后 `state.json` 仍可被透明解密、业务读取一致；2) 若处于密钥锁定（423）态，重启后仍诚实 `locked`；3) 重启后 `/security/status` 与 `/consents` / `/device/trust` 数据完整；4) 不触发静默降级（见 §0）。 | US2, US6 |
| P1‑2 | **日志与可观测性断言**：harness 断言关键故障在 `/diagnostics` 或标准错误日志中**可被观测且不含密钥/PII 明文泄漏**；故障计数（ack_timeout/nack/expired/circuit_open）在 `/diagnostics` 可查。 | P1 | 1) `/diagnostics` 暴露 recent 故障事件（`device_events.last_event` 含 `command.*`、provider 状态）；2) 日志中不存在明文主密钥、`passphrase`、`companion.local.v1` 明文；3) 故障注入后 `/diagnostics` 出现对应诚实事件而非空缺。 | US5, US6 |
| P1‑3 | **故障注入可配置性**：将故障注入参数（掉线概率/持续时长、provider 故障类型与频率、ack 超时、轮询间隔）提升为 env 或 harness 参数，便于组成不同「故障画像」复用。 | P1 | 1) 关键旋钮（掉线时长、`AI_COMPANION_DEVICE_ACK_TIMEOUT_MS`、轮询间隔、`AI_COMPANION_AI_CIRCUIT_*` 等）可由 harness 入参覆盖；2) 同一 harness 可跑「轻故障 / 重故障」两种画像；3) 不引入新依赖。 | US3, US4 |
| P1‑4 | **性能基线（延迟/吞吐）初版**：在 long-run harness 内记录每类请求（对话/提醒/设备命令）的 p50/p95 延迟与单位时间吞吐，作为后续回归的基线参照（不要求 SLA，仅基线）。 | P1 | 1) long-run 汇总含各请求类型 p50/p95 延迟与吞吐（纯 stdlib `time.perf_counter` 统计）；2) 基线写入可读报告（CLI 即可）；3) 不强制拦截，仅观测/记录。 | US5 |

### 4.3 P2 — 可选打磨

| 编号 | 需求 | 优先级 | 验收标准 | 关联用户故事 |
| --- | --- | --- | --- | --- |
| P2‑1 | **轻量前端「测试报告」页**：在诊断/设置页增加只读区块，展示最近一次回归结论（通过/失败、各段计数、时间戳），呼应透明披露。 | P2 | 1) 原生 JS 只读页/区块，读取由 `scripts/run_regression.py` 产出的 JSON 报告（零依赖）；2) 不重新跑测试，仅展示；3) 失败清晰标注。 | US1, US5 |
| P2‑2 | **Chaos 画像预设**：预置若干「故障画像」（弱网、强网抖动、provider 全天抖动、密钥篡改）作为回归可选项，一键选画像跑全套。 | P2 | 1) 画像定义为 env 组合文件（纯数据，无依赖）；2) `run_regression.py` 支持 `--profile` 选择；3) 默认仍跑「无故障 + 关键故障」最小集。 | US3, US4 |
| P2‑3 | **CI 集成说明文档**：产出 `docs/regression-ci.md` 或 README 段，说明如何在本仓库 CI 调用 `scripts/run_regression.py`、非零退出即阻断。 | P2 | 1) 给出最小 CI 步骤（后端 unittest + 全部 harness + 前端 test）；2) 明确退出码语义；3) 兼容既有 `.workbuddy/binaries` 路径约定。 | US1, US5 |
| P2‑4 | **回归历史趋势**：将每次回归结果（通过率、失败项、耗时）追加到本地 JSONL，便于观察趋势（纯 stdlib 文件追加，不引入 DB）。 | P2 | 1) `run_regression.py` 默认追加一行结果到 `deliverables/regression-history.jsonl`；2) 可被 P2‑1 读取展示；3) 不引入依赖。 | US1 |

---

## 5. 前后端边界建议（关键，本 PRD 拍板建议）

> Stage 8 是测试/故障注入能力，主要在后端 harness 层。以下为**推荐边界**，供架构文档落地；不自行卡住。

### 5.1 后端职责（新增 harness，零依赖）

- **`backend/tests/qa_long_run.py`**：复用 s7 隔离范式；用 `tracemalloc` 做内存断言；周期注入对话/提醒/设备命令；断言存活、状态一致、加密落盘稳定。
- **`backend/tests/qa_network_failure.py`**：设 `AI_COMPANION_DEVICE_SIMULATE_TRANSPORT_DROP=true`（及可选 harness 内 mock transport）；观测 `/device/commands/pending` 的 `dropped[]` 与 `/diagnostics` 控制循环状态（`RECONNECTING`/`STOPPED`）。
- **`backend/tests/qa_provider_failure.py`**：复用 Stage 5 注入手法（失败桩 `ThreadingHTTPServer` + env 限流/预算/内容安全闸门）；断言诚实 error/blocked + 无 `reply`；含「provider 间歇抖动 soak」。
- **`scripts/run_regression.py`**：纯 stdlib `subprocess` 编排三段；聚合非零退出。
- 内存/可观测性断言用 stdlib（`tracemalloc` / `resource` 仅辅助 / `time.perf_counter`），**不引入 `psutil`**。

### 5.2 前端职责（原生 JS / Node 测试）

- 回归入口第三段跑 `node --test frontend/tests/*.test.mjs`（沿用 Stage 7 已验证方式）。
- P2‑1 轻量报告页：原生 JS 只读读取 `run_regression.py` 产出的 JSON，不新增框架。
- 前端测试本身不引入新依赖；如新增故障相关前端单测，仍用 `node --test` + 原生断言。

---

## 6. UI 设计稿（Wireframes，以 CLI 为主）

> 阶段 8 面向 QA/CI，**主交付是 CLI harness 与聚合报告**，无强制用户 UI。以下为各 harness 的终端输出形态（沿用 s7 的 `[PASS]/[FAIL]` 收集器风格）。仅 P2‑1 含可选前端只读报告页。

### 6.1 Long-run harness 终端输出（P0‑1）

```
┌─ QA LONG-RUN — Stage 8 ─────────────────────────────┐
│ 配置: 轮数=500 间隔=2s 注入=[chat,reminder,cmd]      │
│ 端口: 8787 (占用则回退随机)  runtime-data: <tmp>      │
│                                                        │
│ [PASS] 存活检查 第 100/500 轮 (server 200)            │
│ [PASS] 状态一致 第 100 轮 state.json 可重载          │
│ [PASS] 加密稳定 第 100 轮 envelope 成立              │
│ [PASS] tracemalloc 峰值增长 4.2% (<15%)               │
│ ...                                                    │
│ [PASS] 存活检查 第 500/500 轮                          │
│                                                        │
│ 内存: 基线 12.1MB → 峰值 12.6MB (+4.2%)              │
│ 延迟 p50/p95: chat 18/41ms reminder 6/12ms cmd 9/21ms │
│ 崩溃: 0   未捕获异常: 0                               │
└────────────────────────────────────────────────────┘
REGRESSION-LONGRUN: PASS  (exit 0)
```

### 6.2 Network-failure harness 终端输出（P0‑2）

```
┌─ QA NETWORK-FAILURE — Stage 8 ──────────────────────┐
│ 注入: SIMULATE_TRANSPORT_DROP=true 持续 30s 后恢复   │
│                                                        │
│ [PASS] 掉线期间下发 cmd-1 → 恢复后 dropped[ack_timeout]│
│ [PASS] /diagnostics 控制循环=RECONNECTING (退避中)    │
│ [PASS] max_attempts 耗尽 → STOPPED (诚实, 不静默)     │
│ [PASS] 恢复后控制循环回到 POLLING, cmd 可重新下发     │
│ [PASS] 无命令被无记录静默丢弃 (dropped[] 全覆盖)      │
│ [PASS] server 不崩溃 / 不返回伪装成功                │
└────────────────────────────────────────────────────┘
QA-NETFAIL: PASS  (exit 0)
```

### 6.3 Provider-failure harness 终端输出（P0‑3）

```
┌─ QA PROVIDER-FAILURE — Stage 8 ─────────────────────┐
│ 复用 Stage5 注入: 503/429/400/422/403 + 间歇抖动 soak │
│                                                        │
│ [PASS] 503 → 503 {error:provider_not_ready, avatar:error}│
│ [PASS] 503 stub → circuit_open → error (无 reply 字段)  │
│ [PASS] 429 rate_limited → error (无 reply)             │
│ [PASS] 429 budget_exceeded → error (无 reply)          │
│ [PASS] 400 content_safety_violation → blocked (无 reply)│
│ [PASS] 422 clinical_boundary_violation → blocked (无 reply)│
│ [PASS] 403 age_consent_required → blocked (无 reply)    │
│ [PASS] 间歇 503 soak: 熔断→恢复 循环无崩溃/无静默      │
└────────────────────────────────────────────────────┘
QA-PROVIDERFAIL: PASS  (exit 0)
```

### 6.4 回归一键入口聚合报告（P0‑4）

```
┌─ RUN REGRESSION — Stage 8 ──────────────────────────┐
│ [1/3] 后端 unittest discover      : 312 passed  (exit 0)│
│ [2/3] 独立 harness s4..s7 + 原    : 全部 PASS  (exit 0)│
│ [3/3] 前端 node --test *.test.mjs : 19 passed   (exit 0)│
│                                                        │
│ 合计: 检查 已汇总  失败 0  耗时 4m12s                  │
│ 产物: deliverables/regression-latest.json             │
└────────────────────────────────────────────────────┘
REGRESSION: PASS  (exit 0)
# 任一子段失败 → 打印失败项 → exit 1 (CI 拦截)
```

### 6.5 轻量前端「测试报告」页（P2‑1，可选）

```
┌─ 可靠性回归报告（只读）────────────────────────────┐
│ 最近运行: 2026-07-22 14:03   结论: ✅ PASS          │
│  后端 unittest : 312 ✅                        │
│  独立 harness  : s4✅ s5✅ s6✅ s7✅ longrun✅   │
│  前端 test     : 19 ✅                         │
│  long-run: 500 轮 0 崩溃 / 内存 +4.2%         │
│  故障注入: network✅ provider✅ (诚实暴露)     │
│  [ 重新运行需由 CI / 命令行触发 ]              │  ← 只读, 不在此跑
└────────────────────────────────────────────────────┘
```

---

## 7. 待确认问题（Open Questions，需主理人 Lead 拍板）

> 以下均不回问用户，由 Lead 拍板；每条附**推荐默认答案**。

1. **Long-run 默认时长 / 轮数**：默认跑多久、注入多少轮？（对话/提醒/设备命令各多少）
   → **推荐默认**：轮数 **500 轮**、轮间隔 **2s**（≈ 约 17 分钟），每轮混合注入对话 1 次 + 提醒 1 次 + 设备命令 1 次；时长与轮数均由 env/参数可调（如 `AI_COMPANION_LONGRUN_ROUNDS` / `AI_COMPANION_LONGRUN_INTERVAL_MS`）。CI 可采用较短画像（如 100 轮）提速。

2. **Network-failure 用 mock transport 还是真实断网**：阶段 8 的网络故障是进程内 mock transport 掉线/延迟，还是真实操作系统级断网（如禁用网卡 / iptables）？
   → **推荐默认**：**进程内 mock transport + 复用 `AI_COMPANION_DEVICE_SIMULATE_TRANSPORT_DROP`**（端到端在单进程内、零依赖、可重复、CI 友好）。真实 OS 级断网需外部工具/权限、不可重复、且可能波及 CI 环境，**不纳入默认**；如需，列为 P2 可选且须经 Lead 单独批准。

3. **是否新增延迟 / 乱序注入旋钮（源码改动，非依赖）**：当前仅 `SIMULATE_TRANSPORT_DROP`（掉线）可注入。延迟、乱序是否需要产品源码内新增 env 旋钮？
   → **推荐默认**：**不在产品源码新增旋钮**；由 `qa_network_failure.py` 在本 harness 内定义**可替换的 mock transport**（stdlib 实现）模拟延迟/乱序，达成同等故障覆盖且不污染 `services/`。若 Lead 要求产品内置延迟注入，则作为源码改动例外单独评估。

4. **回归入口形式**：一键入口用 `scripts/run_regression.py`（纯 Python）还是 `npm run regression`，还是两者皆有？
   → **推荐默认**：**主入口 `scripts/run_regression.py`（stdlib `subprocess` 编排，零依赖）**；同时提供**薄 `npm run regression` 包装**（仅调用上面的 Python 脚本，不引入前端依赖），方便前端开发者一键触发。两者语义一致、退出码一致。

5. **崩溃 / 内存判定阈值**：long-run 判定「内存泄漏式增长」的阈值？
   → **推荐默认**：用 `tracemalloc` 测 Python 分配峰值，阈值 **增长 < 15%（或绝对值 < 20MB，取先到者）**；并以进程 RSS 作辅助观测但不硬性拦截（RSS 受 GC 与解释器影响）。任一注入轮次 server 进程退出即判崩溃失败。阈值可由 env 覆盖便于调参。

6. **是否要轻量前端「测试报告」页**：阶段 8 是否做 P2‑1 前端只读报告页，还是仅 CLI 汇总？
   → **推荐默认**：**阶段 8 先以 CLI 汇总为主**（P0‑4 已足够 CI 与 QA 使用）；前端只读报告页作为 **P2‑1 可选**，待 CI 跑通、JSON 产物稳定后再做，避免本阶段范围蔓延。

7. **Long-run 是否覆盖 provider 间歇故障 soak**：是否在长时间运行中叠加 provider 503 间歇注入（熔断→恢复）？
   → **推荐默认**：**覆盖**——在 long-run 或独立 `qa_provider_failure.py` 的「间歇抖动 soak」中周期注入 503，验证熔断打开后能在冷却期恢复、全程不崩溃、不静默。这比单点注入更能反映真实生产压力。

8. **回归范围：含哪些 harness**：`run_regression.py` 应跑全部 `qa_independent_verify_s*.py`（s1–s7）还是仅 s4–s7 + 原 `qa_independent_verify.py`？
   → **推荐默认**：跑 **原 `qa_independent_verify.py` + `qa_independent_verify_s4.py` ~ `s7.py`**（即已固化的独立黑盒 harness 全集）+ 全部 `test_*.py` + 前端 `*.test.mjs`。更早的 s1–s3 独立 harness 若不存在或不稳定，由 `test_*.py` 的 unittest 覆盖即可；具体清单以 `backend/tests/` 实际存在的 `qa_independent_verify_s*.py` 为准，Lead 可在 §7 拍板是否强制纳入。

---

> 文档结束。本 PRD 仅定义产品层需求与可靠性验证范围，不涉及架构推导与代码实现；后端能力以 §1.1 基线为准，优先复用既有测试基座、不新建依赖（§0 立场）。待确认问题拍板后，由后续架构文档分解为实施任务。
