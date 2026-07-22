# 已知问题跟踪清单（非 Stage 8 既有问题）

> **背景**：本清单记录路线图 **Stage 8（Reliability & production testing）** 独立黑盒验证期间发现的、**与本次 Stage 8 改动无关**的既有 / 环境问题。
> Stage 8 三套 harness 独立验证 **51/51 全过**，不计入 Stage 8 验收。
>
> **分层说明**：
> - **K1–K4**：测试环境 / 测试脚手架 / 既有间歇类问题，**非产品缺陷**，已于本轮（2026-07-22）修复。
> - **K5–K7**：修复 K1 键锁死簇、移除 423 掩盖后**新暴露**的既有产品测试失败。它们需要改动产品源码（`backend/server.py`、`backend/services/*`、`frontend/*.js`）或更深层的测试隔离，超出本轮「脚手架 / CI 卫生」范围，且守「不改产品源码」红线，**本轮未修**，单列跟踪。

## 汇总表

| 编号 | 问题 | 分类 | 是否产品缺陷 | 优先级 | 状态 |
|------|------|------|--------------|--------|------|
| K1 | 键锁死簇：旧 harness + unittest 部分用例返回 `423 key_locked` | 测试密钥隔离 | 否（诚实 4xx，行为正确） | P2 | ✅ 已解决（9a 门禁因 K5–K7 仍红） |
| K2 | 前端 `LocalStateStore` 用例失败：`ReferenceError: FrontendCrypto is not defined` | 前端测试脚手架 | 否 | P2 | ✅ 已解决 |
| K3 | `test_device_pairing` 偶发 `403` / `423` | 既有间歇 | 否 | P3 | ✅ 已解决 |
| K4 | `test_consent_ledger` 报 `ModuleNotFoundError` | 环境依赖缺失 | 否 | P3 | ✅ 已解决 |
| K5 | `test_load_state` 文件读取竞态：`FileNotFoundError` | 产品健壮性 | **是** | P3 | 🔴 待修（需改产品源码） |
| K6 | `test_diagnostics` device_events 计数 `1 != 3` | 测试隔离泄漏 / 产品 | 疑似测试隔离（可测试内修） | P3 | 🔴 待修 |
| K7 | `test_purge_expired` 保留清除 `1 != 0` | 产品逻辑 | 疑似是 | P3 | 🔴 待修 |

---

## K1 — 键锁死簇（旧 harness + unittest 部分用例）

- **现象**：`qa_independent_verify(s0/s4/s5/s6)` 全部 `RC=1`，失败用例 **100%** 为 `423 key_locked`；`unittest` 段部分用例同样命中 `423`。
- **影响范围**：旧 harness 4 个 + `unittest` 段部分用例。**不影响 Stage 8 harness**——后者经 `harness_base.isolate_runtime()` 自建未锁密钥，全部通过。
- **根因**：共享环境 `runtime-data` 的 master key 处于锁定态，旧 harness 未自隔离 / 未解锁密钥。
- **是否产品缺陷**：**否**。`423 key_locked` 正是**诚实降级铁律**期望的 4xx 拒绝（不静默回退明文），证明安全行为生效。
- **修复（2026-07-22）**：旧 harness（`qa_independent_verify*.py`）与 `scripts/run_regression.py` 的 unittest 段改用 `harness_base.isolate_runtime()` / `clear_ai_companion_env()` 自建未锁密钥（与 Stage 8 harness 一致）。s5 自身 48 项全过，Stage 8 三套 51/51 全绿。
- **残留**：s5 的 **9a 门禁**（`unittest discover` 跑 286 项）现在 rc=1，但失败项已**不是** 423 簇，而是 K5–K7 三个既有产品测试失败（原先被 423 簇掩盖）。9a 关闭标准暂未达成，根因转移至 K5–K7。
- **优先级**：P2。
- **复现命令**：
  ```bash
  # 修复后：已无 423 簇
  python backend/tests/qa_independent_verify_s5.py   # 48/48 自身检查过，9a 因 K5-K7 rc=1
  ```
- **关闭标准**：K1 键锁死簇已解决；9a 门禁归零需 K5–K7 修复后自然达成。

---

## K2 — 前端 `LocalStateStore` 用例失败（FrontendCrypto 未定义）

- **现象**：`ux-controls.test.mjs` 的 3 个 `LocalStateStore` 用例（#21/22/23）报 `ReferenceError: FrontendCrypto is not defined`。
- **根因**：前端测试脚手架未注入 `FrontendCrypto` 全局对象，且未对 `store.set/get/clearAll/exportAll` 异步方法 `await`（`LocalStateStore` 底层 AES-GCM 为异步）。
- **是否产品缺陷**：**否**（测试脚手架问题）。
- **修复（2026-07-22）**：用例改 `async` 并对 `LocalStateStore` 异步方法加 `await`，保留 `globalThis.FrontendCrypto = cryptoMod` 注入。
- **验证**：`node --test frontend/tests/ux-controls.test.mjs` → **17/17**（前端整体 24/24）。
- **优先级**：P2。
- **关闭标准**：达成（17/17）。

---

## K3 — `test_device_pairing` 偶发 403 / 423

- **现象**：`test_device_pairing` 偶发返回 `403` / `423`，非稳定复现。
- **根因**：既有间歇（测试隔离不足，配对状态 / 密钥锁共存竞争）。
- **是否产品缺陷**：**否**（既有问题）。
- **修复（2026-07-22）**：加固测试隔离（`isolate_runtime()` + `reset_singletons_and_state()`）。
- **验证**：从仓库根 `python -m unittest backend.tests.test_device_pairing` → **11/11 ×2 全过**。
- **优先级**：P3。
- **关闭标准**：达成（11/11 稳定）。

---

## K4 — `test_consent_ledger` ModuleNotFoundError

- **现象**：`test_consent_ledger` 报 `ModuleNotFoundError`，无法导入被测模块。
- **根因**：测试运行目录导致 `import backend` 失败（`backend` 包需从仓库根导入）。`scripts/run_regression.py` 的 unittest 段从 `backend/` 子目录跑 `unittest discover -s tests`，触发 `No module named 'backend'`。
- **是否产品缺陷**：**否**（既有环境问题）。
- **修复（2026-07-22）**：`scripts/run_regression.py` 的 unittest 段改为从 `REPO_ROOT` 跑、`-s backend/tests`，并套隔离运行时。
- **验证**：`run_regression` 的 unittest 段现在能跑（283 过 / 3 失败，3 失败即 K5–K7，非 import 错误）。从仓库根 `python -m unittest backend.tests.test_consent_ledger` 亦 5/5 全过。
- **优先级**：P3。
- **关闭标准**：达成（import 错误消除）。

---

## K5 — `test_load_state` 文件读取竞态（`FileNotFoundError`）

- **现象**：`test_api_diagnostics.DiagnosticsApiTests.test_load_state_handles_file_removed_between_exists_and_read` → `FileNotFoundError: state file disappeared during read`。
- **影响范围**：1 个后端 API/diagnostics 测试。
- **根因**：`server.py` 的 `load_state` 在 `os.path.exists` 与 `open().read()` 之间未处理文件被删除的竞态，异常直接抛出而非优雅降级。
- **是否产品缺陷**：**是**（产品健壮性缺口）。
- **优先级**：P3。
- **复现命令**：
  ```bash
  cd backend && python -S -c "import harness_base,clear_ai_companion_env,isolate_runtime,unittest; ... discover('tests', pattern='test_*.py')"  # 该用例 ERROR
  ```
- **关闭标准**：`load_state` 捕获 `FileNotFoundError` 并返回空/默认状态（诚实降级，不崩溃）；需改 `backend/server.py`。

---

## K6 — `test_diagnostics` device_events 计数 `1 != 3`

- **现象**：`test_api_diagnostics.DiagnosticsApiTests.test_diagnostics_reports_providers_counts_and_endpoints` → `AssertionError: 1 != 3`（`data["counts"]["device_events"]` 期望 1，实际 3）。
- **影响范围**：1 个 diagnostics 测试。
- **根因（疑似）：`unittest discover` 在同一进程内跑全部 `test_*.py`，`device_events` 为模块级全局计数器，跨用例累积未被 `setUp` 清零 → 测试隔离泄漏。属测试设计问题，可在测试内修复（`setUp` 重置计数器），**不一定要改产品源码**。
- **是否产品缺陷**：疑似测试隔离（可测试内修）。
- **优先级**：P3。
- **关闭标准**：`test_api_diagnostics` 的 `setUp` 重置 `device_events` 计数，或确认产品行为后修正断言；该用例回绿。

---

## K7 — `test_purge_expired` 保留清除 `1 != 0`

- **现象**：`test_memory_export.MemoryExportTests.test_purge_expired_removes_only_old_entries` → `AssertionError: 1 != 0`（期望清除 1 条过期项，实际清除 0）。
- **影响范围**：1 个 memory_export 测试。
- **根因（疑似）：保留期清除逻辑对过期判定 / 时间戳处理存在偏差（产品逻辑），或测试夹具时间戳隔离不足。
- **是否产品缺陷**：疑似是（产品逻辑）。
- **优先级**：P3。
- **关闭标准**：确认 `purge_expired` 保留期语义并修复（可能需改 `backend/services/memory_export.py`），或修正测试夹具后回绿。

---

## 附：如何只跑 Stage 8（绿）以免与既有问题混淆

```bash
cd backend/tests
python qa_network_failure.py      # 退出码 0，12/12
python qa_provider_failure.py     # 退出码 0，10/10
AI_COMPANION_LONGRUN_ROUNDS=100 AI_COMPANION_LONGRUN_INTERVAL_MS=500 \
  python qa_long_run.py           # 退出码 0，29/29
# 合计 51/51，退出码全 0
```

> 一键完整回归 `python scripts/run_regression.py` 整体 `exit≠0` 是**预期**的：
> - K1–K4 已修复，不再是红绿干扰源；
> - 当前失败项全落在 **K5–K7（既有产品缺陷，需改产品源码）**，与 Stage 8 可靠性验收无关，已单列跟踪、本轮未修（守「不改产品源码」红线）。
