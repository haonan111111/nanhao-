# MVP 样机实测记录标准化设计

## 1. 背景

当前项目已经能够通过 `Run-MvpSample.ps1` 执行五个固定 MVP 场景，将供应商、样机编号、固件版本、测试批次和备注写入 JSON 报告，并汇总为 CSV 对比表。

现有报告可以证明软件链路和设备适配器命令确认流程是否跑通，但缺少测试人员、测试时间、测试地点、测试目的和人工复核标记。仅凭当前 `evaluation.status=pass`，不能证明真实投影效果、音频表现、连续运行稳定性或整机已经达到采购验收标准。

## 2. 目标

把供应商样机测试变成可重复、可比较、可追溯的记录流程，同时清楚区分：

- 自动验收结果：五个 MVP 软件场景是否通过。
- 人工复核标记：测试人员是否观察到需要进一步判断的硬件或体验问题。
- 采购结论：由负责人结合供应商资料和实测证据作出，不由脚本自动决定。

## 3. 范围

本次实现范围：

1. 为每次样机测试补充结构化测试记录。
2. 将测试记录写入现有 JSON 报告，并展开到 CSV 对比表。
3. 在样机执行脚本中支持录入必要字段，并对关键字段做前置校验。
4. 新增一份可直接照着执行的样机验收表，说明操作步骤、观察项和结论规则。
5. 增加自动化测试，覆盖命令行参数、脚本透传、JSON 输出和 CSV 输出。

## 4. 非目标

- 不自动作出采购、退货或供应商淘汰决定。
- 不在硬件型号和供应商协议确定前虚构亮度、分辨率、延迟、温升等数值门槛。
- 不在本阶段接入真实供应商私有协议；继续使用既有设备适配器边界。
- 不改变五个 MVP 场景的业务逻辑。
- 不上传报告，不保存账号、Token、Wi-Fi 密码、用户完整对话或其他敏感信息。

## 5. 数据模型

### 5.1 现有硬件身份信息

保留顶层 `hardware_sample` 对象及 `mvp.hardware_sample.v1` schema：

- `supplier_name`：供应商名称。
- `hardware_sample_id`：样机唯一编号。
- `firmware_version`：固件版本。
- `test_batch_id`：测试批次。
- `notes`：与硬件本体有关的备注。
- `adapter_type`：本次使用的设备适配器类型。

硬件身份信息不承载测试人员或测试结论，避免职责混合。

### 5.2 新增测试记录

在报告顶层新增 `sample_test_record` 对象，schema 为 `mvp.sample_test_record.v1`：

| 字段 | 类型 | 规则 | 含义 |
| --- | --- | --- | --- |
| `tested_at` | string | 执行五个场景前自动生成，ISO 8601，包含本机时区 | 测试开始时间 |
| `test_operator` | string/null | 去除首尾空白；样机入口必填 | 实际执行测试的人 |
| `test_location` | string/null | 可选 | 测试地点或实验环境名称 |
| `test_purpose` | string | 默认 `supplier_sample` | 本次测试目的 |
| `test_notes` | string/null | 可选；`other` 目的时必填 | 测试条件、目的补充或一般观察 |
| `review_status` | string | 默认 `not_flagged`；可选 `needs_review` | 是否存在需要人工复核的问题 |
| `review_notes` | string/null | `needs_review` 时必填 | 需要复核的现象和证据位置 |

`test_purpose` 首版只接受以下值：

- `supplier_sample`：供应商样机初测。
- `regression`：同一样机或固件的回归测试。
- `comparison`：多供应商或多样机横向对比。
- `other`：其他目的，需在 `test_notes` 中说明。

低层 `Run-MvpDemo.ps1` 保持兼容：新增字段可以为空。面向真实样机的 `Run-MvpSample.ps1` 要求 `SupplierName`、`HardwareSampleId` 和 `TestOperator` 非空，确保正式样机报告可追溯。

## 6. 状态语义

现有 `evaluation.status` 保持不变：

- `pass`：五个自动 MVP 场景全部通过。
- `blocked`：至少一个自动场景失败，或软件、服务、适配器链路无法完成测试。

CSV 新增 `sample_run_status`，用于测试表快速筛选，推导规则为：

1. `evaluation.status` 不是 `pass` 时，`sample_run_status=blocked`。
2. 自动场景通过时，只有 `sample_test_record` 完整且语义有效，才允许 `sample_run_status=pass`：
   - `schema_version` 必须是 `mvp.sample_test_record.v1`。
   - `tested_at` 必须精确匹配 `YYYY-MM-DDTHH:MM:SS`，可选 `.1` 至 `.6` 位小数，随后必须是 `Z` 或 `±HH:MM`；再通过标准库解析并确认带时区偏移。
   - `test_operator` 必须是非空字符串；`test_location` 必须是 `null` 或非空字符串。
   - `test_purpose` 必须是 `supplier_sample`、`regression`、`comparison`、`other` 之一。
   - `test_notes` 必须是 `null` 或非空字符串；目的为 `other` 时必须为非空字符串。
   - `review_status` 必须精确为 `not_flagged`；`review_notes` 必须是 `null` 或非空字符串。
3. 任一字段缺失、类型错误、未知枚举值、无效或无时区时间，以及条件规则失败时，`sample_run_status=needs_review`。
4. 额外字段忽略，不影响上述完整性判定。

`sample_run_status=pass` 只表示本轮 MVP 软件流程通过且未记录人工异常，不等于整机采购验收通过。`needs_review` 不改变 JSON 顶层 `ok`、脚本退出码或原有自动 pass/blocked 结果。

## 7. 可执行验收表

新增 `docs/MVP_SAMPLE_ACCEPTANCE.md`，操作人员按以下顺序执行：

1. 记录供应商、样机编号、固件、批次、测试人员、地点和目的。
2. 启动样机并运行 `Run-MvpSample.ps1`。
3. 核对五个自动场景：就绪状态、回家唤醒、陪伴对话、提醒创建、隐私默认行为。
4. 人工观察投影可见性与稳定性、音频输出、交互响应、连续运行和断网恢复。
5. 发现无法由现有自动场景判定的问题时，设置 `needs_review` 并写明现象、复现步骤和证据文件名。
6. 使用 CSV 对比同批次或不同供应商结果，由负责人作最终硬件判断。

人工观察项首版只要求记录事实，不设未经实测验证的统一数值门槛。硬件型号确定后，再通过独立规格补充可测量阈值和测量工具。

## 8. 数据流与模块边界

```text
Run-MvpSample.ps1
  -> Start-MvpDemo.ps1
    -> Run-MvpDemo.ps1
      -> backend/tools/mvp_demo_check.py
        -> JSON: hardware_sample + sample_test_record + evaluation + scenarios

Compare-MvpReports.ps1
  -> backend/tools/mvp_report_compare.py
    -> CSV: 样机身份 + 测试记录 + 自动结果 + sample_run_status
```

模块职责：

- PowerShell 脚本负责收集参数、校验正式样机入口和透传字段。
- `mvp_demo_check.py` 负责规范化字段、生成带时区时间戳并写报告。
- `mvp_report_compare.py` 负责兼容读取旧报告、展开字段和推导 `sample_run_status`。
- 验收文档负责人工执行步骤和物理观察项，不把主观观察伪装成自动测试结果。

## 9. 兼容与错误处理

- 旧 JSON 报告没有 `sample_test_record` 时，CSV 对应字段为空；自动结果失败则为 `blocked`，自动结果通过则为 `needs_review`，避免把缺少人工记录的历史报告误标为完整通过。
- 可选文本统一去除首尾空白；空字符串在 JSON 中保存为 `null`，在 CSV 中保存为空单元格。
- `review_status` 非法时应在执行测试前失败，并给出允许值。
- `review_status=needs_review` 但 `review_notes` 为空时，正式样机入口应拒绝执行。
- `test_purpose=other` 但 `test_notes` 为空时，正式样机入口应拒绝执行。
- 报告写入继续使用 UTF-8，不在日志或报告中写入敏感配置。
- 既有报告 schema 不升级；新增对象使用独立 schema，降低对现有读取方的影响。

## 10. 涉及文件

计划修改：

- `backend/tools/mvp_demo_check.py`
- `backend/tools/mvp_report_compare.py`
- `scripts/Run-MvpDemo.ps1`
- `scripts/Start-MvpDemo.ps1`
- `scripts/Run-MvpSample.ps1`
- `backend/tests/test_mvp_demo_check.py`
- `backend/tests/test_mvp_report_compare.py`
- `backend/tests/test_start_scripts.py`
- `README.md`
- `SOFTWARE_TEST_PLAN.md`

计划新增：

- `docs/MVP_SAMPLE_ACCEPTANCE.md`

## 11. 验收标准

1. 正式样机入口缺少供应商、样机编号或测试人员时，执行失败并明确提示缺失字段。
2. 一次成功运行生成的 JSON 包含 `mvp.sample_test_record.v1`、带时区的 `tested_at` 和规范化后的测试字段。
3. `needs_review` 必须带复核说明，但不改变自动验收的 `ok` 和退出码。
4. CSV 包含测试时间、人员、地点、目的、测试备注、复核状态、复核说明和 `sample_run_status`。
5. 旧报告仍能参与 CSV 对比，不因缺少新对象而报错。
6. README 和测试计划提供一条可复制的样机执行示例和字段说明。
7. 相关单元测试、完整后端测试和 Python 编译检查通过，PowerShell 样机脚本完成一次本地 smoke test。

## 12. 风险与后续决策

- 当前自动测试验证的是软件流程和设备命令确认，不验证真实光学成像质量。
- 真实设备接入后，适配器返回成功仍不必然等于物理动作已经正确发生，需要设备回执或人工证据补充。
- 投影亮度、视角、噪声、延迟、温升和连续运行时长的硬门槛，必须基于已选样机规格、测量工具和实测分布另行确定。
- 测试人员姓名可能属于个人信息；报告仅保存在本地运行目录，后续若上传或共享，需要再定义脱敏和访问权限。

本规格控制的是“测试记录可信且可追溯”，不是提前宣称“硬件已经验收合格”。
