# 架构设计：可售产品阶段 8 — 可靠性与生产测试（Reliability and Production Testing）

> 项目：3D Hologram AI Companion（软件原型，可售产品）
> 阶段：Sellable Product Finish Line → Stage 8（长时间运行测试 / 网络故障测试 / Provider 故障测试 / 回归测试自动化）
> 日期：2026-07-22
> 作者：高见远（Bob / software-architect）
> 版本：v1
> 团队：`software-sellable-p8-reliability`
> 上游 PRD：`docs/prd-sellable8-reliability.md`（增量 PRD v1，许清楚 / Alice）
> 路线图权威范围：`docs/PRODUCT_ROADMAP.md`「Sellable Product Finish Line」第 8 站
> 参考架构：`docs/architecture-sellable7-datasecurity.md`（阶段 7，风格对齐）、`docs/architecture-sellable6-ux-appcontrol.md`
> 本文档**只做架构设计 + 任务分解，不含实现代码、不 git commit**。主理人（Lead）已对 PRD §7 八条待确认**全部采纳 PM 推荐默认**并额外拍板「零新增运行时依赖铁律」「不改动产品源码」（见 §0）。本设计严格按此落地。

---

## 0. 主理人拍板落点（设计硬基线）

| # | Lead 拍板 | 本设计落点 |
| --- | --- | --- |
| 0-1 | **零新增运行时依赖（铁律）**：后端仅 Python 3.13 stdlib（`http.server`/`threading`/`urllib`/`tracemalloc`/`subprocess`/`tempfile`/`json`/`sys`/`dataclasses`/`enum`）；前端仅原生 JS + `node --test`。**严禁** pytest / mock 库 / `psutil` / chaos 工具。 | 全部新增 harness 与 `run_regression.py` 仅用 stdlib；既有 harness（`qa_independent_verify_s*.py`）**不改造**。 |
| 0-2 | **§7 Q1 默认采纳**：Long-run 默认 **500 轮 / 间隔 2s（≈17 分钟）**，env 可调（`AI_COMPANION_LONGRUN_ROUNDS` / `AI_COMPANION_LONGRUN_INTERVAL_MS`）；CI 短画像 100 轮。 | §1/§4/任务 T2 据此；`run_regression.py` 对 long-run 传 CI 短画像（见 §5 风险点）。 |
| 0-3 | **§7 Q2 默认采纳**：网络故障 = **进程内 mock transport + 复用 `AI_COMPANION_DEVICE_SIMULATE_TRANSPORT_DROP`**；真实 OS 级断网**不纳入默认**。 | 新增 `qa_mock_transport.py`（stdlib 实现 `DeviceAdapter` 接口，模拟延迟/乱序/掉线），不污染 `services/`。 |
| 0-4 | **§7 Q3 默认采纳**：**不在产品源码新增延迟/乱序旋钮**；由 `qa_network_failure.py` 在本 harness 内定义可替换 mock transport。 | 故障注入全部在 harness 内 mock 或 env 驱动；`services/` 零改动。 |
| 0-5 | **§7 Q4 默认采纳**：回归入口 = 主 `scripts/run_regression.py`（stdlib `subprocess` 编排）+ 薄 `npm run regression` 包装（仅调 Python 脚本）。 | T5 据此：Python 主入口 + 根 `package.json` 薄脚本。 |
| 0-6 | **§7 Q5 默认采纳**：内存阈值 = `tracemalloc` 峰值增长 **<15% 或绝对值 <20MB（取先到者）**；server 进程退出即判崩溃；阈值 env 可调。 | T2 `LongRunEngine` 据此断言；`server` 进程为 harness 同进程内的 `ThreadingHTTPServer` 守护线程，线程/进程退出即捕获。 |
| 0-7 | **§7 Q6 默认采纳**：前端只读报告页留 **P2-1 可选**，阶段 8 先做 CLI 汇总。 | 本设计不排期 P2-1（仅 `run_regression.py` 产出 JSON，供将来 P2-1 读）。 |
| 0-8 | **§7 Q7 默认采纳**：Long-run **覆盖 provider 间歇 soak**（周期注入 503，验证熔断→恢复不崩溃）。 | T2 内含 provider 间歇 soak 子场景（复用 T4 的桩服务器逻辑，不另起炉灶）；独立 `qa_provider_failure.py` 也含 soak（T4）。 |
| 0-9 | **§7 Q8 默认采纳**：回归范围 = 原 `qa_independent_verify.py` + `qa_independent_verify_s4.py`~`s7.py` + 全部 `test_*.py` + 前端 `*.test.mjs`。 | `run_regression.py` 枚举实际存在的 harness（见 §2 清单）+ 新增三类 stage-8 harness（同样纳入，避免「自己测自己」）。 |
| 0-10 | **贯穿 Decision Rule（诚实暴露 / 不静默降级）**：所有故障注入测试必须断言故障路径被**诚实暴露**（命令进 `dropped[]`、avatar error/blocked 无 `reply`、篡改→500 `data_unavailable`），绝不验证「happy path 不崩」而放过「故障被静默掩盖」。 | §3/§4 时序、`check()` 断言集、T2–T4 验收点全部以「诚实暴露」为硬断言。 |
| 0-11 | **不改动产品源码**（§0 立场 + §7 Q3）：故障注入全部在 harness 内 mock 或 env 驱动；**不要**为延迟/乱序在产品 `services/` 加旋钮。 | 新增文件全部位于 `backend/tests/`、`scripts/`、`docs/`、`frontend/tests/`（只读报告留 P2）；`backend/services/`、`backend/server.py`、`frontend/*.js` **零改动**。 |

**贯穿硬约束（继承自全局 + 阶段 1–7，不可削弱）**：零新增依赖；无静默降级（诚实披露）；复用既有黑盒测试基座（独立进程端口 8787、隔离 `runtime-data`、`check()` 收集、`sys.exit` 非零、UTF-8 JSON）；可重复 + CI 友好；真诚测试（harness 不信任工程师自己的 `test_*.py`，对关键不变量做独立黑盒真 HTTP 断言）。

---

## 1. 实现方案 + 框架选型

### 1.1 技术约束

| 约束 | 本阶段落点 |
| --- | --- |
| 零新增第三方依赖 | 后端仅 Python 3.13 标准库（`http.server`/`threading`/`urllib`/`tracemalloc`/`subprocess`/`tempfile`/`json`/`sys`/`dataclasses`/`enum`/`argparse`/`time`/`contextlib`）。前端仅原生 JS + `node --test`（Node 22.22.2，零新增）。**不引入 pytest / mock / psutil / chaos**。 |
| 复用既有黑盒范式 | 新增三类 harness（`qa_long_run.py` / `qa_network_failure.py` / `qa_provider_failure.py`）与回归脚本，全部沿用 s5–s7 的隔离范式：独立 `ThreadingHTTPServer`（端口 8787，占用回退随机端口）、隔离 `runtime-data` 到 `tempfile`、`check()` 收集、`sys.exit(1 if fails)`、UTF-8 JSON 断言。**既有 harness 不改造**。 |
| 不改动产品源码 | 故障注入 100% 在 harness 内：env 旋钮（`AI_COMPANION_DEVICE_SIMULATE_TRANSPORT_DROP` 等）由产品既有的 transport 掉线逻辑承接；延迟/乱序由本阶段新增的 **stdlib mock transport**（`qa_mock_transport.py`，实现 `services.device_adapters.base.DeviceAdapter` 接口）在 harness 进程内注入；provider 故障由进程内失败桩 `ThreadingHTTPServer` + env 闸门驱动。**`backend/services/` 与 `backend/server.py` 零改动**。 |
| 诚实暴露（Decision Rule） | 每个故障 harness 的核心断言是「故障被诚实记录/返回」：① 网络掉线期间下发的命令，恢复后/超时时进入 `/device/commands/pending` 的 `dropped[]`（reason=`ack_timeout`/`expired`/`max_attempts_exceeded`）或经 `/device/commands/nack` 进入 `state.deviceCommandDrops`（`command.nack`）；绝不无记录消失。② provider 故障返回正确状态码 + 正确 `error` + 诚实 `avatar.state∈{error,blocked}`，且 **body 不含 `reply` 字段**。③ 控制循环诚实状态机：`RECONNECTING`（掉线/后端不可达）→ `STOPPED`（后端不可达耗尽 `max_attempts`）。④ 篡改密文→500 `data_unavailable`。任何「happy path 不崩但故障被掩盖」均判 FAIL。 |

### 1.2 关键设计决策

1. **公共测试基座（`harness_base.py`，可选提取，Lead §0 建议）**
   - 复用 s7 的隔离范式，抽为共享模块，供三个新 harness 与故障注入工具 import，减少重复且零依赖。
   - 提供：`check(name,ok,detail)` + `_RESULTS` 收集器（UTF-8 打印，`[PASS]/[FAIL]`）；`clear_ai_companion_env()`（清 `AI_COMPANION_*` 继承环境）；`isolate_runtime(tmp)`（同时重定向 `server.DATA_DIR`/`STATE_FILE` 与 `key_manager`/`consent_ledger`/`device_pairing` 模块级常量 + 改写 `KeyManager.__init__.__defaults__` + `KeyManager._default`，对齐 s7 的 `redirect_to_tmp`）；`_Server(port=8787)`（`ThreadingHTTPServer` + 随机回退 + `request()` 用 `urllib`）；`NODE_BIN` 绝对路径常量（兼容 `.workbuddy/binaries/node/versions/22.22.2/node.exe`）；`summarize_and_exit(results)`（聚合 + `sys.exit(1 if fails)`）。

2. **故障注入工具（`qa_fault_inject.py`，共享）**
   - `env_context(**overrides)`：临时设/清 env（复用 s5 范式）。
   - `reset_singletons_and_state()`：`rate_limiter.reset()` + `reset_circuits()` + 清空 `server.STATE_FILE`（对齐 s5 的干净起点）。
   - `_FailHandler(BaseHTTPRequestHandler)` + `start_stub_server()`：返回 **500 / 超时** 的进程内桩服务器，供 provider-failure 触发 `circuit_open`，以及 network-failure 的「后端不可达」场景（触发控制循环 `STOPPED`）。
   - `get_drop_reason_counts(diag)`：从 `/diagnostics` 读 `device_command_drops` 计数与 `device_events.last_event`，便于诚实暴露断言。

3. **可替换 mock transport（`qa_mock_transport.py`，stdlib，不污染产品）**
   - 实现 `services.device_adapters.base.DeviceAdapter` 协议：`MockLatencyAdapter`（注入 `execute` 延迟）、`MockReorderAdapter`（注入命令乱序/丢包）、`DropAlwaysAdapter`（`execute` 直接 `raise DeviceTransportError`，与 `serial_stub` 掉线同语义）。
   - 仅在本 harness 进程内实例化并注入 `DeviceControlLoop`（via `run_once(client, adapter=...)`），**不触碰 `services/`**。
   - 与 `AI_COMPANION_DEVICE_SIMULATE_TRANSPORT_DROP` 互补：env 旋钮负责「真掉线」语义（serial_stub 路径），mock transport 负责「延迟/乱序」等更细故障画像（产品无旋钮，Lead §7 Q3 拍板不新增）。

4. **Long-run harness（`qa_long_run.py` + `qa_longrun_engine.py` + `qa_longrun_restart.py`）**
   - 自起 `server`（8787/回退），`tracemalloc.start()`，按 `AI_COMPANION_LONGRUN_ROUNDS`(默认 500) / `AI_COMPANION_LONGRUN_INTERVAL_MS`(默认 2000) 循环注入 `POST /session/message`、`POST /memory/reminders`、`POST /device/commands`；每轮断言：server 存活、响应 2xx 或诚实错误、无未捕获异常导致进程退出。
   - `LongRunEngine`：`tracemalloc` 首尾 + 定期快照，断言 Python 分配峰值增长 **<15% 或绝对值 <20MB（先到者）**（阈值 env 可覆盖）；用 `time.perf_counter` 记录 chat/reminder/cmd 的 p50/p95 与吞吐（P1-4 性能基线，纯观测不拦截）；崩溃检测（harness 同进程 `ThreadingHTTPServer` 守护线程，进程/RuntimeError 即捕获）。
   - `qa_longrun_restart.py`（P1-1 崩溃自愈）：`kill` + 重起 `ThreadingHTTPServer`，断言从既有（加密）`state.json` 可重载（`CryptoStore.is_envelope` 仍成立、`load_state` 可读、`/security/status` 仍 `encryption_enabled`、423 锁定态保持）、不丢落盘数据、不出现明文回退。
   - 内含 provider 间歇 soak 子场景（§0 Q7）：周期启停 `_FailHandler` 桩服务器注入 503，验证熔断→恢复循环不崩溃、不静默。

5. **Network-failure harness（`qa_network_failure.py` + `qa_netfail_asserts.py`）**
   - 在**后台线程**跑 `tools.device_control_loop.DeviceControlLoop`（`tools/mock_device_runner.HttpDeviceCommandClient` → 本进程 `server`）。
   - **Phase A（transport drop，后端在线）**：设 `AI_COMPANION_DEVICE_SIMULATE_TRANSPORT_DROP=true`（复用 serial_stub 真实掉线语义）或注入 `DropAlwaysAdapter`；先 `POST /device/commands`（命令进入 `state.deviceCommands`，`last_delivered_at=None`）；循环调用 `GET /device/commands/pending` 触发 `drop_undeliverable_device_commands`，在 `last_delivered_at` 超过 `AI_COMPANION_DEVICE_ACK_TIMEOUT_MS` 后将该命令以 `reason=ack_timeout` 放入响应 `dropped[]` 并记 `command.ack_timeout` 事件；观测 `/diagnostics` 出现 `transport_downgrade` 事件与控制循环 `RECONNECTING`。**诚实断言**：命令绝不无记录消失（`dropped[]` 全覆盖），server 不崩溃、不返回伪装成功。
   - **Phase B（backend unreachable）**：将 `HttpDeviceCommandClient` 指向死端口 / 停掉 server，使 `_reconnect()` 的探针 `get_pending` 失败 → 退避耗尽 `AI_COMPANION_DEVICE_RECONNECT_MAX_ATTEMPTS` → 控制循环诚实 `STOPPED`（`reconnect_exhausted` 事件）。**诚实断言**：不静默继续。
   - **Phase C（recovery）**：恢复后端/transport，重起循环 → `POLLING`，新命令可重新下发并被 `ack`。
   - `qa_netfail_asserts.py`：断言集 `assert_dropped_covered(cmd_ids, pending)` / `assert_loop_state(events, expect)` / `assert_no_silent_drop(diag)` / `assert_no_secret_leak(diag_or_log)`（P1-2：无明文主密钥/`passphrase`/`companion.local.v1`）。
   - **源码级关键发现（务必注意）**：通读 `tools/device_control_loop.py` + `tools/mock_device_runner.py` 后确认——`DeviceControlLoop._reconnect()` 的成功探针是 `client.get_pending`（HTTP 到 **server**）。若仅 adapter transport 掉线（serial_stub 抛 `DeviceTransportError`），`execute` 失败被判为连接错误 → `RECONNECTING`，但探针到 **server 仍可达** → 探针成功 → `backoff.reset()` → 回到 `POLLING` → 下一轮 `execute` 再掉 → **永不触发 `max_attempts` 耗尽 `STOPPED`**。因此「`max_attempts` 耗尽诚实 `STOPPED`」**只对「后端不可达」成立**（Phase B）。这是产品既有的诚实语义（后端在线时持续重试 + 诚实命令掉线记录；后端真死才停）。本 harness 据此分 Phase A（transport drop，验证诚实 `ack_timeout` 掉落 + `RECONNECTING`，循环不静默吞命令）与 Phase B（backend down，验证 `STOPPED`）分别断言，不误判。

6. **Provider-failure harness（`qa_provider_failure.py` + `qa_provider_soak.py`）**
   - 复用 Stage 5 已验证手法（见 s5 harness）：`start_stub_server()` 失败桩 500/超时 → `provider_request_failed` + `circuit_open`；env 驱动 `AI_COMPANION_RATE_LIMIT_LLM_CAPACITY`/`REFILL`（429 `rate_limited`）、`AI_COMPANION_BUDGET_SESSION_TOKENS`（429 `budget_exceeded`）、内容安全（400 `content_safety_violation`）、临床边界（422 `clinical_boundary_violation`）、年龄同意（403 `age_consent_required`）。
   - 断言：① 各故障返回**正确状态码 + 正确 `error` + 诚实 `avatar.state∈{error,blocked}`**；② **所有失败响应 body 不含 `reply` 字段**（不伪装正常对话）；③ `circuit_open` 后冷却可恢复（非永久卡死）。
   - `qa_provider_soak.py`（`ProviderSoakRunner`，§0 Q7）：周期 `start_stub_server()`/`shutdown()` 注入 503 间歇波动，循环请求断言熔断→恢复不崩溃、每次失败均诚实（`error`/`blocked` 无 `reply`）；周期/窗口 env 可配（P1-3）。

7. **回归一键入口（`scripts/run_regression.py` + 根 `package.json`）**
   - 纯 stdlib `subprocess` 按序编排：① `python -S -m unittest discover -s tests`（从 `backend/`）；② 全部独立 harness：`python -S tests/qa_independent_verify.py` + `qa_independent_verify_s4.py`~`s7.py`（枚举 `backend/tests/qa_independent_verify*.py` 实际存在的）+ 新增 `qa_long_run.py`/`qa_network_failure.py`/`qa_provider_failure.py`；③ 前端 `node --test frontend/tests/*.test.mjs`。
   - 聚合每段通过/失败/耗时与退出码；**任一失败整体非零退出**（`sys.exit(1)`）；产出 JSON 汇总 `deliverables/regression-latest.json`（schema 见 §7 #10）。
   - 二进制路径兼容既有 `.workbuddy/binaries/{python,node}` 约定（harness 用 `sys.executable` 跑自身；前端 `node` 用绝对路径常量，对齐 s7 的 `NODE_BIN`）。
   - 对 long-run 传 **CI 短画像**（`AI_COMPANION_LONGRUN_ROUNDS=100`，间隔压缩），避免默认 17 分钟拖垮 CI（见 §5 风险点）。
   - 根 `package.json` 薄 `npm run regression`：仅 `"scripts": {"regression": "python scripts/run_regression.py"}`（或直接调 `.workbuddy/binaries/python/...`），不引入前端依赖。

### 1.3 复用既有模块（不重写、不改造）

| 复用对象 | 用途 | 是否改动 |
| --- | --- | --- |
| `backend/server.py`（`PrototypeHandler` / `load_state` / `save_state` / `build_diagnostics` / `/device/commands/pending` / `/device/commands/nack` / `/diagnostics` / `/security/status`） | 被测黑盒 HTTP 表面 | **零改动** |
| `backend/tools/device_control_loop.py`（`DeviceControlLoop` / `LoopConfig` / `BackoffController` / `load_loop_config_from_env` / `load_backoff_from_env` / `is_connection_error`） | network-failure 在后台线程驱动 | **零改动**（仅 import + 注入 client/adapter） |
| `backend/tools/mock_device_runner.py`（`HttpDeviceCommandClient` / `run_once`） | 循环对 server 发真 HTTP | **零改动** |
| `backend/services/device_adapters/base.py`（`DeviceAdapter` 协议 / `DeviceExecutionResult` / `DeviceTransportError`） | mock transport 实现接口 | **零改动** |
| `backend/services/device_commands.py`（`drop_undeliverable_device_commands` / `ack_timeout_ms` / `nack_device_commands`） | 诚实掉线记录来源 | **零改动** |
| `backend/services/key_manager.py` / `crypto_store.py` | long-run 重启一致性断言（`is_envelope` / `get_key`） | **零改动** |
| `backend/services/retry.py`（`get_circuit_status` / `reset_circuits`） | provider 熔断观测/重置 | **零改动** |
| `backend/services/rate_limit.py`（`rate_limiter.reset`） | 限流闸门重置 | **零改动** |
| 既有 `qa_independent_verify*.py`（s4–s7 + 原） | 回归第二段枚举执行 | **零改动** |
| 前端 `frontend/tests/*.test.mjs` | 回归第三段 | **零改动** |

---

## 2. 文件列表（区分【新建】/【修改】，标注实际存在清单）

### 实际存在的既有 harness 清单（已用 `ls backend/tests/` 核实）

```
backend/tests/qa_independent_verify.py          # 原版（独立黑盒）
backend/tests/qa_independent_verify_s4.py     # Stage 4
backend/tests/qa_independent_verify_s5.py     # Stage 5（avatar 内容管线 / provider 故障范式）
backend/tests/qa_independent_verify_s6.py     # Stage 6
backend/tests/qa_independent_verify_s7.py     # Stage 7（数据安全）
# 注：s1/s2/s3 独立 harness 在本仓库不存在；其覆盖由 test_*.py 的 unittest 承担（PRD §7 Q8 已采纳）
backend/tests/test_*.py                      # 约 40 个 unittest（从 backend/ 跑 unittest discover）
frontend/tests/crypto.test.mjs             # 前端单测
frontend/tests/ux-controls.test.mjs        # 前端单测
```

### 【新建】

| 文件（相对 `software-prototype/`） | 职责 | 所属任务 |
| --- | --- | --- |
| `backend/tests/harness_base.py` | 共享测试基座：`check()`/`_RESULTS` 收集器（UTF-8、`[PASS]/[FAIL]`）、`clear_ai_companion_env()`、`isolate_runtime(tmp)`（对齐 s7 同时重定向 `server`/`key_manager`/`consent_ledger`/`device_pairing` 模块级常量 + `KeyManager.__init__.__defaults__` + `KeyManager._default`）、`_Server(port=8787)`（`ThreadingHTTPServer` + 随机回退 + `request()`）、`NODE_BIN` 绝对路径常量、`summarize_and_exit(results)`。 | T1 |
| `backend/tests/qa_fault_inject.py` | 共享故障注入工具：`env_context(**overrides)`、`reset_singletons_and_state()`、`_FailHandler(BaseHTTPRequestHandler)` + `start_stub_server()`（500/超时桩，供 provider-failure 与 network-failure 的「后端不可达」）、`is_connection_error` 再导出、`get_drop_reason_counts(diag)`。 | T1 |
| `backend/tests/qa_mock_transport.py` | 可替换 stdlib mock transport：实现 `DeviceAdapter` 接口的 `MockLatencyAdapter` / `MockReorderAdapter` / `DropAlwaysAdapter`（延迟/乱序/掉线，不触碰 `services/`）。 | T1 |
| `backend/tests/qa_long_run.py` | Long-run 驱动：起 `server`（8787/回退）、`tracemalloc.start()`、按 env 轮次/间隔循环注入 chat/reminder/cmd、每轮存活/状态/加密断言、崩溃检测、内含 provider 间歇 soak 子场景、`summarize_and_exit`。 | T2 |
| `backend/tests/qa_longrun_engine.py` | `LongRunEngine`：轮次注入调度、`tracemalloc` 快照与峰值增长断言（<15% 或 <20MB，先到者，env 可覆盖）、`time.perf_counter` 性能基线（chat/reminder/cmd 的 p50/p95 与吞吐）。 | T2 |
| `backend/tests/qa_longrun_restart.py` | P1-1 崩溃自愈：`kill`+重起 `ThreadingHTTPServer`、从加密 `state.json` 重载断言（`is_envelope` 成立 / `load_state` 可读 / `/security/status` 仍 `encryption_enabled` / 423 锁定保持）、不丢落盘、不明文回退。 | T2 |
| `backend/tests/qa_network_failure.py` | Network-failure 驱动：后台线程跑 `DeviceControlLoop`；Phase A（transport drop，后端在线 → 诚实 `ack_timeout` 掉落 + `RECONNECTING`）、Phase B（backend unreachable → `STOPPED`）、Phase C（recovery → `POLLING` + 重发可 ack）；复用 `AI_COMPANION_DEVICE_SIMULATE_TRANSPORT_DROP` 与 `DropAlwaysAdapter`。 | T3 |
| `backend/tests/qa_netfail_asserts.py` | 诚实暴露断言集：`assert_dropped_covered()` / `assert_loop_state()` / `assert_no_silent_drop()` / `assert_no_secret_leak()`（P1-2）。 | T3 |
| `backend/tests/qa_provider_failure.py` | Provider-failure 驱动：复用 Stage 5 手法（桩 500 → `circuit_open`；env 闸门 429/400/422/403）；断言诚实 `error`/`blocked` 且无 `reply`；冷却可恢复。 | T4 |
| `backend/tests/qa_provider_soak.py` | `ProviderSoakRunner`：周期启停桩服务器注入 503 间歇波动，验证熔断→恢复不崩溃、不静默；周期/窗口 env 可配（P1-3）。 | T4 |
| `scripts/run_regression.py` | 纯 stdlib `subprocess` 编排三段（unittest / 全部独立 harness / 前端 `node --test`）；聚合通过/失败/耗时/退出码；任一失败整体非零退出；产出 `deliverables/regression-latest.json`；对 long-run 传 CI 短画像。 | T5 |
| `package.json`【根目录新建】 | 薄 `npm run regression` 包装：`"scripts": {"regression": "python scripts/run_regression.py"}`，不引入前端依赖。 | T5 |
| `deliverables/.gitkeep` | 确保 `deliverables/` 目录存在以接收 `regression-latest.json`（P2-4 还可追加 `regression-history.jsonl`）。 | T5 |
| `docs/architecture-sellable8-reliability.md` | 本架构文档。 | — |
| `docs/class-diagram.mermaid` | 类/模块图（Mermaid）。 | — |
| `docs/sequence-diagram.mermaid` | 时序图（Mermaid：long-run / network-failure / provider-failure / regression）。 | — |

### 【修改】

> **本阶段对产品源码零修改（§0 Q3 / §0-11）。** 下列为「新增文件对既有文件的引用方式」，非修改：
- 三个新 harness 与 `qa_fault_inject.py` / `qa_mock_transport.py` 仅 **import** 既有 `server` / `tools.device_control_loop` / `tools.mock_device_runner` / `services.device_adapters.base` / `services.device_commands` / `services.crypto_store` / `services.key_manager` / `services.retry` / `services.rate_limit`，**不改其代码**。
- `run_regression.py` **subprocess 调用** 既有 `qa_independent_verify*.py` 与 `test_*.py` 与前端 `*.test.mjs`，**不改其代码**。

---

## 3. 数据结构和接口（类图 / 模块图，Mermaid）

> 完整类图见 `docs/class-diagram.mermaid`。下图描述新增/复用模块的职责、接口契约与关系。`harness_base` / `qa_fault_inject` / `qa_mock_transport` 为全 stage-8 harness 复用的共享基座；`DeviceControlLoop` / `server.PrototypeHandler` / `CryptoStore` / `KeyManager` 为被测/复用的既有模块（零改动）。

```mermaid
classDiagram
    class HarnessBase {
        <<backend: backend/tests/harness_base.py (new)>>
        +check(name: str, ok: bool, detail: str) bool
        +clear_ai_companion_env() void
        +isolate_runtime(tmp: Path) void
        +NODE_BIN: Path
        +summarize_and_exit(results) int
    }
    class _Server {
        <<backend: backend/tests/harness_base.py (new)>>
        +port: int
        +base: str
        +__init__(port: int)
        +request(path, method, payload) tuple~int,dict,dict~
        +stop() void
    }
    class QaFaultInject {
        <<backend: backend/tests/qa_fault_inject.py (new)>>
        +env_context(**overrides) contextmanager
        +reset_singletons_and_state() void
        +start_stub_server() tuple~ThreadingHTTPServer,thread~
        +get_drop_reason_counts(diag: dict) dict
    }
    class _FailHandler {
        <<backend: backend/tests/qa_fault_inject.py (new)>>
        +do_POST() void
    }
    class MockTransport {
        <<backend: backend/tests/qa_mock_transport.py (new)>>
        +MockLatencyAdapter
        +MockReorderAdapter
        +DropAlwaysAdapter
        +execute(command) DeviceExecutionResult
    }
    class LongRunEngine {
        <<backend: backend/tests/qa_longrun_engine.py (new)>>
        +rounds: int
        +interval_ms: int
        +inject_round(n: int) dict
        +snapshot_tracemalloc() tuple~int,int~
        +assert_memory_growth() bool
        +record_latency(kind, ms) void
        +perf_baseline() dict
    }
    class QaLongRun {
        <<backend: backend/tests/qa_long_run.py (new)>>
        +main() int
        +run_soak_503() int
    }
    class QaLongRunRestart {
        <<backend: backend/tests/qa_longrun_restart.py (new)>>
        +assert_reload_consistency(srv) int
    }
    class NetworkFailureHarness {
        <<backend: backend/tests/qa_network_failure.py (new)>>
        +phase_transport_drop(srv, loop) int
        +phase_backend_down(srv, loop) int
        +phase_recovery(srv, loop) int
    }
    class NetFailAsserts {
        <<backend: backend/tests/qa_netfail_asserts.py (new)>>
        +assert_dropped_covered(cmd_ids, pending) bool
        +assert_loop_state(events, expect) bool
        +assert_no_silent_drop(diag) bool
        +assert_no_secret_leak(text) bool
    }
    class ProviderFailureHarness {
        <<backend: backend/tests/qa_provider_failure.py (new)>>
        +inject_503_circuit(srv) int
        +inject_rate_limit(srv) int
        +inject_budget(srv) int
        +inject_content_safety(srv) int
        +inject_clinical(srv) int
        +inject_age_consent(srv) int
    }
    class ProviderSoakRunner {
        <<backend: backend/tests/qa_provider_soak.py (new)>>
        +run(cycles, window_ms) int
    }
    class RegressionRunner {
        <<backend: scripts/run_regression.py (new)>>
        +run_unittest() dict
        +run_independent_harnesses() dict
        +run_frontend_tests() dict
        +aggregate() dict
        +write_json(path) void
    }
    class DeviceControlLoop {
        <<backend: tools/device_control_loop.py (reused)>>
        +run() LoopReport
        +stop(reason) void
        +state: LoopState
    }
    class HttpDeviceCommandClient {
        <<backend: tools/mock_device_runner.py (reused)>>
        +get_pending(device_id, limit) dict
        +post_event(type, detail) dict
        +ack_commands(command_ids, device_id) dict
        +nack_commands(command_ids, device_id) dict
    }
    class DeviceAdapter {
        <<backend: services/device_adapters/base.py (reused)>>
        +name: str
        +capabilities() list~str~
        +execute(command) DeviceExecutionResult
    }
    class DropUndeliverable {
        <<backend: services/device_commands.py (reused)>>
        +drop_undeliverable_device_commands(state) list
    }
    class ServerHandler {
        <<backend: backend/server.py (reused)>>
        +GET /device/commands/pending
        +POST /device/commands/nack
        +GET /diagnostics
        +GET /security/status
        +POST /session/message
        +POST /memory/reminders
        +POST /device/commands
    }
    class CryptoStore {
        <<backend: services/crypto_store.py (reused)>>
        +is_envelope(text) bool
    }
    class KeyManager {
        <<backend: services/key_manager.py (reused)>>
        +get_key() bytes
    }

    HarnessBase <.. _Server : contains
    HarnessBase <.. QaFaultInject : shared
    HarnessBase <.. MockTransport : shared
    QaLongRun ..> LongRunEngine : drives
    QaLongRun ..> QaLongRunRestart : uses
    QaLongRun ..> QaFaultInject : soak stub
    NetworkFailureHarness ..> DeviceControlLoop : runs in thread
    NetworkFailureHarness ..> NetFailAsserts : asserts
    NetworkFailureHarness ..> QaFaultInject : stub / env
    NetworkFailureHarness ..> MockTransport : inject drop
    ProviderFailureHarness ..> QaFaultInject : stub 500
    ProviderFailureHarness ..> ProviderSoakRunner : soak
    RegressionRunner ..> HarnessBase : exit helper
    DeviceControlLoop ..> HttpDeviceCommandClient : polls
    DeviceControlLoop ..> DeviceAdapter : execute
    HttpDeviceCommandClient ..> ServerHandler : HTTP GET/POST
    ServerHandler ..> DropUndeliverable : dropped[]
    ServerHandler ..> CryptoStore : is_envelope
    ServerHandler ..> KeyManager : get_key
    MockTransport ..|> DeviceAdapter : implements
    QaLongRunRestart ..> CryptoStore : is_envelope
    QaLongRunRestart ..> KeyManager : get_key
```

**关键接口契约（新增 harness 与既有 server 的黑盒契约）**：

- `GET /device/commands/pending?device_id=&limit=` → `device_commands_pending_response(state, limit, device_id)` →
  `{schema_version, device_id, items:[...], count, total_pending, dropped:[{command_id, reason}...]}`，其中 `dropped[].reason ∈ {ack_timeout, expired, max_attempts_exceeded}`（由 `drop_undeliverable_device_commands` 计算）。
- `POST /device/commands/nack` `{command_ids:[...], device_id}` → `nack_device_commands` → 从 pending 移除、记 `command.nack` 事件、追加 `state.deviceCommandDrops`。
- `GET /diagnostics` → `build_diagnostics` → `device_events.last_event`（含 `transport_downgrade` / `reconnect_exhausted` / `command.ack_timeout` / `command.nack` / `command.expired`）、`counts.device_command_drops`、`device_adapter`、`provider`（`circuit_breaker.llm` 等）。
- `GET /security/status` → `{encryption_enabled, algorithm, key_source, passphrase_set, locked, retention:{...}}`（long-run 重启一致性断言用）。
- `POST /session/message` 故障响应：`{error, kind?, avatar:{state,emotion,action}, ...}` 且 **无 `reply` 字段**（诚实暴露硬断言）。
- 控制循环状态机（`tools/device_control_loop.py`）：`IDLE → POLLING → RECONNECTING → (reconnect success) POLLING` / `(max_attempts exhausted) STOPPED`；状态变化经 `POST /device/events` `{type:"loop.state_changed", detail:<json>}` 上报，server 派生 `transport_downgrade` / `reconnect_exhausted` 事件。

---

## 4. 程序调用流程（时序图，Mermaid）

> 完整时序图见 `docs/sequence-diagram.mermaid`。以下覆盖四类关键路径：long-run 注入与重启一致性、network-failure 掉线/恢复、provider-failure 注入与间歇 soak、regression 编排。

### 4.1 Long-run 注入 + 内存/重启一致性（P0-1 / P1-1 / P1-4）

```mermaid
sequenceDiagram
    participant H as qa_long_run(Harness)
    participant E as LongRunEngine
    participant S as Server(ThreadingHTTPServer)
    participant M as tracemalloc
    participant K as CryptoStore/KeyManager
    participant D as /diagnostics & /security/status

    H->>S: isolate_runtime(tmp) + _Server(port=8787)
    H->>M: start()  %% 内存基线快照
    loop 每轮 n ∈ [1..AI_COMPANION_LONGRUN_ROUNDS]
        H->>S: POST /session/message (chat)
        H->>S: POST /memory/reminders (reminder)
        H->>S: POST /device/commands (cmd)
        S-->>H: 200 或诚实错误
        H->>E: record_latency(kind, ms)
        H->>S: GET /security/status + /diagnostics
        H->>K: is_envelope(state.json) ? 可重载 ?
        Note over H: 每轮断言 存活/状态一致/加密稳定
        H->>M: 定期 get_traced_memory()  %% 快照
        H->>H: sleep(AI_COMPANION_LONGRUN_INTERVAL_MS)
    end
    H->>M: 峰值增长 = (peak-base)/base
    alt 增长 ≥15% 且绝对值 ≥20MB
        H->>H: check("内存增长越界") FAIL
    end
    Note over H: 内含 provider 间歇 soak（复用 4.3 桩）
    H->>S: kill + 重起 ThreadingHTTPServer (P1-1)
    H->>K: is_envelope 仍成立 / load_state 可读 / status encryption_enabled
    H->>D: 重启后数据完整一致、423 锁定保持
    H->>M: stop()
    H->>H: summarize_and_exit(_RESULTS)
```

### 4.2 Network-failure：transport drop（后端在线）→ 诚实 `ack_timeout` 掉落 + `RECONNECTING`（P0-2）

```mermaid
sequenceDiagram
    participant H as qa_network_failure(Harness)
    participant S as Server(ThreadingHTTPServer)
    participant C as HttpDeviceCommandClient
    participant L as DeviceControlLoop(thread)
    participant A as Adapter(serial_stub / DropAlways)
    participant D as /diagnostics & /device/commands/pending

    H->>S: isolate + _Server(port=8787)
    H->>S: POST /device/commands (cmdX, device_id=prototype-device)
    S-->>H: 200 (cmdX 入 state.deviceCommands, last_delivered_at=None)
    H->>H: env SIMULATE_TRANSPORT_DROP=true (或注入 DropAlwaysAdapter)
    H->>L: start(DeviceControlLoop, client=C, adapter=A, 短 poll/backoff)
    loop 每轮 poll
        L->>C: GET /device/commands/pending
        C->>S: GET /device/commands/pending
        S->>S: drop_undeliverable (标记 last_delivered_at=now)
        S-->>C: items=[cmdX], dropped=[]
        L->>A: execute(cmdX)
        A-->>L: raise DeviceTransportError (掉线)
        L->>L: is_connection_error=True → RECONNECTING + backoff
        L->>C: POST /device/events loop.state_changed=RECONNECTING
        C->>S: POST /device/events
        S->>S: 派生 transport_downgrade 事件
    end
    H->>H: sleep > AI_COMPANION_DEVICE_ACK_TIMEOUT_MS
    H->>C: GET /device/commands/pending (恢复后一次)
    S->>S: cmdX last_delivered_at 超 ack_timeout → dropped reason=ack_timeout
    S->>S: 记 command.ack_timeout 事件
    S-->>C: dropped=[{command_id:cmdX, reason:"ack_timeout"}]
    H->>D: GET /diagnostics → device_command_drops≥1, last_event=command.ack_timeout
    H->>H: assert_dropped_covered([cmdX], pending)  %% 绝不无记录消失
    H->>H: assert_loop_state(events, ["RECONNECTING"])  %% 诚实 RECONNECTING
    Note over H: 后端在线 → 循环不 STOPPED（探针可达），但命令诚实掉落
```

### 4.3 Network-failure：backend unreachable → 诚实 `STOPPED`（P0-2，Phase B）

```mermaid
sequenceDiagram
    participant H as qa_network_failure(Harness)
    participant S as Server(已停 / 死端口)
    participant C as HttpDeviceCommandClient(指向死端口)
    participant L as DeviceControlLoop(thread)
    participant D as /diagnostics

    H->>H: 将 client 指向死端口 / 停掉 server
    H->>L: start(DeviceControlLoop, client=C, 短 backoff, max_attempts=N)
    loop 每轮 poll
        L->>C: GET /device/commands/pending
        C->>S: HTTP 不可达 (URLError)
        L->>L: is_connection_error=True → RECONNECTING
        L->>L: _reconnect(): backoff.register_attempt()
        L->>C: 探针 GET /device/commands/pending (仍不可达)
        C->>S: HTTP 不可达
    end
    alt backoff.has_exceeded() (attempts≥max_attempts)
        L->>L: state=STOPPED, stop(reason="max_reconnect_attempts")
        L->>C: POST /device/events loop.state_changed=STOPPED
        C->>S: (若可达) 否则仅本地
        S->>S: 派生 reconnect_exhausted 事件
    end
    H->>D: GET /diagnostics → last_event=reconnect_exhausted
    H->>H: assert_loop_state(events, ["STOPPED"])  %% 诚实停止，不静默继续
```

### 4.4 Provider-failure 注入 + 间歇 soak（P0-3 / §0 Q7）

```mermaid
sequenceDiagram
    participant H as qa_provider_failure(Harness)
    participant S as Server(ThreadingHTTPServer)
    participant F as _FailHandler(桩 500/超时)
    participant D as /diagnostics(circuit)

    H->>S: isolate + _Server(port=8787)
    Note over H: 单点故障（复用 Stage5 手法）
    H->>F: start_stub_server() 返回 500
    H->>S: POST /session/message (env 指向桩 base_url)
    S->>F: provider HTTP 500
    S-->>H: 503 {error:"provider_request_failed"|"circuit_open", avatar:{state:"error"}} 且无 reply
    H->>H: check 诚实 error + 无 reply
    H->>S: env RATE_LIMIT/BUDGET → 429; 内容安全→400; 临床→422; 年龄同意→403
    S-->>H: 各自 {error, avatar:{state:"error"|"blocked"}} 且无 reply
    Note over H: 间歇 soak（ProviderSoakRunner）
    loop 周期 N
        H->>F: start_stub_server() (注入 503)
        H->>S: POST /session/message ×k
        S-->>H: circuit_open → error 无 reply (诚实)
        H->>F: shutdown() (恢复)
        H->>S: POST /session/message ×k
        S-->>H: 冷却后恢复 或 明确状态 (非永久卡死)
    end
    H->>D: GET /diagnostics → circuit_breaker.llm 状态机正确
    H->>H: summarize_and_exit(_RESULTS)
```

### 4.5 回归一键入口编排（P0-4）

```mermaid
sequenceDiagram
    participant R as run_regression.py
    participant U as unittest discover
    participant Q as 独立 harness 集
    participant N as node --test (frontend)
    participant J as deliverables/regression-latest.json

    R->>R: 枚举 qa_independent_verify*.py (原+s4..s7) + 新三类
    R->>U: python -S -m unittest discover -s tests (backend/)
    U-->>R: rc, passed, failed, duration
    R->>Q: 逐跑 python -S tests/qa_*.py (含新 long_run/network/provider)
    Note over R: long-run 传 CI 短画像 AI_COMPANION_LONGRUN_ROUNDS=100
    Q-->>R: 每段 rc + [PASS]/[FAIL] 计数
    R->>N: node --test frontend/tests/*.test.mjs
    N-->>R: rc + TAP 通过/失败
    R->>R: aggregate() 汇总每段 检查数/通过/失败/耗时
    R->>J: write_json(regression-latest.json)
    alt 任一子段 rc≠0
        R->>R: sys.exit(1)  %% CI 拦截
    else 全通过
        R->>R: sys.exit(0)
    end
```

---

## 5. 任务列表（T1–T5，按实现顺序，覆盖 P0-1~P0-4 + P1-1~P1-4 + P2-3/P2-4）

> 本阶段遵循「按功能层分组」原则，将共享基座、三类故障 harness、回归入口分 5 个任务（≤5 上限）。每个任务 ≥3 个相关文件；依赖链最短化，T1 为根（提供共享基座，零改动产品源码）。

### PRD 需求 → 任务映射

| PRD 条目 | 落点任务 |
| --- | --- |
| P0-1 长时间运行 harness | T1, T2 |
| P0-2 网络故障注入 harness | T1, T3 |
| P0-3 Provider 故障注入 harness | T1, T4 |
| P0-4 回归自动化一键入口 | T1, T5 |
| P1-1 崩溃自愈/重启一致性 | T2 |
| P1-2 日志与可观测性断言 | T3 |
| P1-3 故障注入可配置性 | T3, T4 |
| P1-4 性能基线 | T2 |
| P2-3 CI 集成说明（落 `regression-latest.json` schema，文档随 T5） | T5 |
| P2-4 回归历史趋势（JSONL，可选，T5 预留 `deliverables/`） | T5 |

### T1 — 公共测试基座与故障注入工具（P0-1~P0-4 共享基座）

- **源文件**：
  - `backend/tests/harness_base.py`【新】 — `check()`/`_RESULTS` 收集器（UTF-8、`[PASS]/[FAIL]`）、`clear_ai_companion_env()`、`isolate_runtime(tmp)`（对齐 s7 同时重定向 `server`/`key_manager`/`consent_ledger`/`device_pairing` 模块级常量 + `KeyManager.__init__.__defaults__` + `KeyManager._default`）、`_Server(port=8787)`（`ThreadingHTTPServer` + 随机回退 + `request()`）、`NODE_BIN` 绝对路径常量、`summarize_and_exit(results)`（聚合 + `sys.exit(1 if fails)`）。
  - `backend/tests/qa_fault_inject.py`【新】 — `env_context(**overrides)`、`reset_singletons_and_state()`、`_FailHandler(BaseHTTPRequestHandler)` + `start_stub_server()`（500/超时桩）、`is_connection_error` 再导出、`get_drop_reason_counts(diag)`。
  - `backend/tests/qa_mock_transport.py`【新】 — 可替换 stdlib mock transport：实现 `DeviceAdapter` 接口的 `MockLatencyAdapter` / `MockReorderAdapter` / `DropAlwaysAdapter`（延迟/乱序/掉线，不触碰 `services/`）。
- **依赖**：无。
- **优先级**：P0。
- **验收点**：
  - 三个模块零依赖可 import；`_Server` 起 8787 或回退随机端口；`isolate_runtime` 后 `runtime-data` 不被触碰；`start_stub_server` 返回 500 且可 `shutdown`；mock adapter `execute()` 在 drop 模式下抛 `DeviceTransportError`；`NODE_BIN` 指向 `.workbuddy/binaries/node/versions/22.22.2/node.exe`。

### T2 — Long-run harness（P0-1 / P1-1 / P1-4 / §0 Q7 soak）

- **源文件**：
  - `backend/tests/qa_long_run.py`【新】 — 驱动：起 `server`（8787/回退）、`tracemalloc.start()`、按 `AI_COMPANION_LONGRUN_ROUNDS`(默认 500)/`AI_COMPANION_LONGRUN_INTERVAL_MS`(默认 2000) 循环注入 `POST /session/message`、`POST /memory/reminders`、`POST /device/commands`；每轮断言存活/状态一致/加密稳定；崩溃检测；内含 provider 间歇 soak 子场景（周期启停 `start_stub_server` 注入 503）；`summarize_and_exit`。
  - `backend/tests/qa_longrun_engine.py`【新】 — `LongRunEngine`：轮次注入调度、`tracemalloc` 快照与峰值增长断言（<15% 或 <20MB，先到者，env 可覆盖 `AI_COMPANION_LONGRUN_MEM_GROWTH_PCT` / `AI_COMPANION_LONGRUN_MEM_GROWTH_ABS_MB`）、`time.perf_counter` 性能基线（chat/reminder/cmd 的 p50/p95 与吞吐）。
  - `backend/tests/qa_longrun_restart.py`【新】 — P1-1 崩溃自愈：`kill`+重起 `ThreadingHTTPServer`、从加密 `state.json` 重载断言（`CryptoStore.is_envelope` 成立 / `load_state` 可读 / `/security/status` 仍 `encryption_enabled` / 423 锁定态保持）、不丢落盘、不明文回退。
- **依赖**：T1（`harness_base` / `qa_fault_inject`）。
- **优先级**：P0。
- **验收点**：
  - 默认 500 轮 / 2s（CI 100 轮）可配置；全程无崩溃（进程不退出、无未处理异常）；`tracemalloc` 峰值增长 <15% 或 <20MB；`state.json` 始终为密文信封且可重载；重启后数据完整一致、423 锁定保持；性能基线写入 CLI 汇总（仅观测不拦截）；间歇 soak 熔断→恢复不崩溃、不静默。
  - 诚实暴露：注入期间若 server 返回错误，必须是明确 error/blocked 且 body 无伪装 `reply`。

### T3 — Network-failure harness（P0-2 / P1-2 / P1-3）

- **源文件**：
  - `backend/tests/qa_network_failure.py`【新】 — 驱动：后台线程跑 `tools.device_control_loop.DeviceControlLoop`（`HttpDeviceCommandClient` → 本进程 `server`）；**Phase A（transport drop，后端在线）** 设 `AI_COMPANION_DEVICE_SIMULATE_TRANSPORT_DROP=true` 或注入 `DropAlwaysAdapter`，先 `POST /device/commands` 再驱动循环，观测 `/device/commands/pending` 的 `dropped[]`(reason=`ack_timeout`/`expired`)、`/device/commands/nack`→`state.deviceCommandDrops`+`command.nack`、`/diagnostics` 控制循环状态（`transport_downgrade`/`reconnect_exhausted`、RECONNECTING→STOPPED）；**Phase B（backend unreachable）** 指向死端口触发诚实 `STOPPED`；**Phase C（recovery）** 恢复后回到 `POLLING` 且命令可重发；server 不崩溃、不伪装成功。
  - `backend/tests/qa_netfail_asserts.py`【新】 — 诚实暴露断言集：`assert_dropped_covered(cmd_ids, pending)`、`assert_loop_state(events, expect)`、`assert_no_silent_drop(diag)`、`assert_no_secret_leak(diag_or_log)`（P1-2：无明文主密钥/`passphrase`/`companion.local.v1`）。
  - 复用 T1 的 `qa_mock_transport.py`（`DropAlwaysAdapter` / `MockLatencyAdapter`）。
- **依赖**：T1（`harness_base` / `qa_fault_inject` / `qa_mock_transport`）。
- **优先级**：P0。
- **验收点**：
  - 掉线期间下发命令→恢复后/超时后进 `dropped[]`（ack_timeout/expired/nack 全覆盖，绝不无记录消失）；控制循环 RECONNECTING→（后端不可达 max_attempts 耗尽）STOPPED 诚实；恢复后 POLLING 且可重发；server 崩溃=失败；可配置掉线时长/`AI_COMPANION_DEVICE_ACK_TIMEOUT_MS`/轮询间隔（P1-3）；`/diagnostics` 故障事件可查且无密钥/PII 明文泄漏（P1-2）。
  - **关键源码事实**：Phase A（仅 transport 掉线、后端在线）**不会**触发 `STOPPED`（探针到 server 可达→`backoff.reset()`→回到 POLLING），循环持续重试并诚实记录 `ack_timeout` 掉落；`STOPPED` 仅对 Phase B（后端不可达）成立。两阶段分别断言，不误判（见 §8 风险点 #3）。

### T4 — Provider-failure harness（P0-3 / P1-3 / §0 Q7）

- **源文件**：
  - `backend/tests/qa_provider_failure.py`【新】 — 驱动：复用 Stage 5 手法——`start_stub_server()` 失败桩 500/超时触发 `circuit_open`；env 驱动 `AI_COMPANION_RATE_LIMIT_LLM_CAPACITY`/`REFILL`(429 `rate_limited`)、`AI_COMPANION_BUDGET_SESSION_TOKENS`(429 `budget_exceeded`)、内容安全(400 `content_safety_violation`)、临床(422 `clinical_boundary_violation`)、年龄同意(403 `age_consent_required`)；断言 avatar `error`/`blocked` 且 body 无 `reply`；`circuit_open` 后冷却可恢复。
  - `backend/tests/qa_provider_soak.py`【新】 — `ProviderSoakRunner`：周期 `start_stub_server()`/`shutdown()` 注入 503 间歇波动，循环请求断言熔断→恢复不崩溃、每次失败均诚实（`error`/`blocked` 无 `reply`）；周期/窗口 env 可配（P1-3，`AI_COMPANION_PROVIDER_SOAK_CYCLES` / `AI_COMPANION_PROVIDER_SOAK_WINDOW_MS`）。
  - 复用 T1 的 `qa_fault_inject.py`（`start_stub_server` / `env_context` / `reset_singletons_and_state`）。
- **依赖**：T1（`harness_base` / `qa_fault_inject`）。
- **优先级**：P0。
- **验收点**：
  - 503/429/400/422/403 各返回正确状态码 + 正确 `error` + 诚实 `avatar.state∈{error,blocked}`；所有失败响应 body 不含 `reply`；`circuit_open` 后可冷却恢复非永久卡死；间歇 soak 熔断→恢复循环不崩溃、不静默。

### T5 — 回归一键入口 + npm 薄包装（P0-4 / P2-3 / P2-4）

- **源文件**：
  - `scripts/run_regression.py`【新】 — 纯 stdlib `subprocess` 编排：① `python -S -m unittest discover -s tests`（backend/）② 全部独立 harness（枚举 `backend/tests/qa_independent_verify*.py` = 原 + s4~s7，**外加**新增 `qa_long_run.py`/`qa_network_failure.py`/`qa_provider_failure.py`）+ ③ 前端 `node --test frontend/tests/*.test.mjs`；聚合每段通过/失败/耗时与退出码；任一失败整体非零退出；产出 JSON 汇总 `deliverables/regression-latest.json`（schema 见 §7 #10）；对 long-run 传 CI 短画像（`AI_COMPANION_LONGRUN_ROUNDS=100`）；二进制路径兼容 `.workbuddy/binaries/{python,node}`（`sys.executable` 跑自身、node 用绝对路径常量，对齐 s7 `NODE_BIN`）。
  - `package.json`【根目录新建】 — 薄 `npm run regression`：`"scripts": {"regression": "python scripts/run_regression.py"}`，不引入前端依赖。
  - `deliverables/.gitkeep`【新建】 — 确保 `deliverables/` 目录存在以接收 `regression-latest.json`（P2-4 还可追加 `regression-history.jsonl`）。
- **依赖**：T1–T4（编排其产物）。
- **优先级**：P0。
- **验收点**：
  - 单一命令跑完三段；汇总每段检查数/通过/失败/耗时 + 整体 `REGRESSION: PASS/FAIL`；任一子段失败整体非零退出（CI 可拦截）；`regression-latest.json` 落盘且 schema 稳定；`npm run regression` 调通。
  - 前端只读报告页（P2-1）本阶段**不做**（§7 Q6 拍板），仅预留 JSON 产物供将来读取。

---

## 6. 依赖包列表（应为空）

| 包 | 用途 | 状态 |
| --- | --- | --- |
| （无） | 后端仅 Python 3.13 标准库（`http.server`/`threading`/`urllib`/`tracemalloc`/`subprocess`/`tempfile`/`json`/`sys`/`dataclasses`/`enum`/`argparse`/`time`/`contextlib`/`pathlib`）；前端仅原生 JS + `node --test`（Node 22.22.2，零新增）。**不引入 pytest / mock 库 / psutil / chaos 工具**（§0 铁律）。 | 零新增第三方依赖 |

**复用的既有模块（不重写、不改造）**：
- 后端黑盒被测：`server.PrototypeHandler` / `load_state` / `save_state` / `build_diagnostics` / `device_commands_pending_response` / `drop_undeliverable_device_commands` / `nack_device_commands`。
- 后端复用（import）：`tools.device_control_loop`（`DeviceControlLoop`/`BackoffController`/`LoopConfig`/`is_connection_error`/`load_loop_config_from_env`/`load_backoff_from_env`）、`tools.mock_device_runner`（`HttpDeviceCommandClient`/`run_once`）、`services.device_adapters.base`（`DeviceAdapter`/`DeviceExecutionResult`/`DeviceTransportError`）、`services.device_commands`（`ack_timeout_ms`/`nack_device_commands`）、`services.crypto_store`（`CryptoStore.is_envelope`）、`services.key_manager`（`KeyManager`）、`services.retry`（`get_circuit_status`/`reset_circuits`）、`services.rate_limit`（`rate_limiter`）。
- 既有独立 harness（零改动，回归第二段枚举执行）：`backend/tests/qa_independent_verify.py` + `qa_independent_verify_s4.py`~`s7.py`。
- 前端测试（零改动，回归第三段）：`frontend/tests/crypto.test.mjs` + `frontend/tests/ux-controls.test.mjs`。

---

## 7. 共享知识（跨文件约定，供工程师实现）

1. **黑盒隔离范式（继承自 s5–s7）**：每个 harness 自起 `ThreadingHTTPServer` 于端口 **8787**，`OSError` 时回退随机空闲端口（`server_port`）；所有持久文件（`state.json`/`master.key`/`consents.json`/`device_trust.json`）重定向到 `tempfile.mkdtemp` 隔离目录；用 `urllib` 发真 HTTP；UTF-8 JSON 断言；`check(name, ok, detail)` 收集，`sys.exit(1 if fails)`。**既存 harness 不改造**。
2. **env 旋钮命名（全部 `AI_COMPANION_` 前缀，零新增产品代码）**：
   - Long-run：`AI_COMPANION_LONGRUN_ROUNDS`（默认 500，CI=100）、`AI_COMPANION_LONGRUN_INTERVAL_MS`（默认 2000）、`AI_COMPANION_LONGRUN_MEM_GROWTH_PCT`（默认 15）、`AI_COMPANION_LONGRUN_MEM_GROWTH_ABS_MB`（默认 20）。
   - Network：`AI_COMPANION_DEVICE_SIMULATE_TRANSPORT_DROP`（=`true` 触发 serial_stub 真实掉线）、`AI_COMPANION_DEVICE_ACK_TIMEOUT_MS`（默认 30000，掉线命令超时掉落窗口）、`AI_COMPANION_DEVICE_POLL_INTERVAL_MS`（默认 2000，CI 压到 200）、`AI_COMPANION_DEVICE_RECONNECT_BASE_MS`/`MAX_MS`/`MAX_ATTEMPTS`（控制 `STOPPED` 触发时机，CI 调小以快速验证）。
   - Provider：`AI_COMPANION_RATE_LIMIT_LLM_CAPACITY`/`REFILL_PER_SEC`（429 `rate_limited`）、`AI_COMPANION_BUDGET_SESSION_TOKENS`（429 `budget_exceeded`）、`AI_COMPANION_DOUBAO_API_BASE`/`API_KEY`/`MODEL`/`VENDOR`（桩 500 → `circuit_open`）、`AI_COMPANION_PROVIDER_SOAK_CYCLES`/`SOAK_WINDOW_MS`（间歇 soak 周期/窗口）。
3. **退出码语义**：harness 自身 `sys.exit(0)` 全通过、`sys.exit(1)` 有失败；`run_regression.py` 任一段非零 → 整体 `sys.exit(1)`，便于 CI 拦截。
4. **JSON 产物 schema（`deliverables/regression-latest.json`）**：
   ```json
   {
     "generated_at": "ISO-8601",
     "overall": "PASS" | "FAIL",
     "segments": [
       {"name":"unittest", "returncode":0, "passed":N, "failed":N, "duration_ms":N},
       {"name":"independent_harnesses", "returncode":0, "checks_total":N, "checks_failed":N, "duration_ms":N,
        "items":[{"file":"qa_independent_verify_s7.py","returncode":0,"passed":N,"failed":N}]},
       {"name":"frontend_tests", "returncode":0, "passed":N, "failed":N, "duration_ms":N}
     ],
     "long_run": {"rounds":N, "mem_growth_pct":float, "crashes":0, "perf_baseline":{...}},
     "fault_injection": {"network": "PASS", "provider": "PASS", "honest_exposure": true}
   }
   ```
5. **二进制路径约定（兼容既有 `.workbuddy/binaries`）**：harness 用 `sys.executable` 跑自身（即 3.13 二进制）；前端 `node` 用绝对路径常量 `NODE_BIN = Path("C:/Users/Administrator/.workbuddy/binaries/node/versions/22.22.2/node.exe")`（对齐 s7）；`run_regression.py` 同理，`python` 段用 `sys.executable`、node 段用 `NODE_BIN`。CLI 调用 CLI 时 `cwd=str(REPO_ROOT)`。
6. **诚实暴露硬断言（Decision Rule 落点）**：
   - 网络掉线命令：进 `dropped[]`（`/device/commands/pending` 的 `dropped[].reason ∈ {ack_timeout, expired, max_attempts_exceeded}`）或经 `/device/commands/nack` 进 `state.deviceCommandDrops`（`command.nack`）；`/diagnostics` 出现 `transport_downgrade`/`reconnect_exhausted`/`command.ack_timeout`/`command.nack` 事件。**绝不无记录消失**。
   - Provider 故障：响应含正确 `error` + 诚实 `avatar.state∈{error,blocked}` 且 **body 无 `reply` 字段**。
   - 篡改/密钥错：`load_state` 抛 `DecryptionError` → server 500 `{error:"data_unavailable"}`，不回退明文。
7. **控制循环诚实状态机（既有，不改动）**：`IDLE→POLLING→RECONNECTING→(探针成功)POLLING / (max_attempts 耗尽)STOPPED`；状态经 `POST /device/events` `{type:"loop.state_changed", detail:<json>}` 上报，server 派生 `transport_downgrade`（RECONNECTING）/ `reconnect_exhausted`（STOPPED）。**源码事实**：仅 `backend unreachable` 时探针失败才会耗尽 `max_attempts` 触发 `STOPPED`；纯 transport 掉线（后端在线）循环持续重试并诚实记录 `ack_timeout` 掉落（见 §8 #3）。
8. **tracemalloc 用法**：`tracemalloc.start()` 在首轮前、`stop()` 在末轮后；`get_traced_memory()` 取 `(current, peak)`；峰值增长 = `(peak - base_current) / base_current`。阈值取「<15% 或绝对值 <20MB」先到者；server 进程（harness 同进程守护线程）退出即判崩溃。
9. **mock transport 接口兼容（不污染产品）**：`qa_mock_transport.py` 的 adapter 实现 `services.device_adapters.base.DeviceAdapter`（`name`/`capabilities()`/`execute()`），返回 `DeviceExecutionResult`；drop 模式 `raise DeviceTransportError`（与 `serial_stub` 同语义），由 `DeviceControlLoop.is_connection_error` 判为连接错误。仅在 harness 进程内实例化并注入 `run_once(client, adapter=...)`，产品 `services/device_adapters/*` 零改动。
10. **回归范围与枚举**：`run_regression.py` 用 `glob("backend/tests/qa_independent_verify*.py")` 取实际存在清单（原 + s4~s7），并显式追加 `qa_long_run.py` / `qa_network_failure.py` / `qa_provider_failure.py`（避免「自己测自己」之外的盲区）；unittest 用 `python -S -m unittest discover -s tests`（cwd=`backend/`）；前端用 `node --test frontend/tests/*.test.mjs`（cwd=`REPO_ROOT`）。
11. **不改动产品源码红线**：本阶段新增文件仅位于 `backend/tests/`、`scripts/`、`docs/`、`frontend/tests/`（P2-1 留将来）、根 `package.json`；`backend/services/*`、`backend/server.py`、`frontend/*.js`、`frontend/*.html` **零改动**。故障注入 100% 在 harness 内 mock 或 env 驱动。

---

## 8. 待明确事项（架构师认为需 Lead 注意的风险点）

1. **【风险·时长】Long-run 默认 500 轮 / 2s ≈ 17 分钟**：手动深测可接受，但**默认不应进 CI 全量**。已在 T5 `run_regression.py` 对 long-run 强制传 CI 短画像（`AI_COMPANION_LONGRUN_ROUNDS=100`，间隔压到 500ms → 约 50s）。建议 CI 仅跑短画像；17 分钟深测作为本地/发布前手动档（可用 env 覆盖回 500）。若 Lead 希望 CI 也跑满 500 轮，需确认 CI 超时与排队预算。
2. **【风险·端口冲突】多个 harness 自起 8787**：`run_regression.py` **严格顺序执行**各段/各 harness（非并行），每个 harness 在 `finally` 中 `srv.stop()` 释放端口，故默认无冲突。但**手动并发跑两个 harness**（如同时开两个终端）会触发随机回退端口（仍可用，仅非 8787）。建议任何「并行跑 harness」需求都从回退端口机制兜底，或在 CI 封装里串行。
3. **【已设计·关键源码事实】`STOPPED` 触发条件**：通读 `tools/device_control_loop.py` + `tools/mock_device_runner.py` 确认——`DeviceControlLoop._reconnect()` 的成功探针是 `client.get_pending`（HTTP 到 **server**）。**纯 transport 掉线（serial_stub 抛 `DeviceTransportError`）时，命令 `execute` 失败被判连接错误→RECONNECTING，但探针到 server 仍可达→`backoff.reset()`→回到 POLLING→下一轮再掉→永不耗尽 `max_attempts`**。因此「`max_attempts` 耗尽诚实 `STOPPED`」**只对「后端不可达」成立**。本设计据此把 network-failure 拆为 Phase A（transport drop，验证诚实 `ack_timeout` 掉落 + `RECONNECTING`，循环不静默吞命令）与 Phase B（backend down，验证 `STOPPED`）分别断言，避免误判「未 STOPPED = 故障被掩盖」。请 Lead 确认此分相符合预期（这是产品既有诚实语义：后端在线时持续重试 + 诚实记录掉线命令；后端真死才停）。
4. **【已确认·不引入】P2-1 前端报告页**：本阶段仅 `run_regression.py` 产出 `regression-latest.json`，前端只读报告页留作可选后续，不在 T1–T5 强制实现（§7 Q6 拍板）。
5. **【轻量·可延后】P2-2 Chaos 画像预设 / P2-3 CI 文档 / P2-4 历史趋势**：本设计在 T5 预留 `deliverables/` 目录与 JSON schema（`fault_injection`/`long_run` 字段），P2-2/3/4 可作为后续轻量增量；若 Lead 希望阶段 8 一并落地，并入 T5（加 `--profile` 枚举 + `regression-history.jsonl` 追加）即可，不破坏 ≤5 任务上限。

---

## 9. 任务依赖图（Mermaid graph）

```mermaid
graph TD
    T1[T1 公共测试基座+故障注入工具] --> T2[T2 qa_long_run]
    T1 --> T3[T3 qa_network_failure]
    T1 --> T4[T4 qa_provider_failure]
    T2 --> T5[T5 run_regression + npm 包装]
    T3 --> T5
    T4 --> T5
```
> 注：T1 为共享基座根（零依赖、零改动产品源码），提供 `harness_base`/`qa_fault_inject`/`qa_mock_transport` 供 T2–T4 import；T2/T3/T4 可并行实现（各沿自身故障域）；T5 依赖 T1–T4 产物做编排。任务总数 = 5（T1–T5），符合 ≤5 上限，每组 ≥3 文件、按功能层分组。
