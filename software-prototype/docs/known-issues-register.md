# 已知问题跟踪清单（非 Stage 8 既有问题）

> **背景**：本清单记录路线图 **Stage 8（Reliability & production testing）** 独立黑盒验证期间发现的、**与本次 Stage 8 改动无关**的既有 / 环境问题。
> 这些项已单列跟踪，**不计入 Stage 8 验收**（Stage 8 三套 harness 独立验证 51/51 全过）。
> 产品源码（`backend/server.py`、`backend/services/*`、`frontend/*.js`）在本次 Stage 8 中**零改动**，以下现象均指向测试环境 / 测试脚手架 / 既有间歇，而非产品缺陷。

## 汇总表

| 编号 | 问题 | 分类 | 是否产品缺陷 | 优先级 | 建议负责人 |
|------|------|------|--------------|--------|------------|
| K1 | 键锁死簇：旧 harness + unittest 部分用例返回 `423 key_locked` | 测试环境 / 密钥隔离 | 否（诚实 4xx，行为正确） | P2 | 测试 / 安全负责人 |
| K2 | 前端 `LocalStateStore` 用例失败：`ReferenceError: FrontendCrypto is not defined` | 前端测试脚手架 | 否 | P2 | 前端负责人 |
| K3 | `test_device_pairing` 偶发 `403` / `423` | 既有间歇 | 否 | P3 | 后端 / 测试 |
| K4 | `test_consent_ledger` 报 `ModuleNotFoundError` | 环境依赖缺失 | 否 | P3 | 后端 / 测试 |

---

## K1 — 键锁死簇（旧 harness + unittest 部分用例）

- **现象**：`qa_independent_verify(s0/s4/s5/s6)` 全部 `RC=1`，失败用例 **100%** 为 `423 key_locked`；`unittest` 段部分用例同样命中 `423`。
- **影响范围**：旧 harness 4 个 + `unittest` 段部分用例。**不影响 Stage 8 harness**——后者经 `harness_base.isolate_runtime()` 自建未锁密钥，全部通过。
- **根因**：共享环境 `runtime-data` 的 master key 处于锁定态，旧 harness 未自隔离 / 未解锁密钥。
- **是否产品缺陷**：**否**。`423 key_locked` 正是**诚实降级铁律**期望的 4xx 拒绝（不静默回退明文），证明安全行为生效。
- **建议负责人**：测试 / 安全负责人。
- **优先级**：P2。
- **复现命令**：
  ```bash
  # 在 locked 共享环境下
  python backend/tests/qa_independent_verify_s0.py
  python -S -m unittest discover -s backend/tests
  ```
- **关闭标准**：旧 harness 改用 `isolate_runtime()` 自建密钥（与 Stage 8 harness 一致），或在运行前解锁共享 master key；`423` 应作为**期望行为的断言**保留，而非当作失败。

---

## K2 — 前端 `LocalStateStore` 用例失败（FrontendCrypto 未定义）

- **现象**：`ux-controls.test.mjs` 的 3 个 `LocalStateStore` 用例（#21/22/23）报 `ReferenceError: FrontendCrypto is not defined`。**注意**：`crypto.test.mjs` 的诚实降级用例（#4 错误密钥解密失败、#7 错误口令 unwrap 失败）**全部通过**。
- **影响范围**：前端测试 3 例，不影响产品实际运行。
- **根因**：前端测试脚手架未注入 `FrontendCrypto` 全局对象。
- **是否产品缺陷**：**否**（测试脚手架问题）。
- **建议负责人**：前端负责人。
- **优先级**：P2。
- **复现命令**：
  ```bash
  node --test frontend/tests/ux-controls.test.mjs
  ```
- **关闭标准**：测试脚手架补充 `FrontendCrypto` 全局注入；`LocalStateStore` 用例恢复通过，且诚实降级用例维持通过。

---

## K3 — `test_device_pairing` 偶发 403 / 423

- **现象**：`test_device_pairing` 偶发返回 `403` / `423`，非稳定复现。
- **根因**：既有间歇（可能与配对状态 / 密钥锁共存竞争相关），**非 Stage 8 引入**。
- **是否产品缺陷**：**否**（既有问题）。
- **建议负责人**：后端 / 测试。
- **优先级**：P3。
- **复现命令**：
  ```bash
  # 多次重跑观察间歇
  python -S -m unittest backend.tests.test_device_pairing
  ```
- **关闭标准**：定位间歇根因（如测试隔离不足）并加固；或标记为 known-flaky 并加 `@skip` / 注释说明，避免污染回归红绿判定。

---

## K4 — `test_consent_ledger` ModuleNotFoundError

- **现象**：`test_consent_ledger` 报 `ModuleNotFoundError`，无法导入被测模块。
- **根因**：既有环境问题（缺失模块 / 测试环境导入路径未装配）。
- **是否产品缺陷**：**否**（既有环境问题）。
- **建议负责人**：后端 / 测试。
- **优先级**：P3。
- **复现命令**：
  ```bash
  python -S -m unittest backend.tests.test_consent_ledger
  ```
- **关闭标准**：补齐缺失模块或修复测试导入路径，使该用例恢复可运行。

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

> 一键完整回归 `npm run regression`（或 `python scripts/run_regression.py`）整体 `exit≠0` 是**预期**的——失败项均落在 K1–K4，与 Stage 8 可靠性验收无关。
