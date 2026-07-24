# RK3588 安卓硬件验收 App — Task 9 增量架构设计 + 任务分解（T9）

> 本文档基于实际读取的 `TASK9_INCREMENTAL_PRD.md`、旧设计文档 `2026-07-15-rk3588-hardware-acceptance-app-design.md` 与现有源码（见末尾「代码事实依据」）产出。结论以代码事实为准，不臆测。
>
> 范围：仅描述相对已交付骨架的**增量变更**——把 `unavailableActionRunner = { false }` 替换为真实 runner，使命令被真实执行、报告真实落盘、设备可开机自启，并补最小配置 UI 与 instrumentation 测试。沿用现有 audio / render / report / command / config / network 模块，**不重写任何能力模块**。

---

## 1. 实现方案概述（含 A–F 决策与理由）

### A. actionRunner 真实接线方案（核心）

- **新增真实 runner** `LocalActionRunner`（包 `com.ai3dcompanion.acceptance.action`），实现既有 `CommandActionRunner { fun execute(command): Boolean }`。构造入参：
  - `audio: AudioTestController`（生产用 `AndroidAudioTestController(applicationContext)`）
  - `renderHolder: RenderSurfaceHolder`（见 B，提供 `DisplayTestView?`）
  - `reporter: RunReporter`（见 C，负责累积 checks/metrics 并落盘）
  - `clock: () -> Long`、`captureMs: Long = 500`、`frameWaitMs: Long = 1000`
- **audio_tts(mock) 回路测试**（PRD P0-1）：
  1. `audio.playChannel(LEFT, cappedMs)` 与 `audio.playChannel(RIGHT, cappedMs)` 各播一段有界测试音（44.1kHz 立体声，时长由 `payload.durationMs` 经 `coerceIn(1,3000)` 限定）。
  2. `audio.captureFor(captureMs)` 做有界麦克风采集 + `AudioSignalAnalyzer` 能量/削波分析。
  3. **本地成功判据**：播放未抛硬错（AudioTrack 可用、未抛异常）且采集**不是** `BLOCKED`（即权限已授予；emulator 无真实 mic 时返回 `NOT_RUN` 也接受）。
  4. **播放 check 永远保持 `NOT_RUN` + code `playback_requires_physical_verification`**——沿用 `AndroidAudioTestController.playChannel` 现有返回值，runner **不得**把它升级为 `pass`。capture check 如实记录 `status/code/evidence`（energy/削波）。
  5. 任一硬失败（播放抛异常 / capture 返回 `BLOCKED`）→ 记录对应 check 后 `execute` 返回 `false`。
- **avatar_state 真实渲染**（PRD P0-2，见 B）：
  - 若渲染面可用 → `view.setAvatarState(state)` 驱动 GL 渲染器进入指定状态；有界等待 `frameWaitMs` 轮询 `frameTimingSnapshot().sampleCount`；以「着色器编译成功（`renderEvidence()==null`）且 `sampleCount>0`」作为真实渲染证据 → check status = `PASS`，evidence = fps/帧数/卡顿数；否则 `NOT_RUN`。
  - 若渲染面不可用 → 记 `BLOCKED` check，`execute` 返回 `false`（不谎报）。
- **报告组装与落盘**（PRD P0-3）：每次 `execute` 完成后，runner 把本次命令产生的 checks 通过 `reporter.addCheck(...)`（按 checkId 去重覆盖）写入运行中的 `AcceptanceReport`，并 `reporter.writeActive()`（经 `AcceptanceReportStore.write()` 原子落盘）。整体 `runId` 报告在 Service 停止时 `reporter.finalize()` 收尾（写 `ended_at`）。**沿用 `hardware.acceptance.v1` schema 与既有 `ReportJsonEncoder`/`AcceptanceReportStore`，不新增编码逻辑。**
- **不谎报契约**：硬失败一律 `false` → `CommandExecutor` 转 `INDETERMINATE` 且不 ack（既有编排已正确）。

### B. avatar_state 渲染可达性（关键选型）

**选型：③ 共享渲染器引用（Application 级持有），Activity 与 Service 通过单例 `RenderSurfaceHolder` 交换 `DisplayTestView` 引用；前台 Service 在已配置分支额外 `startActivity(MainActivity, NEW_TASK)` 确保显示面存在。**

理由与降级行为：
- 现状 `DisplayTestView`/`DisplayTestRenderer` 仅由 `MainActivity` 创建，是最小改动、最稳的渲染宿主（既有 `FullscreenRendererTest` 已验证其 GL 行为）。不引入 `Presentation`/独立 `GLSurfaceView`（选①成本高、与沉浸式全屏冲突）也不新建轻量渲染 Activity（选②需额外生命周期与屏幕管理）。
- 新增 `object RenderSurfaceHolder { var view: DisplayTestView? = null }`：
  - `MainActivity.onCreate` 创建 `renderView` 后 `RenderSurfaceHolder.view = renderView`；`onDestroy` 时若为同一实例则置空。
  - runner 通过 `RenderSurfaceHolder.view` 读取，**可空**。
- **前台 Service 确保显示可见**：`DeviceAgentService.startLoopIfConfigured` 在 `Configured` 分支、启动轮询前调用 `ensureDisplayVisible()` —— `startActivity(Intent(this, MainActivity::class.java).addFlags(FLAG_ACTIVITY_NEW_TASK))`。前台 Service 起 Activity 受系统允许（Service 已 `startForeground`）；`MainActivity` 为 LAUNCHER，会被带到前台并填充 `RenderSurfaceHolder`。
- **降级**：若 `RenderSurfaceHolder.view == null`（如固件禁止后台起 Activity、`MainActivity` 未存活），`execute(avatar_state)` 记 `BLOCKED` 并返回 `false`，**绝不谎报已渲染**。音频回路测试不依赖显示面，仍可在无人值守下完成。

### C. 报告 run 边界（PRD P0-3 / 待确认#5）

**选型：一次 agent 启动 = 一个 `runId`，命令作为 checks 累积进同一份报告；`AcceptanceReportStore` 按 `runId` 单文件，运行中覆盖写入，停止时收尾。**

- `runId` 生成规则：`"acceptance-" + deviceId.replace(Regex("[^A-Za-z0-9_-]"), "_") + "-" + startEpochMs.toString(36)`（满足 `RUN_ID_PATTERN` `[A-Za-z0-9][A-Za-z0-9_-]{0,127}`）。
- `RunReporter`（新增，包 `report`）：
  - 构造：`runId`、`identity: DeviceIdentity`、`reportStore`、`clock`。
  - `addCheck(check)`（按 `id` 去重覆盖，避免命令重试导致重复 check）、`addMetric(name, value)`、`recordCommandChecks(commandId, checks)`（自动加 `commandId` 前缀做 checkId）。
  - `writeActive(): File?` 组装 `AcceptanceReport(endedAt = null)` 并 `reportStore.write`（active 文件不会被 retention 删除，因 `isCompletedReport` 要求 `ended_at`）。
  - `finalize(): File?` 设 `endedAt` 写最终报告（completed，纳入 50 份 retention）。
- **组装位置**：checks/metrics 在 `LocalActionRunner` 内产生并喂给 `RunReporter`；`RunReporter` 实例在 `DeviceAgentService` 启动轮询时创建（持有 deviceId + `DeviceIdentityCollector.collect()`），作为构造参数注入 `LocalActionRunner` → `CommandExecutor`。Service 停止（`lifecycle.finish`）时调用 `reporter.finalize()`。
- 若用户更想要「每命令一份报告」，仅需把 `runId` 改为 `commandId` 并简化 `RunReporter` 为一次性写入（实现注意，非本设计默认）。

### D. BootReceiver（PRD P0-4 / 待确认#1）

- 新增 `BootReceiver : BroadcastReceiver`（包 `boot`），监听 `BOOT_COMPLETED`。
- Manifest 增加 `<uses-permission android:name="android.permission.RECEIVE_BOOT_COMPLETED"/>` 与 `<receiver android:name=".boot.BootReceiver" android:exported="false"><intent-filter><action android:name="android.intent.action.BOOT_COMPLETED"/></intent-filter></receiver>`。
- `onReceive`：仅当 `action == BOOT_COMPLETED` 时 `handleBoot(context)`；经**可测纯函数** `decideBootAction(loader: () -> AcceptanceConfig?): BootAction` 分流（仿 `DeviceAgentService.decideDeviceAgentStart` 既有模式）：
  - `StartService` → `context.startForegroundService(Intent(context, DeviceAgentService::class.java).setAction(ACTION_START))`。
  - `OpenConfig` → `context.startActivity(Intent(context, ConfigActivity::class.java).addFlags(FLAG_ACTIVITY_NEW_TASK))`（引导配置，不静默）。
  - `RecordBlocked` → `AcceptanceConfigStore(context, isDebug).recordDeviceAgentStatus(NOT_CONFIGURED)`（autostart failure is reported rather than hidden）。
- **默认策略（待确认#2，本设计取 `OpenConfig` 优先）**：已配置→`StartService`；未配置→`OpenConfig`（引导 UI）。若固件/Android 12+ 禁止后台 Receiver 起 Activity，则回退为 `RecordBlocked`。该默认可在 P2 配置化（T9-P2-2）。

### E. 配置入口（PRD P1-3 / 待确认#2，建议项）

- 新增 `ConfigActivity : Activity`（包根或 `config`），最小布局 `activity_config.xml`：3 个 `EditText`（baseUrl / deviceId / pollIntervalMs）+「保存」按钮 + 状态 `TextView`。
- 保存：`AcceptanceConfigStore(this, isDebug).save(baseUrl, deviceId, pollIntervalMs)`（沿用既有实现与校验，含 `normalizeBaseUrl`、deviceId 长度、pollInterval 范围 250–300000ms）。成功 → `finish()`（返回/触发后续自启）；失败 → 显示错误文案（捕获 `IllegalArgumentException`）。
- `MainActivity` 入口：若 `AcceptanceConfigStore.load() == null`，在沉浸式全屏上叠加一个最小「配置」按钮（`ImageButton`/`Button`，透明背景），点击跳 `ConfigActivity`；已配置则隐藏（不破坏既有 `FullscreenRendererTest` 的沉浸式/全屏断言）。
- `BootReceiver` 未配置 → 引导至 `ConfigActivity`（见 D）。
- **运行时权限注意（关键）**：`RECORD_AUDIO` 已在 Manifest，但 `MainActivity` 当前仅请求 `POST_NOTIFICATIONS`。为使 audio 回路 capture 不落入 `BLOCKED`，`MainActivity` 在成为渲染宿主时（或 `ConfigActivity` 保存后准备启动 agent 时）须**运行时请求 `RECORD_AUDIO`**（与现有通知权限请求同模式）。否则 capture 返回 `BLOCKED` → audio runner 返回 `false` → 命令不 ack（诚实但功能不可用）。实现时把 `RECORD_AUDIO` 请求加进 `MainActivity`（见任务 T9-2/T9-4 的 MainActivity 改造）。

### F. instrumentation 测试方案（PRD P1-1 / P1-2）

新增 2 个测试类，沿用既有 `AndroidJUnit4` + `ApplicationProvider` + `ActivityScenario` + `uiAutomation.grantRuntimePermission` 栈（**不引入任何新依赖**）：

1. **`ActionRunnerIntegrationTest`**（建议放 `androidTest/action/` 或 `androidTest/command/`）：
   - 用 `ActivityScenario.launch(MainActivity::class.java)` 取得真实 `DisplayTestView`（经 `activity.displayTestView()`），`grantRuntimePermission(RECORD_AUDIO)`（仿 `AudioLifecycleTest`）。
   - 以**真实** `AndroidAudioTestController(ctx)` + `RenderSurfaceHolder.view` + 测试用隔离 `ContextWrapper`（仿 `AcceptanceReportStoreTest.withTestContext`，使报告写入测试私有目录）+ `RunReporter` 构造 `LocalActionRunner`，注入 `CommandExecutor(deviceId, journal, runner)`。
   - 驱动 `audio_tts(mock)` pending 命令：`execute` → 断言 `outcome==ExecutionOutcome(true,true,"executed")`；断言报告文件存在且含 `audio_playback_left/right` check，`status=="not_run"`、`code=="playback_requires_physical_verification"`；断言报告中**无**把播放 check 升级为 `pass`（扫描 checks 的 status 字段）；`audio_capture` check 存在。
   - 驱动 `avatar_state` 命令：断言 `outcome.success==true`；断言报告含 avatar check，evidence 含帧时序（fps/sampleCount），且 `sampleCount>0`。
   - **幂等**：用计数 spy 包住真实 runner（`val spy = object: CommandActionRunner { var n=0; override fun execute(c)= run{ n++ ; real.execute(c) } }`），同 commandId 二次 `execute` → 断言 `outcome.code in {"ack_only","already_acknowledged"}` 且 `spy.n == 1`（重复 commandId 不重放本地动作）。
2. **`BootReceiverTest`**（建议放 `androidTest/boot/`）：
   - 直接单测**纯函数** `decideBootAction`：配置存在→`StartService`；配置缺失→`OpenConfig`/`RecordBlocked`（按默认策略断言）。
   - 集成：`AcceptanceConfigStore.save(...)` 写入配置后，直接调用 `receiver.onReceive(context, Intent(ACTION_BOOT_COMPLETED))`，断言 `AcceptanceConfigStore.deviceAgentStatus()` 进入 `RUNNING`（Service 已 `startForegroundService` 并置状态）；未配置分支断言**不**误启（状态保持 `NOT_CONFIGURED` 或引导配置，不出现 `RUNNING` 假象）。
   - 不破坏既有 8 个测试（新增包路径隔离，不改动既有类）。

---

## 2. 框架 / 技术选型

- **零新增第三方依赖**（PRD P0-5 / 待确认#6）。`build.gradle.kts` **保持不变**。
- 生产（main）代码仅用：Android Framework（Context/Service/BroadcastReceiver/Activity/GLSurfaceView/Intent/Notification…）+ Kotlin stdlib + 内置 `org.json`。**不引入任何 AndroidX 运行时依赖。**
- 测试（androidTest）沿用既有 `androidx.test.*`（`core/runner/ext/junit/espresso`），与现有 8 个测试一致。
- 架构模式：保持现有「Service 持有轮询 Loop + 纯函数决策 + 接口化能力模块」风格；runner 通过接口（`CommandActionRunner`/`AudioTestController`/持有引用）解耦，利于注入测试。

---

## 3. 文件清单（新增 / 修改）

### 新增文件
| 相对路径（相对 `device-android/app/src`） | 用途 |
|---|---|
| `main/java/com/ai3dcompanion/acceptance/action/LocalActionRunner.kt` | 实现 `CommandActionRunner` 的真实执行器：audio 回路测试 + avatar 渲染 + 喂 `RunReporter`。 |
| `main/java/com/ai3dcompanion/acceptance/report/RunReporter.kt` | 按 `runId` 累积 checks/metrics，active/finalize 两种写入。 |
| `main/java/com/ai3dcompanion/acceptance/render/RenderSurfaceHolder.kt` | `object` 单例，持有 `DisplayTestView?`，Activity↔Service 共享渲染面。 |
| `main/java/com/ai3dcompanion/acceptance/identity/DeviceIdentityCollector.kt` | 读 `Build`/包信息生成 `DeviceIdentity`（supplier/sampleId/boardModel/firmware/appVersion/androidBuild）。 |
| `main/java/com/ai3dcompanion/acceptance/boot/BootReceiver.kt` | `BOOT_COMPLETED` 接收器 + `decideBootAction` 纯函数。 |
| `main/java/com/ai3dcompanion/acceptance/ConfigActivity.kt` | 最小配置 UI，调用 `AcceptanceConfigStore.save()`。 |
| `main/res/layout/activity_config.xml` | 配置页布局（3 输入 + 保存 + 状态）。 |
| `main/res/values/strings.xml`（追加条目） | config 相关文案（标题/占位/保存/错误）。 |
| `androidTest/java/com/ai3dcompanion/acceptance/action/ActionRunnerIntegrationTest.kt` | runner 触发链路测试（audio+avatar+报告+幂等）。 |
| `androidTest/java/com/ai3dcompanion/acceptance/boot/BootReceiverTest.kt` | BootReceiver 自启/未配置测试。 |

### 修改文件
| 文件 | 修改点 |
|---|---|
| `main/java/com/ai3dcompanion/acceptance/service/DeviceAgentService.kt` | 删除 `unavailableActionRunner`；构造 `RunReporter`+`LocalActionRunner`（注入 `AndroidAudioTestController`/`RenderSurfaceHolder`/identity）传入 `CommandExecutor`；`Configured` 分支加 `ensureDisplayVisible()`（起 MainActivity）；worker 结束时 `reporter.finalize()`。 |
| `main/java/com/ai3dcompanion/acceptance/MainActivity.kt` | `onCreate` 设 `RenderSurfaceHolder.view = renderView`；`onDestroy` 清空；新增 `RECORD_AUDIO` 运行时请求；未配置时显示「配置」入口按钮跳 `ConfigActivity`。 |
| `main/AndroidManifest.xml` | 加 `RECEIVE_BOOT_COMPLETED` 权限；声明 `ConfigActivity`（`exported=false`）；声明 `BootReceiver`（`exported=false` + `BOOT_COMPLETED` intent-filter）。 |
| `build.gradle.kts` | **不改**（确认零新增依赖）。 |

---

## 4. 数据结构与接口（关键类签名，非完整代码）

```kotlin
// ---- 渲染面共享（新增） ----
object RenderSurfaceHolder {
    var view: DisplayTestView? = null          // MainActivity 设置/清空，runner 读取（可空）
}

// ---- 设备身份（新增） ----
data class DeviceIdentity(
    val deviceId: String, val supplier: String, val sampleId: String,
    val boardModel: String, val firmwareVersion: String,
    val appVersion: String, val androidBuild: String,
)
object DeviceIdentityCollector {
    fun collect(deviceId: String, context: Context): DeviceIdentity  // 读 Build + PackageInfo
}

// ---- 运行报告累积器（新增） ----
class RunReporter(
    private val runId: String,
    private val identity: DeviceIdentity,
    private val reportStore: AcceptanceReportStore,
    private val clock: () -> Long = { System.currentTimeMillis() },
) {
    fun addCheck(check: AcceptanceCheck)                 // 按 id 去重覆盖
    fun addMetric(name: String, value: Double)
    fun recordCommandChecks(commandId: String, checks: List<AcceptanceCheck>) // 自动加 commandId 前缀
    fun writeActive(): File?                             // endedAt=null 覆盖写
    fun finalize(): File?                                // 设 endedAt 写最终
    private fun buildReport(endedAt: String?): AcceptanceReport
}

// ---- 真实执行器（新增，实现既有 fun interface） ----
class LocalActionRunner(
    private val audio: AudioTestController,
    private val renderHolder: RenderSurfaceHolder,
    private val reporter: RunReporter,
    private val clock: () -> Long = { System.currentTimeMillis() },
    private val captureMs: Long = 500,
    private val frameWaitMs: Long = 1000,
) : CommandActionRunner {
    override fun execute(command: DeviceCommand): Boolean = when (val p = command.payload) {
        is AvatarStatePayload -> runAvatar(command.commandId, p)
        is AudioTtsPayload    -> runAudio(command.commandId, p)
    }
    private fun runAvatar(commandId: String, p: AvatarStatePayload): Boolean { /* holder 空→BLOCKED+false；否则 setAvatarState+等帧+PASS/NOT_RUN check+writeActive */ }
    private fun runAudio(commandId: String, p: AudioTtsPayload): Boolean { /* playChannel L/R + captureFor；组装 3 个 check；硬失败/ BLOCKED→false；否则 addCheck+writeActive+true */ }
}

// ---- 既有接口（仅引用，不修改） ----
// CommandActionRunner.execute(command): Boolean
// AudioTestController.playChannel(channel, durationMs): AudioTestResult  // 返回 NOT_RUN + playback_requires_physical_verification
// AudioTestController.captureFor(durationMs): AudioTestResult
// AcceptanceReportStore.write(report): File                            // 原子写，runId 单文件
// ReportJsonEncoder.encode(report): String                            // schema hardware.acceptance.v1
// AcceptanceCheck(id, status, expected, observed, errorCode?, evidence)
// AcceptanceReport(runId, deviceId, supplier, sampleId, boardModel, firmwareVersion, appVersion, androidBuild, startedAt, endedAt?, checks, metrics, overallStatus)

// ---- BootReceiver（新增） ----
class BootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action == Intent.ACTION_BOOT_COMPLETED) handleBoot(context)
    }
    private fun handleBoot(context: Context) = when (decideBootAction { AcceptanceConfigStore(context, isDebug(context)).load() }) {
        BootAction.StartService -> context.startForegroundService(Intent(context, DeviceAgentService::class.java).setAction(ACTION_START))
        BootAction.OpenConfig   -> context.startActivity(Intent(context, ConfigActivity::class.java).addFlags(FLAG_ACTIVITY_NEW_TASK))
        BootAction.RecordBlocked-> AcceptanceConfigStore(context, isDebug(context)).recordDeviceAgentStatus(DeviceAgentStatus.NOT_CONFIGURED)
    }
    companion object {
        fun decideBootAction(loader: () -> AcceptanceConfig?): BootAction   // 纯函数，可单测
    }
}
sealed interface BootAction { object StartService : BootAction; object OpenConfig : BootAction; object RecordBlocked : BootAction }

// ---- ConfigActivity（新增） ----
class ConfigActivity : Activity() {
    // 读 3 个 EditText → try AcceptanceConfigStore.save(baseUrl, deviceId, pollIntervalMs)
    // 成功 finish()；失败 Toast/状态文案显示 IllegalArgumentException.message
}
```

**check 组装约定（供 runner 与测试对齐）**
- `id` 形如 `audio_playback_left_<commandId>`、`audio_playback_right_<commandId>`、`audio_capture_<commandId>`、`avatar_render_<commandId>`（保证重试去重 + 报告可读）。
- audio_playback check：`status=NOT_RUN, code="playback_requires_physical_verification", expected="bounded test tone routed on {LEFT|RIGHT}", observed="played bounded tone; physical pass requires human verification", evidence="channel=<L/R>"`。
- audio_capture check：`status=captureResult.status, code=captureResult.code, evidence="energyPeakDb=..;nonZeroSamples=..;clipped=.."`。
- avatar_render check：`status=PASS|NOT_RUN, expected="avatar_state '<state>' rendered via GLES3 pipeline", observed="frames=<n>;fps=<v>;stalls=<s>", evidence=renderEvidence()?:"none"`。
- `overallStatus` = checks 中最严重者（pass<not_run<blocked<failed 的劣化序）。

---

## 5. 程序调用流程（时序）

### 5.1 命令 pending → 真实执行 → 报告落盘
```text
BackendClient.pending(deviceId)
   -> DeviceAgentLoop.runCycle() 遍历命令
   -> CommandExecutor.execute(command, now)
        [既有校验/TTL/设备匹配/幂等/状态机]
        -> RECEIVED 转 EXECUTING
        -> actionRunner.execute(command)        // = LocalActionRunner
             ├─ AudioTtsPayload:
             │     audio.playChannel(LEFT/RIGHT, dur)   // NOT_RUN + playback_requires_physical_verification
             │     audio.captureFor(captureMs)          // NOT_RUN / BLOCKED + 分析
             │     reporter.recordCommandChecks(cmdId, [3 checks])  // 播放保持 not_run
             │     reporter.writeActive()               // 原子落盘 hardware.acceptance.v1
             │     返回 true（仅当 播放无硬错 且 capture != BLOCKED）
             └─ AvatarStatePayload:
                   view = RenderSurfaceHolder.view
                   空 -> 记 BLOCKED check, writeActive, 返回 false
                   非空 -> view.setAvatarState(state); 等帧(frameWaitMs)
                          记 PASS/NOT_RUN check; writeActive; 返回 (status==PASS)
        -> SUCCEEDED（true）-> DeviceAgentLoop 发 event + acknowledge
   (runner 返回 false -> CommandExecutor 转 INDETERMINATE, 不 ack；诚实)
```

### 5.2 开机 → BootReceiver → Service（自启）
```text
系统 BOOT_COMPLETED
   -> BootReceiver.onReceive
   -> decideBootAction(loader)
        Configured   -> startForegroundService(ACTION_START)
                           -> DeviceAgentService.onStartCommand(ACTION_START)
                                startInForeground(); startLoopIfConfigured()
                                  Configured -> ensureDisplayVisible()  // startActivity MainActivity NEW_TASK
                                              构建 RunReporter + LocalActionRunner
                                              worker: loop（见 5.1）
        NotConfigured-> OpenConfig  -> startActivity(ConfigActivity NEW_TASK)  // 引导，不静默
        Failed       -> recordDeviceAgentStatus(FAILED)
```

---

## 6. 任务列表 T9（有序、含依赖、按实现顺序）

> 共 5 个实现任务，覆盖 PRD 需求池 T9-P0-1~5、T9-P1-1~3。P0-5（零依赖/最小变更）为跨任务约束，体现在每个任务的「约束」中。P2 两项（T9-P2-1 adb 注入、T9-P2-2 自启默认可配置）不在本次增量，列为后续。

### T9-1 基础设施、Manifest 与资源配置（P0-5 落地骨架）— P0
- **依赖**：无。
- **涉及文件**：`AndroidManifest.xml`（加 `RECEIVE_BOOT_COMPLETED` 权限 + 声明 `ConfigActivity`、`BootReceiver`）、`res/values/strings.xml`（追加 config 文案）、`render/RenderSurfaceHolder.kt`（新增）、`identity/DeviceIdentityCollector.kt`（新增）。
- **内容**：搭好所有新增组件的声明与骨架；`RenderSurfaceHolder` 单例；`DeviceIdentityCollector` 实现（读 `Build`）。
- **验收点**：Manifest 合法可编译；`RenderSurfaceHolder.view` 可设可清；`DeviceIdentityCollector.collect()` 返回合法 `DeviceIdentity`（字段非空且符合报告 schema）。

### T9-2 真实 actionRunner 接线 + 报告组装（P0-1 / P0-2 / P0-3）— P0
- **依赖**：T9-1。
- **涉及文件**：`action/LocalActionRunner.kt`（新增）、`report/RunReporter.kt`（新增）、`service/DeviceAgentService.kt`（删除 `unavailableActionRunner`，注入 runner/reporter，加 `ensureDisplayVisible()`，结束时 `finalize()`）、`MainActivity.kt`（设/清 `RenderSurfaceHolder.view`；**运行时请求 `RECORD_AUDIO`**）。
- **内容**：实现 audio 回路测试、avatar 渲染（经 holder）、`RunReporter` 累积与落盘；Service 组装依赖链。
- **约束**：零新依赖；播放 check 恒为 `not_run`；硬失败返回 false。
- **验收点**：用伪造 pending 在真机/模拟器驱动 `audio_tts`/`avatar_state` 时 `CommandExecutor` 返回 `executed`；报告落盘且 `audio_playback_*` 为 `not_run`；`avatar` 在 `MainActivity` 存活时 `PASS`、未存活时 `BLOCKED+false`；无 `RECORD_AUDIO` 时 capture 为 `BLOCKED` 且 audio 不误判成功。

### T9-3 BootReceiver 开机自启（P0-4）— P0
- **依赖**：T9-1（Manifest receiver 声明）、T9-2（`ACTION_START` 已可用）。
- **涉及文件**：`boot/BootReceiver.kt`（新增）、`AndroidManifest.xml`（receiver 已在 T9-1 声明，此处确认 wiring）、`service/DeviceAgentService.kt`（`ensureDisplayVisible`/`ACTION_START` 复用）。
- **内容**：`decideBootAction` 纯函数 + `onReceive` 分流；已配置起 Service，未配置引导/记录。
- **验收点**：发 `BOOT_COMPLETED` 且已配置 → Service 进入 `RUNNING` 并前台通知；未配置 → 不误启、记录 `NOT_CONFIGURED` 或引导配置；不谎报。

### T9-4 配置入口 UI（P1-3）— P1
- **依赖**：T9-1（Manifest Activity 声明、strings）、复用既有 `AcceptanceConfigStore`。
- **涉及文件**：`ConfigActivity.kt`（新增）、`res/layout/activity_config.xml`（新增）、`MainActivity.kt`（未配置时显示「配置」入口按钮跳 `ConfigActivity`）、`AndroidManifest.xml`（Activity 声明已在 T9-1）。
- **内容**：最小配置表单经 `AcceptanceConfigStore.save()` 持久化；入口闭环。
- **验收点**：填入 baseUrl/deviceId/pollIntervalMs 保存后 `load()` 可回读；非法输入被拒并提示；保存后可由 BootReceiver/手动进入 agent；已满配置时主屏无配置入口（不破坏 `FullscreenRendererTest`）。

### T9-5 instrumentation 测试（P1-1 / P1-2）— P1
- **依赖**：T9-2、T9-3。
- **涉及文件**：`androidTest/.../action/ActionRunnerIntegrationTest.kt`（新增）、`androidTest/.../boot/BootReceiverTest.kt`（新增）。
- **内容**：注入真实 runner 驱动 audio+avatar，断言本地执行 true、报告落盘、`not_run` 不升级 `pass`、幂等不重放；BootReceiver 自启/未配置断言。
- **约束**：沿用既有 androidx.test；不破坏既有 8 个测试。
- **验收点**：新增 2 类测试全绿；既有 8 个测试仍全绿；`gradle :device-android:app:connectedDebugAndroidTest` 通过。

---

## 7. 依赖包列表

**无新增依赖。** `build.gradle.kts` 保持不变（仍仅 `junit` + `androidx.test.*` 的 `test/androidTest` 作用域）。生产代码零第三方运行时依赖，AndroidX 不进入 main。

---

## 8. 共享知识（跨文件约定）

- **runId 规则**：`"acceptance-" + deviceId.replace(Regex("[^A-Za-z0-9_-]"),"_") + "-" + startEpochMs.toString(36)`，须匹配 `RUN_ID_PATTERN`。
- **渲染面共享**：唯一通道是 `RenderSurfaceHolder.view`（可空单例）；`MainActivity` 设/清，runner 读；任何依赖渲染面的逻辑必须先判空并降级为 `BLOCKED`。
- **不谎报契约**：本地动作未真正完成（硬失败 / 权限缺失 / 渲染面缺失 / 播放物理通过无法验证）→ `execute` 返回 `false` → `CommandExecutor` 转 `INDETERMINATE` 不 ack；播放 check 永远 `not_run`。
- **报告写入**：每次成功/尝试后 `reporter.writeActive()`（active，`ended_at=null`，不被 retention 删）；Service 停止 `reporter.finalize()`（completed）。check 按 `id` 去重覆盖，命令重试不重复。
- **checkId 命名**：`<kind>_<commandId>`（如 `audio_playback_left_<cid>`），保证可读 + 去重。
- **测试注入方式**：生产 `LocalActionRunner` 经 `DeviceAgentService` 构造；测试直接 `new LocalActionRunner(realAudio, RenderSurfaceHolder(view), RunReporter(runId, identity, AcceptanceReportStore(isolatedCtx)))` 注入 `CommandExecutor`，并用计数 spy 验证幂等；隔离 `ContextWrapper` 防污染正式存储。
- **运行时权限**：`RECORD_AUDIO` 必须在使用 audio capture 前由 `MainActivity` 请求并获授权，否则 capture `BLOCKED` → audio 不成功。
- **设备身份来源**：`DeviceIdentityCollector` 当前用 `Build` 字段 best-effort（boardModel=Build.BOARD、firmwareVersion=Build.ID、supplier=Build.MANUFACTURER、sampleId=Build.SERIAL/"unknown"）；字段可被后续配置/注入覆盖。

---

## 9. 待明确事项（需工程师/用户拍板）

1. **未配置默认行为**（PRD 待确认#2）：本设计默认 `OpenConfig`（引导配置 UI）。若工程固件/Android 12+ 禁止后台 Receiver 起 Activity，则回退 `RecordBlocked`。**需用户确认首选策略**（影响 D 与 T9-3 验收）。
2. **设备身份真实来源**（C/共享知识）：`supplier`/`sampleId` 当前用 `Build` best-effort 占位，验收报告需真实可复核标识。**需确认采集字段或由配置/外部注入提供**（T9-P2-1 可承接）。
3. **Service 起 MainActivity 的工程可行性**（B）：在锁屏/无桌面工程固件上 `startActivity(NEW_TASK)` 是否允许；若不允许，无人值守下 `avatar_state` 将恒为 `BLOCKED`（设计已含降级，但需确认可接受）。
4. **报告 run 粒度**（PRD 待确认#5）：本设计默认「一次 agent 启动 = 一个 runId 累积」。若用户偏好「每命令一份报告」，改为 `runId=commandId` 并简化 `RunReporter`（实现注意，非阻塞）。
5. **配置保存后是否自动拉起 Service**：本设计 `ConfigActivity` 保存后 `finish()`，由用户/BootReceiver 触发自启；是否需在保存成功时直接 `startForegroundService(ACTION_START)` 需确认（影响 E/T9-4 交互）。
6. **P2 两项**（T9-P2-1 adb/外部注入配置通道仅 debug；T9-P2-2 自启默认行为可配置）不在本次增量，列为后续迭代。

---

## 附录：代码事实依据（实际读取确认）

- `DeviceAgentService.kt:306` `unavailableActionRunner = CommandActionRunner { false }`（注释明示 Task 9 接线）；`CommandExecutor(config.deviceId, journal, unavailableActionRunner)` 位于 `:241`；编排完整，仅需真实 runner 返回 true。
- `CommandExecutor.kt`：`execute` 经校验/TTL/设备匹配/幂等（`SharedPreferencesCommandJournal`）后调用 `actionRunner.execute`；`ExecutionOutcome(success, shouldAck, code)`；`audio_tts` 仅 `mode=="mock"`（`:78`），`audio_url/base64/mime_type` 出现即 `unsupported`（DeviceCommand.kt`:111-114`）。
- `AndroidAudioTestController.playChannel` 返回 `AudioTestResult(NOT_RUN, "playback_requires_physical_verification", channel)`（`:184`）；`captureFor` 权限缺失返回 `BLOCKED("capture_permission_denied")`；分析经 `AudioSignalAnalyzer.analyze`。
- `DisplayTestView.setAvatarState(state)`（`:18`）、`frameTimingSnapshot()`、`renderEvidence()`；`DisplayTestRenderer` 用 GLES30，`renderEvidence()` 在着色器编译失败时为 `"display_shader_compile_failed"`。
- `ReportJsonEncoder.encode` schema `hardware.acceptance.v1`；`AcceptanceReportStore.write` 原子写（tmp+rename）、按 `runId` 单文件、`COMPLETED_REPORT_LIMIT=50`、completed 判定 `ended_at` 非空。
- `AcceptanceConfigStore.save/load` 已实现（含校验），生产代码此前从未调用；`normalizeBaseUrl` 仅允许 https，debug 下允许 localhost/私有网 http。
- `MainActivity` 仅请求 `POST_NOTIFICATIONS`，**未请求 `RECORD_AUDIO`**；`DisplayTestView` 仅由 `MainActivity` 创建。
- Manifest 现状：无 `RECEIVE_BOOT_COMPLETED`、无 `<receiver>`；`MainActivity` exported=true LAUNCHER，`DeviceAgentService` exported=false foregroundServiceType=dataSync。
- `build.gradle.kts`：仅 `junit` + `androidx.test.*`（test/androidTest 作用域），`namespace=com.ai3dcompanion.acceptance`，minSdk30/targetSdk36。
- 既有 androidTest 8 个：`AppLaunchTest`、`FullscreenRendererTest`、`AudioLifecycleTest`、`SharedPreferencesCommandJournalTest`、`ConnectivityCheckerTest`、`SystemMetricsCollectorTest`、`HttpBackendClientTest`、`AcceptanceReportStoreTest`。
