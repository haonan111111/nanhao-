# RK3588 安卓硬件验收 App —— Task 9 增量 PRD（仅变更部分）

> 本文档**只描述相对已交付状态的变更**，不重复完整 PRD。结论基于实际读取的设计文档、MVP 说明与源码（见末节「依据」）。

## 1. 增量目标

将 App 从「设备端命令代理骨架（命令能拉到 / 解析 / 幂等去重 / 事件上报，但本地执行永远返回失败、永远不 ack）」升级为**真机可跑完整验收闭环的可交付 App**：命令被真实执行、执行结果真实出 `hardware.acceptance.v1` 报告并落盘、设备开机可自启、关键链路有 instrumentation 测试守护。

## 2. 变更范围（只列变更）

### P0 — 接通 actionRunner（真实执行音频 / 显示并落盘报告）

- 替换 `DeviceAgentService.kt:306` 的 `unavailableActionRunner = CommandActionRunner { false }`，提供一个真实 runner。`CommandExecutor` 的编排（RECEIVED → EXECUTING → SUCCEEDED → ACKNOWLEDGED、TTL 校验、设备匹配、幂等去重）已完整，**只需真实 runner 在本地动作真正完成后才返回 `true`**。
- **audio_tts（仅 mock 模式，见依据）「真实触发」的定义**：不合成 / 不拉取真实语音，而是触发「音频硬件回路测试」——
  - 用 `AndroidAudioTestController.playChannel` 分别播放 LEFT / RIGHT 通道的有界测试音（44.1kHz 立体声）；
  - 用 `captureFor` 做有界麦克风采集（16kHz，含 AEC / NS 探测）并用 `AudioSignalAnalyzer` 做信号能量 / 削波分析；
  - 本地执行成功（runner 返回 true）的判据：音频通路初始化成功且未抛硬错误；**但播放结果在报告中保持 `not_run`（code `playback_requires_physical_verification`），绝不谎报扬声器物理通过**（既有的防假成功设计必须保留）。
- **avatar_state「真实渲染」的定义**：用 `DisplayTestView.setAvatarState(state)` 驱动 OpenGL 渲染器进入命令指定的视觉状态（idle / listening / thinking / speaking / sleeping / offline / error），并在该状态下至少渲染若干帧；报告记录实际显示模式与来自 `FrameTimingAggregator` 的帧时序 / 卡顿证据。
- **报告生成与落盘（当前未接线，见依据）**：本地动作成功后，按既有 `hardware.acceptance.v1` 结构（`ReportJsonEncoder` + `AcceptanceReportStore`）组装 `AcceptanceReport`（含设备身份、对应 check 的 status / expected / observed / evidence、metrics），通过 `AcceptanceReportStore.write()` 原子落盘（临时文件 + rename + 保留上限）。音频 / 显示执行结果必须进入报告，而非仅打印日志。
- 继续执行既有原则：**不得谎报执行成功**——任何硬失败（AudioRecord / AudioTrack 未初始化、渲染器不可用、权限缺失且无法绕过）必须返回 false，由 `CommandExecutor` 转为 `indeterminate` / 不 ack，绝不静默成功。

### P0 — 补 BootReceiver 开机自启 + Manifest 权限 / 组件

- 新增 `BootReceiver`，监听 `BOOT_COMPLETED`；Manifest 增加 `RECEIVE_BOOT_COMPLETED` 权限与 `<receiver android:exported="false">` 声明（参考现有 `MainActivity` / `DeviceAgentService` 的声明风格，零新增依赖）。
- 自启行为：**已配置**时直接发 `ACTION_START` 启动 `DeviceAgentService` 进入前台轮询；**未配置**时按设计文档「记录 blocked 结果」或引导至配置入口（二选一，见待确认），不得静默假成功。
- 与设计文档一致：若固件策略禁止无值守自启，须**上报 blocked 而非靠手动启动掩盖**（autostart failure is reported rather than hidden）。

### P1 — 补充 instrumentation 测试覆盖接线后的真实链路

- 在现有 8 个 androidTest 基础上新增（不破坏既有）：
  - **actionRunner 触发链路测试**：将真实 actionRunner 注入 `CommandExecutor`，用受控后端 / 伪造 pending 响应驱动 `audio_tts` 与 `avatar_state`，断言：本地执行返回 true、产生对应 check、报告经 `AcceptanceReportStore` 落盘、`not_run` 不升级为 `pass`、重复 commandId 不重放。
  - **BootReceiver 启动 Service 测试**：模拟 `BOOT_COMPLETED` 广播，断言已配置时自启 `DeviceAgentService`、未配置时不误启或正确记录 blocked。
- 沿用现有测试栈（AndroidJUnit4 + ActivityScenario + uiAutomation 授权），**AndroidX 仅限 test 作用域**（既有的 `androidx.test.*` 已如此，新增代码不得把 AndroidX 引入 main）。

### 配置入口（含建议）

- 现状：`AcceptanceConfigStore.save()` 存在但生产代码从未调用；App 内无任何配置输入 UI → agent 永远 `NOT_CONFIGURED`，自启后无法连后端。
- **建议（P1）**：补一个最小化配置入口（如独立 `ConfigActivity` 或 `MainActivity` 内的配置面板），让验收操作员输入 `baseUrl` / `deviceId` / `pollIntervalMs`，经既有 `AcceptanceConfigStore.save()` 持久化；BootReceiver 在未配置时优先引导至此入口。理由：目标是「真机自包含、可跑完整闭环的可交付 App」，依赖每次开机 adb 注入较脆弱。
- **备选（P2）**：保留 adb / 外部注入通道（如仅 debug 构建可用的广播 / ContentProvider 写入 SharedPreferences），用于 CI / 自动化与无屏场景。

## 3. 用户故事

1. **作为验收操作员**：我希望在 RK3588 样机上开机后 App 自动连上工程后端，当后端下发 `audio_tts(mock)` 命令时能真实播出测试音并采集回环、生成报告，这样我无需手动干预即可拿到可复核的音频验收证据。
2. **作为设备管理员**：我希望下发 `avatar_state` 命令时屏幕能真实渲染对应状态 / 动画，并把显示帧时序写进 `hardware.acceptance.v1` 报告，这样显示验收是可量化、可留痕的。
3. **作为验收操作员**：我希望首次使用时能在 App 内填入后端地址与设备号并保存，之后设备重启能自动进入验收，不必每次借助电脑 adb 注入配置。

## 4. 需求池（仅本次新增 / 变更）

- **P0**
  - T9-P0-1：actionRunner 真实执行 audio_tts(mock)（播放 L/R 测试音 + 采集分析），仅硬成功才返回 true；播放 check 保持 `not_run`（不谎报物理通过）。
  - T9-P0-2：actionRunner 真实执行 avatar_state（驱动渲染器进入指定状态并渲染若干帧）。
  - T9-P0-3：命令本地成功后组装 `hardware.acceptance.v1` 报告并经 `AcceptanceReportStore` 原子落盘（含设备身份、check、metrics）。
  - T9-P0-4：新增 `BootReceiver` + `RECEIVE_BOOT_COMPLETED` 权限与 `<receiver>`，已配置自启 Service，未配置记录 blocked / 引导。
  - T9-P0-5：零额外第三方依赖；沿用现有 audio / render / report 模块，最小变更、不重写能力模块。
- **P1**
  - T9-P1-1：新增 actionRunner 触发链路 instrumentation 测试（audio + avatar + 报告落盘 + 幂等）。
  - T9-P1-2：新增 BootReceiver 自启 Service 的 instrumentation 测试。
  - T9-P1-3：最小化配置入口（Activity / 面板）经 `AcceptanceConfigStore.save()` 持久化 baseUrl / deviceId / pollInterval。
- **P2**
  - T9-P2-1：adb / 外部注入配置通道（仅 debug），供 CI / 无屏自动化。
  - T9-P2-2：BootReceiver 内对「未配置」的默认行为可配置（引导 UI vs 仅记录 blocked）。

## 5. 验收准则（本次增量「完成」的定义）

1. 真机 / 模拟器安装后，**开机或发 `BOOT_COMPLETED` 后能自启** `DeviceAgentService`（已配置时），常驻前台通知可见。
2. 后端下发 `audio_tts(mock)` 命令：设备**真实播出有界测试音**、**真实采集麦克风并分析**，且**生成 `hardware.acceptance.v1` 报告落盘**；报告中音频播放 check 为 `not_run`（物理验证待人工），不出现「假 pass」。
3. 后端下发 `avatar_state` 命令：屏幕**真实渲染**对应视觉状态 / 动画，报告显示模式与帧时序证据已记录。
4. 命令执行**真实完成才 ack**；重复 commandId 不重放；过期命令不执行（沿用既有规则）。
5. 本次新增 **instrumentation 测试全部通过**，且未破坏既有 8 个测试。
6. 未配置时 agent 正确进入 `NOT_CONFIGURED` / blocked，**不谎报**已连后端或已执行。

## 6. 待确认问题（需用户 / 架构师拍板）

1. **BootReceiver 自启策略**：开机直接 `startForegroundService`（仅已配置时），还是「先启 MainActivity 再由用户 / 配置触发 agent」？Android 12+ 锁屏下 Receiver 直接起 Activity 受限，工程样机是否允许「已配置即无人值守自启」需确认。
2. **配置如何注入**：默认走「App 内最小配置 UI（推荐）」还是「adb / 外部注入」？是否两者都要（UI 为主、adb 为辅）？
3. **audio_tts 的「真实触发」具体语义**：确认 = 播放 L/R 测试音 + mic 回环采集分析（即既有硬件回路测试），**不**做 TTS 语音合成 / 不拉 `audio_url`（mock 模式本就拒绝 `audio_url` / base64）。有无额外期望（如同时验证音量 / 左右声道独立性）？
4. **avatar_state 渲染可达性**：渲染器当前在 `MainActivity` 内；前台 Service 独立运行。需确认 service 如何拿到 renderer——通过 Activity 绑定 / 共享引用，还是 service 自行承载 GLSurfaceView / Presentation？若 MainActivity 未存活，avatar_state 是「起 Activity 再渲染」还是「记 blocked」？
5. **报告时机 / 粒度**：每次命令成功即写一份报告，还是按 run 聚合（一次验收跑一份报告、命令作为 check 列表项）？既有 `AcceptanceReportStore` 按 `runId` 单文件，需确认 run 边界（一次 agent 启动 = 一个 runId？）。
6. **AndroidX 范围**：确认「零额外依赖」约束仅针对 main / 生产代码（test 已用 `androidx.test.*`）；新增代码不得向 main 引入任何 AndroidX 运行时依赖。

## 依据（实际读取）

- **设计文档** `2026-07-15-rk3588-hardware-acceptance-app-design.md`：架构含 BootReceiver / DeviceAgentService / DisplayTestRenderer / AudioTestController / AcceptanceReportStore；命令可靠性状态机；autostart failure must be reported rather than hidden。
- **源码事实**
  - `DeviceAgentService.kt:305-306` 桩 `unavailableActionRunner = CommandActionRunner { false }`（注释明示 Task 9 接线）。
  - `CommandExecutor.kt` 编排完整（校验 / TTL / 设备匹配 / 幂等 / 状态机），仅缺真实 runner；`ExecutionOutcome(success, shouldAck, code)`。
  - `AndroidAudioTestController.playChannel` 返回 `NOT_RUN / playback_requires_physical_verification`（防假成功，既有的设计意图）。
  - `DeviceCommand.kt:111` 与 `CommandExecutor.kt:78` 限定 `audio_tts` 仅 `mode == "mock"` 支持；`audio_url` / `audio_base64` / `mime_type` 出现即 `unsupported`。
  - `AcceptanceReportStore` + `ReportJsonEncoder`（schema `hardware.acceptance.v1`）已实现但**生产代码未调用**（仅 `AcceptanceReportStoreTest` 引用）→ 报告组装须新接线。
  - `AcceptanceConfigStore.save()` 已实现但**生产代码未调用** → 无配置入口，agent 永远 `NOT_CONFIGURED`。
  - Manifest 无 `RECEIVE_BOOT_COMPLETED`、无 `<receiver>`；渲染器 `DisplayTestView` / `DisplayTestRenderer` 仅驻留 `MainActivity`。
- **现有 androidTest（8 个）**：AppLaunchTest、FullscreenRendererTest、AudioLifecycleTest、SharedPreferencesCommandJournalTest、ConnectivityCheckerTest、SystemMetricsCollectorTest、HttpBackendClientTest、AcceptanceReportStoreTest。
