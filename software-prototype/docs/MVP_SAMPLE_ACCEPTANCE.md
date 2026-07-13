# MVP 样机实测验收表

## 使用边界

本表用于记录供应商样机的 MVP 软件链路和人工观察事实。`sample_run_status=pass` 不代表整机采购验收通过，真实光学、音频、温升和连续运行指标需在硬件型号确定后另行设定量化门槛。

## 测试前记录

| 字段 | 必填 | 记录要求 |
| --- | --- | --- |
| 供应商 | 是 | 使用合同或样机标签上的名称 |
| 样机编号 | 是 | 每台样机使用稳定且唯一的编号 |
| 固件版本 | 建议 | 无法读取时留空并在测试备注说明 |
| 测试批次 | 建议 | 同一轮横向对比使用同一批次 ID |
| 测试人员 | 是 | 记录实际操作人 |
| 测试地点 | 否 | 记录实验台或房间名称 |
| 测试目的 | 是 | `supplier_sample`、`regression`、`comparison` 或 `other` |

## 执行命令

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "C:\Users\Administrator\Documents\New project\software-prototype\scripts\Run-MvpSample.ps1" -SupplierName "Vendor A" -HardwareSampleId "sample-001" -FirmwareVersion "fw-0.3.1" -TestBatchId "batch-202607" -TestOperator "QA One" -TestLocation "Bench 3" -TestPurpose "supplier_sample" -TestNotes "room light, first run" -UpdateComparison
```

## 自动场景核对

确认报告包含五个场景：`readiness_visibility`、`homecoming_wake`、`companion_chat`、`reminder_creation`、`memory_privacy`。任一场景失败时，自动结果为 `blocked`。

## 人工观察

| 观察项 | 只记录可复现事实 |
| --- | --- |
| 投影视觉与稳定性 | 环境光、闪烁、画面中断、视觉变化 |
| 音频输出 | 无声、破音、音画明显不同步 |
| 交互响应 | 输入后是否完成预期形象和语音动作 |
| 连续运行 | 运行时长、重启、卡死、异常温升现象 |
| 断网恢复 | 断网提示、恢复联网后的可用状态 |

发现问题时使用 `-ReviewStatus "needs_review" -ReviewNotes "现象；复现步骤；证据文件名"` 重新生成可追溯报告。没有问题时保持默认 `not_flagged`。

## 状态解释

| `sample_run_status` | 含义 | 后续动作 |
| --- | --- | --- |
| `pass` | 自动场景通过且存在完整、语义有效、未标记的 `mvp.sample_test_record.v1` | 进入负责人硬件评审，不自动采购 |
| `blocked` | 自动场景或软件链路失败 | 修复或复测 |
| `needs_review` | 人工标记问题，或记录缺失、不完整、格式或语义无效 | 查看复核说明和证据后决定复测 |

完整、语义有效的测试记录必须使用 `mvp.sample_test_record.v1`，包含所有规定字段、带时区的 ISO 时间戳和非空测试人员；可选地点或备注若填写必须是非空文本，测试目的只能是 `supplier_sample`、`regression`、`comparison` 或 `other`，且 `other` 必须有测试备注。schema 错误、时间戳格式或时区错误、操作人缺失、非法测试目的、空白可选文本或违反条件备注规则都会归为 `needs_review`。

## 数据安全

报告保存在本地 `runtime-data`。不得在参数、备注、报告或截图中写入 Token、账号密码、Wi-Fi 密码、完整用户对话或其他敏感信息。
