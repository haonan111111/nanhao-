# RK3588 Hardware Acceptance App Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a native Kotlin Android engineering APK that produces repeatable evidence for RK3588 display, audio, connectivity, command-loop, recovery, and stability acceptance.

**Architecture:** A single Android application contains a foreground device agent, a full-screen OpenGL ES test renderer, bounded hardware test controllers, and an app-private JSON report store. It consumes the existing backend device-command API over an isolated lab network and uses a persisted command journal so local actions are acknowledged only after successful execution.

**Tech Stack:** Android SDK 36, minimum API 30, AGP 9.1.1 with built-in Kotlin, Gradle 9.3.1, JDK language level 17 running on Android Studio JBR 21, Android platform APIs, OpenGL ES 3.0, JUnit 4.13.2, AndroidX Test 1.7.0/1.3.0, Espresso 3.7.0.

## Global Constraints

- Target sample is supplier-integrated RK3588, 8 GB RAM, 128 GB eMMC, Android 12.
- Application ID is `com.ai3dcompanion.acceptance`; this APK must not become the production device APK.
- Ordinary full-screen Android output is assumed to render directly as the holographic image; no vendor SDK or media player is allowed.
- Default behavior must not retain raw microphone audio, authorization tokens, complete dialogue history, or complete voice content.
- Development cleartext HTTP is permitted only in the debug manifest and only on an isolated lab network; release builds must deny cleartext traffic.
- Commands must retain backend validation, TTL, device ID, bounded retries, and acknowledgement rules.
- No command may be acknowledged before its local action succeeds.
- Android does not expose portable GPU utilization; report render FPS and frame stalls instead.
- Emulator results must never satisfy physical display, microphone, speaker, BLE radio, thermal, 8-hour, or 72-hour acceptance.
- Do not add Unity, a phone app, production OTA, accounts, payments, vendor cloud, or local LLM inference in this plan.

## Verified Toolchain Baseline

- Android Studio Quail 1 is installed at `D:\Android`.
- Bundled JBR is OpenJDK 21.0.10.
- Android SDK root is `C:\Users\Administrator\AppData\Local\Android\Sdk`.
- Platform `android-36.1`, Build Tools `36.1.0` and `37.0.0`, Emulator, and Platform Tools `37.0.0` are present.
- Android SDK Command-Line Tools, Android 12/API 31 system image, Android 36 platform, Build Tools 36.0.0, and an AVD are absent and must be installed from official Google packages.
- No reusable Gradle distribution or Android Gradle Plugin cache is present; the first build requires approved network downloads.

---

### Task 1: Reproducible Android Toolchain And Build Skeleton

**Files:**
- Modify: `.gitignore`
- Create: `software-prototype/scripts/Check-AndroidToolchain.ps1`
- Create: `software-prototype/device-android/settings.gradle.kts`
- Create: `software-prototype/device-android/build.gradle.kts`
- Create: `software-prototype/device-android/gradle.properties`
- Create: `software-prototype/device-android/gradle/wrapper/gradle-wrapper.properties`
- Generate: `software-prototype/device-android/gradle/wrapper/gradle-wrapper.jar`
- Generate: `software-prototype/device-android/gradlew`
- Generate: `software-prototype/device-android/gradlew.bat`
- Create: `software-prototype/device-android/app/build.gradle.kts`
- Create: `software-prototype/device-android/app/src/main/AndroidManifest.xml`
- Create: `software-prototype/device-android/app/src/debug/AndroidManifest.xml`
- Create: `software-prototype/device-android/app/src/main/res/values/strings.xml`
- Create: `software-prototype/device-android/app/src/main/java/com/ai3dcompanion/acceptance/MainActivity.kt`
- Test: `software-prototype/device-android/app/src/androidTest/java/com/ai3dcompanion/acceptance/AppLaunchTest.kt`

**Interfaces:**
- Consumes: installed Android Studio and SDK paths listed in the verified baseline.
- Produces: `./gradlew.bat`, an installable debug APK, and a toolchain check that later tasks use.

- [ ] **Step 1: Add Android local-output exclusions**

Append these exact entries to `.gitignore`:

```gitignore
# Android generated and machine-local files
software-prototype/device-android/.gradle/
software-prototype/device-android/local.properties
software-prototype/device-android/**/build/
software-prototype/device-android/.kotlin/
*.hprof
```

- [ ] **Step 2: Write the failing toolchain check**

Create `Check-AndroidToolchain.ps1` so it validates paths instead of mutating the machine:

```powershell
param(
    [string]$AndroidSdk = "$env:LOCALAPPDATA\Android\Sdk",
    [string]$JavaHome = "D:\Android\jbr"
)

$required = @(
    (Join-Path $JavaHome "bin\java.exe"),
    (Join-Path $AndroidSdk "platform-tools\adb.exe"),
    (Join-Path $AndroidSdk "emulator\emulator.exe"),
    (Join-Path $AndroidSdk "cmdline-tools\latest\bin\sdkmanager.bat"),
    (Join-Path $AndroidSdk "platforms\android-36\android.jar"),
    (Join-Path $AndroidSdk "build-tools\36.0.0\aapt2.exe")
)
$missing = @($required | Where-Object { -not (Test-Path -LiteralPath $_) })
$result = [ordered]@{ schema_version="android.toolchain.v1"; ready=($missing.Count -eq 0); missing=$missing }
$result | ConvertTo-Json -Depth 4
if ($missing.Count -gt 0) { exit 2 }
```

- [ ] **Step 3: Run the check and verify the known failure**

Run:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "software-prototype\scripts\Check-AndroidToolchain.ps1"
```

Expected: exit code `2`; JSON lists command-line tools, `platforms\android-36`, and `build-tools\36.0.0` as missing.

- [ ] **Step 4: Install only official missing SDK components**

With approval, open Android Studio `Tools > SDK Manager > SDK Tools`, install
`Android SDK Command-line Tools (latest)` from Google's configured repository,
and verify that `cmdline-tools\latest\bin\sdkmanager.bat` exists. Then accept
the Android SDK licenses and run:

```powershell
& "$env:LOCALAPPDATA\Android\Sdk\cmdline-tools\latest\bin\sdkmanager.bat" `
  "platforms;android-36" `
  "build-tools;36.0.0" `
  "platform-tools" `
  "emulator" `
  "system-images;android-31;google_apis;x86_64"
```

Expected: all packages finish with exit code `0`; no preview system image is used as the Android 12 substitute.

- [ ] **Step 5: Create the Android 12 AVD**

Run:

```powershell
"no" | & "$env:LOCALAPPDATA\Android\Sdk\cmdline-tools\latest\bin\avdmanager.bat" create avd `
  --name "RK3588_Acceptance_API31" `
  --package "system-images;android-31;google_apis;x86_64" `
  --device "pixel_4"
```

Expected: `emulator.exe -list-avds` includes `RK3588_Acceptance_API31`.

- [ ] **Step 6: Create the Gradle build files**

Use AGP 9.1.1 built-in Kotlin with this root plugin declaration:

```kotlin
// software-prototype/device-android/build.gradle.kts
plugins {
    id("com.android.application") version "9.1.1" apply false
}
```

Use this module baseline:

```kotlin
plugins { id("com.android.application") }

android {
    namespace = "com.ai3dcompanion.acceptance"
    compileSdk = 36

    defaultConfig {
        applicationId = "com.ai3dcompanion.acceptance"
        minSdk = 30
        targetSdk = 36
        versionCode = 1
        versionName = "0.1.0"
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}

dependencies {
    testImplementation("junit:junit:4.13.2")
    androidTestImplementation("androidx.test:core:1.7.0")
    androidTestImplementation("androidx.test:runner:1.7.0")
    androidTestImplementation("androidx.test.ext:junit:1.3.0")
    androidTestImplementation("androidx.test.espresso:espresso-core:3.7.0")
}
```

- [ ] **Step 7: Generate the Gradle 9.3.1 wrapper**

Download the official Gradle 9.3.1 binary distribution into ignored `.tools`, then run its `gradle.bat wrapper --gradle-version 9.3.1` from `software-prototype/device-android`. Verify `gradle-wrapper.properties` contains:

```properties
distributionUrl=https\://services.gradle.org/distributions/gradle-9.3.1-bin.zip
distributionSha256Sum=b266d5ff6b90eada6dc3b20cb090e3731302e553a27c5d3e4df1f0d76beaff06
```

Before committing, verify the generated wrapper JAR SHA-256 is
`b3a875ddc1f044746e1b1a55f645584505f4a10438c1afea9f15e92a7c42ec13`,
as published on Gradle's official checksum page. If either checksum differs,
stop rather than bypassing verification.

- [ ] **Step 8: Add the minimal activity and launch test**

Use a platform `Activity` and a black root view:

```kotlin
class MainActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        setContentView(View(this).apply { setBackgroundColor(Color.BLACK) })
    }
}
```

The instrumentation test must launch the declared activity:

```kotlin
@RunWith(AndroidJUnit4::class)
class AppLaunchTest {
    @Test fun mainActivityLaunches() {
        ActivityScenario.launch(MainActivity::class.java).use { scenario ->
            scenario.onActivity { assertFalse(it.isFinishing) }
        }
    }
}
```

- [ ] **Step 9: Run the first build checks**

Run:

```powershell
$env:JAVA_HOME='D:\Android\jbr'
$env:ANDROID_HOME="$env:LOCALAPPDATA\Android\Sdk"
& '.\software-prototype\device-android\gradlew.bat' -p '.\software-prototype\device-android' testDebugUnitTest lintDebug assembleDebug
```

Expected: `BUILD SUCCESSFUL`; debug APK exists under `app\build\outputs\apk\debug`.

- [ ] **Step 10: Commit the reproducible skeleton**

```powershell
git add .gitignore software-prototype/scripts/Check-AndroidToolchain.ps1 software-prototype/device-android
git commit -m "build: bootstrap Android acceptance app"
```

---

### Task 2: Acceptance Domain Model And JSON Report

**Files:**
- Create: `software-prototype/device-android/app/src/main/java/com/ai3dcompanion/acceptance/model/AcceptanceModels.kt`
- Create: `software-prototype/device-android/app/src/main/java/com/ai3dcompanion/acceptance/report/ReportJsonEncoder.kt`
- Create: `software-prototype/device-android/app/src/main/java/com/ai3dcompanion/acceptance/report/AcceptanceReportStore.kt`
- Test: `software-prototype/device-android/app/src/test/java/com/ai3dcompanion/acceptance/report/ReportJsonEncoderTest.kt`
- Test: `software-prototype/device-android/app/src/androidTest/java/com/ai3dcompanion/acceptance/report/AcceptanceReportStoreTest.kt`

**Interfaces:**
- Produces: `CheckStatus`, `AcceptanceCheck`, `AcceptanceReport`, `ReportJsonEncoder.encode(report)`, and `AcceptanceReportStore.write(report)`.
- Consumes: app-private Android file storage only; no external-storage permission.

- [ ] **Step 1: Write a failing report-contract unit test**

```kotlin
@Test fun reportUsesVersionedSchemaAndDoesNotLeakSecrets() {
    val report = AcceptanceReport(
        runId = "run-1", deviceId = "sample-1", supplier = "vendor",
        sampleId = "sample-1", boardModel = "RK3588", firmwareVersion = "fw-1",
        appVersion = "0.1.0", androidBuild = "12", startedAt = "2026-07-15T00:00:00Z",
        endedAt = null, checks = emptyList(), metrics = mapOf("fps_average" to 30.0),
        overallStatus = CheckStatus.NOT_RUN
    )
    val json = ReportJsonEncoder.encode(report)
    assertTrue(json.contains("\"schema_version\":\"hardware.acceptance.v1\""))
    assertFalse(json.contains("token", ignoreCase = true))
    assertFalse(json.contains("raw_audio", ignoreCase = true))
}
```

- [ ] **Step 2: Run the test and verify it fails**

Run: `gradlew.bat testDebugUnitTest --tests "*ReportJsonEncoderTest"`

Expected: compilation failure because the report types do not exist.

- [ ] **Step 3: Implement immutable report types and explicit JSON encoding**

Define exact statuses:

```kotlin
enum class CheckStatus(val wireValue: String) {
    PASS("pass"), FAILED("failed"), BLOCKED("blocked"), NOT_RUN("not_run")
}

data class AcceptanceCheck(
    val id: String,
    val status: CheckStatus,
    val expected: String,
    val observed: String,
    val errorCode: String? = null,
    val evidence: String = ""
)

data class SampleMetadata(
    val deviceId: String,
    val supplier: String,
    val sampleId: String,
    val boardModel: String,
    val firmwareVersion: String
)

data class AcceptanceReport(
    val runId: String,
    val deviceId: String,
    val supplier: String,
    val sampleId: String,
    val boardModel: String,
    val firmwareVersion: String,
    val appVersion: String,
    val androidBuild: String,
    val startedAt: String,
    val endedAt: String?,
    val checks: List<AcceptanceCheck>,
    val metrics: Map<String, Double>,
    val overallStatus: CheckStatus
)
```

Implement `ReportJsonEncoder` with an explicit JSON string escaper for quotes,
backslashes, control characters, and newlines. Do not reflect over arbitrary
objects and do not serialize unknown fields.

- [ ] **Step 4: Run the report unit tests**

Run: `gradlew.bat testDebugUnitTest --tests "*ReportJsonEncoderTest"`

Expected: PASS.

- [ ] **Step 5: Add app-private atomic report storage**

Write to a temporary file, flush it, and rename it into `filesDir/reports/<run_id>.json`:

```kotlin
class AcceptanceReportStore(private val root: File) {
    fun write(report: AcceptanceReport): File {
        val reports = File(root, "reports").apply { mkdirs() }
        val target = File(reports, "${report.runId}.json")
        val temp = File(reports, "${report.runId}.json.tmp")
        temp.writeText(ReportJsonEncoder.encode(report), Charsets.UTF_8)
        check(temp.renameTo(target)) { "report_atomic_rename_failed" }
        return target
    }
}
```

After a successful write, retain the newest 50 completed reports by timestamp
and delete only older completed report files. Never delete the report for an
active run.

- [ ] **Step 6: Add an instrumentation test for app-private storage**

Use `ApplicationProvider.getApplicationContext<Context>().filesDir`, write one report, assert the file stays below `filesDir`, and delete it in `finally`.

- [ ] **Step 7: Run local and instrumentation report tests**

Run: `gradlew.bat testDebugUnitTest connectedDebugAndroidTest`

Expected: report tests pass; no report is written to shared storage.

- [ ] **Step 8: Commit the report contract**

```powershell
git add software-prototype/device-android/app/src
git commit -m "feat: add hardware acceptance report contract"
```

---

### Task 3: Persisted Command Journal And Execution Safety

**Files:**
- Create: `software-prototype/device-android/app/src/main/java/com/ai3dcompanion/acceptance/command/DeviceCommand.kt`
- Create: `software-prototype/device-android/app/src/main/java/com/ai3dcompanion/acceptance/command/CommandJournal.kt`
- Create: `software-prototype/device-android/app/src/main/java/com/ai3dcompanion/acceptance/command/SharedPreferencesCommandJournal.kt`
- Create: `software-prototype/device-android/app/src/main/java/com/ai3dcompanion/acceptance/command/CommandExecutor.kt`
- Test: `software-prototype/device-android/app/src/test/java/com/ai3dcompanion/acceptance/command/CommandExecutorTest.kt`
- Test: `software-prototype/device-android/app/src/androidTest/java/com/ai3dcompanion/acceptance/command/SharedPreferencesCommandJournalTest.kt`

**Interfaces:**
- Produces: `DeviceCommand`, `JournalState`, `CommandJournal`, `ExecutionOutcome`, and `CommandExecutor.execute(command: DeviceCommand, nowEpochMs: Long): ExecutionOutcome`.
- Consumes: `avatar_state` and `audio_tts`; leaves unsupported types unexecuted and unacknowledged.

- [ ] **Step 1: Write failing state-machine tests**

Cover all three safety cases:

```kotlin
@Test fun succeededCommandIsNotExecutedTwice() { /* same ID returns ACK_ONLY */ }
@Test fun expiredCommandIsRejected() { /* expiresAt <= now returns EXPIRED */ }
@Test fun failedActionIsNotAcknowledged() { /* local failure returns shouldAck=false */ }
```

Use a fake action runner that counts invocations; assert duplicate execution count remains one.

- [ ] **Step 2: Run the command tests and verify failure**

Run: `gradlew.bat testDebugUnitTest --tests "*CommandExecutorTest"`

Expected: compilation failure for missing command classes.

- [ ] **Step 3: Implement the journal contract and executor**

Use these command payloads and states exactly:

```kotlin
sealed interface DevicePayload
data class AvatarStatePayload(
    val state: String,
    val emotion: String,
    val action: String,
    val asset: String? = null
) : DevicePayload
data class AudioTtsPayload(
    val text: String,
    val voice: String,
    val mode: String,
    val provider: String,
    val durationMs: Long? = null
) : DevicePayload
data class DeviceCommand(
    val commandId: String,
    val requestId: String,
    val deviceId: String,
    val type: String,
    val expiresAtEpochMs: Long,
    val payload: DevicePayload
)
enum class JournalState { RECEIVED, EXECUTING, SUCCEEDED, ACKNOWLEDGED, INDETERMINATE }
data class ExecutionOutcome(val success: Boolean, val shouldAck: Boolean, val code: String)
interface CommandJournal {
    fun state(commandId: String): JournalState?
    fun transition(commandId: String, expected: JournalState?, next: JournalState): Boolean
    fun prune(maxEntries: Int = 1000)
}
```

Reject unknown command fields, unknown payload fields, empty required strings,
and avatar values outside the backend allowlists before journal insertion.

The executor must perform `RECEIVED -> EXECUTING -> SUCCEEDED`; when it sees
`SUCCEEDED` after restart it returns `success=true`, `shouldAck=true`, code
`ack_only` without calling the local action again. A pre-existing `EXECUTING`
state becomes `INDETERMINATE` and is not silently replayed.

- [ ] **Step 4: Run the state-machine tests**

Run: `gradlew.bat testDebugUnitTest --tests "*CommandExecutorTest"`

Expected: PASS for duplicate, expiry, failure, and indeterminate cases.

- [ ] **Step 5: Implement and test SharedPreferences persistence**

Store only command ID, state, updated time, type, and payload digest. Do not
store complete TTS text in the journal. Add an instrumentation test that
constructs a second journal instance and sees the first instance's
`SUCCEEDED` state.

- [ ] **Step 6: Run all command tests**

Run: `gradlew.bat testDebugUnitTest connectedDebugAndroidTest`

Expected: PASS; a succeeded command survives journal reconstruction.

- [ ] **Step 7: Commit execution safety**

```powershell
git add software-prototype/device-android/app/src
git commit -m "feat: add durable device command execution"
```

---

### Task 4: Backend Client, Bounded Retry, And Foreground Device Agent

**Files:**
- Create: `software-prototype/device-android/app/src/main/java/com/ai3dcompanion/acceptance/network/BackendClient.kt`
- Create: `software-prototype/device-android/app/src/main/java/com/ai3dcompanion/acceptance/network/HttpBackendClient.kt`
- Create: `software-prototype/device-android/app/src/main/java/com/ai3dcompanion/acceptance/network/RetryPolicy.kt`
- Create: `software-prototype/device-android/app/src/main/java/com/ai3dcompanion/acceptance/config/AcceptanceConfigStore.kt`
- Create: `software-prototype/device-android/app/src/main/java/com/ai3dcompanion/acceptance/service/DeviceAgentService.kt`
- Modify: `software-prototype/device-android/app/src/main/AndroidManifest.xml`
- Modify: `software-prototype/device-android/app/src/debug/AndroidManifest.xml`
- Test: `software-prototype/device-android/app/src/test/java/com/ai3dcompanion/acceptance/network/RetryPolicyTest.kt`
- Test: `software-prototype/device-android/app/src/test/java/com/ai3dcompanion/acceptance/service/DeviceAgentLoopTest.kt`

**Interfaces:**
- Consumes: existing endpoints `GET /device/commands/pending`, `POST /device/commands/ack`, and `POST /device/events`.
- Produces: `BackendClient`, `RetryPolicy.delayMs(attempt: Int, jitterUnit: Double): Long`, and a foreground service with explicit start/stop actions.

- [ ] **Step 1: Write failing retry-policy tests**

```kotlin
@Test fun delayIsBoundedAtThirtySeconds() {
    assertEquals(30_000L, RetryPolicy().delayMs(attempt = 20, jitterUnit = 0.5))
}
@Test fun successResetsAttemptCounter() { /* fake loop observes 1s after reset */ }
```

- [ ] **Step 2: Run the tests and verify failure**

Run: `gradlew.bat testDebugUnitTest --tests "*RetryPolicyTest" --tests "*DeviceAgentLoopTest"`

Expected: compilation failure for missing network/service classes.

- [ ] **Step 3: Implement typed backend operations using platform HTTP**

Define:

```kotlin
interface BackendClient {
    fun pending(deviceId: String, limit: Int = 20): List<DeviceCommand>
    fun acknowledge(deviceId: String, commandIds: List<String>): Boolean
    fun postEvent(deviceId: String, type: String, detail: String): Boolean
    fun postCapabilities(deviceId: String, capabilities: List<String>): Boolean
}
```

`HttpBackendClient` must use `HttpURLConnection`, 5-second connect/read
timeouts, UTF-8 JSON, response-size limits, and `org.json` only on Android.
Reject non-object responses and redact authorization values from exception
messages.

- [ ] **Step 4: Implement configuration validation**

`AcceptanceConfigStore` accepts `https://` for all builds. Debug builds may
also accept `http://10.0.2.2`, loopback, or RFC1918 private addresses. Reject
userinfo, fragments, and public cleartext hosts.

- [ ] **Step 5: Implement the loop and notification**

The service loop must stop when requested, poll only when configured, call the
command executor, post an event, and acknowledge only outcomes with
`shouldAck=true`. Use one single-thread executor and an atomic stop flag; do
not create an unbounded thread per poll. On startup, post exactly
`["avatar_state", "audio_tts"]` through the backend's structured
`device.capabilities` event; do not claim `reminder_sync` support.

- [ ] **Step 6: Keep cleartext debug-only**

Set `android:usesCleartextTraffic="false"` in the main manifest and override it
to `true` only in `src/debug/AndroidManifest.xml`. Add `INTERNET`,
`FOREGROUND_SERVICE`, `FOREGROUND_SERVICE_DATA_SYNC`, and
`POST_NOTIFICATIONS` permissions and declare the foreground service. Request
notification permission only on API 33+; its denial must be reported rather
than hidden.

- [ ] **Step 7: Run unit, lint, and manifest checks**

Run: `gradlew.bat testDebugUnitTest lintDebug processDebugMainManifest`

Expected: retry and loop tests pass; merged debug manifest permits cleartext;
merged release manifest does not.

- [ ] **Step 8: Commit the device agent boundary**

```powershell
git add software-prototype/device-android/app
git commit -m "feat: add Android device agent service"
```

---

### Task 5: Full-Screen OpenGL Renderer And Frame Evidence

**Files:**
- Create: `software-prototype/device-android/app/src/main/java/com/ai3dcompanion/acceptance/render/FrameTimingAggregator.kt`
- Create: `software-prototype/device-android/app/src/main/java/com/ai3dcompanion/acceptance/render/DisplayTestRenderer.kt`
- Create: `software-prototype/device-android/app/src/main/java/com/ai3dcompanion/acceptance/render/DisplayTestView.kt`
- Modify: `software-prototype/device-android/app/src/main/java/com/ai3dcompanion/acceptance/MainActivity.kt`
- Test: `software-prototype/device-android/app/src/test/java/com/ai3dcompanion/acceptance/render/FrameTimingAggregatorTest.kt`
- Test: `software-prototype/device-android/app/src/androidTest/java/com/ai3dcompanion/acceptance/FullscreenRendererTest.kt`

**Interfaces:**
- Produces: `FrameTimingSnapshot`, `FrameTimingAggregator.record(frameTimeNanos: Long)`, and `DisplayTestView.setAvatarState(state: String)`.
- Consumes: allowed avatar states from the existing protocol.

- [ ] **Step 1: Write failing frame-metric tests**

```kotlin
@Test fun sixtyEvenFramesReportSixtyFps() { /* feed 16_666_667ns intervals */ }
@Test fun intervalsOverFiftyMillisecondsCountAsStalls() { /* assert stallCount */ }
@Test fun emptySamplesRemainNotRun() { /* no invented zero-FPS pass */ }
```

- [ ] **Step 2: Run the tests and verify failure**

Run: `gradlew.bat testDebugUnitTest --tests "*FrameTimingAggregatorTest"`

Expected: compilation failure for missing frame types.

- [ ] **Step 3: Implement bounded frame aggregation**

Keep count, duration, minimum, maximum, average, and stalls without retaining
every frame. Define a stall as an interval greater than 50 ms. Return no FPS
value until at least two timestamps exist.

- [ ] **Step 4: Implement the OpenGL ES 3.0 scene**

Use `GLSurfaceView`, request an ES 3 context, render a black background plus an
animated high-contrast geometric subject, and vary color/motion for each
allowed avatar state. Compile shaders once and fail visibly with
`display_shader_compile_failed` if compilation fails.

- [ ] **Step 5: Add stable immersive full-screen behavior**

Use `WindowInsetsController` on API 30+ to hide status/navigation bars and
restore immersive mode after focus changes. Keep a fixed render surface; no
operator label may resize it.

- [ ] **Step 6: Add the instrumentation checks**

Launch `MainActivity`, assert decor fits-system-windows is disabled, assert the
render view is present, then wait for a non-empty `FrameTimingSnapshot`. Do not
assert a physical pass threshold on the emulator.

- [ ] **Step 7: Run renderer verification**

Run: `gradlew.bat testDebugUnitTest connectedDebugAndroidTest lintDebug`

Expected: frame math passes; renderer launches and produces samples.

- [ ] **Step 8: Commit display evidence**

```powershell
git add software-prototype/device-android/app/src
git commit -m "feat: add full-screen display acceptance renderer"
```

---

### Task 6: System Metrics, Thermal Stop, And Stability Evaluation

**Files:**
- Create: `software-prototype/device-android/app/src/main/java/com/ai3dcompanion/acceptance/metrics/SystemMetricsCollector.kt`
- Create: `software-prototype/device-android/app/src/main/java/com/ai3dcompanion/acceptance/metrics/ThermalMonitor.kt`
- Create: `software-prototype/device-android/app/src/main/java/com/ai3dcompanion/acceptance/metrics/StabilityEvaluator.kt`
- Test: `software-prototype/device-android/app/src/test/java/com/ai3dcompanion/acceptance/metrics/StabilityEvaluatorTest.kt`
- Test: `software-prototype/device-android/app/src/androidTest/java/com/ai3dcompanion/acceptance/metrics/SystemMetricsCollectorTest.kt`

**Interfaces:**
- Produces: `SystemMetricsSnapshot`, `ThermalDecision`, and `StabilityEvaluator.evaluate(baseline, end, thermalHistory)`.
- Consumes: Android `ActivityManager`, `StatFs`, `Build`, `Display.Mode`, and `PowerManager` public APIs.

- [ ] **Step 1: Write failing stability tests**

Cover: end memory at exactly 120 percent passes, above 120 percent fails,
`SEVERE` thermal status fails and requests stress stop, and missing physical
metrics produces `NOT_RUN` rather than pass.

- [ ] **Step 2: Run tests and verify failure**

Run: `gradlew.bat testDebugUnitTest --tests "*StabilityEvaluatorTest"`

Expected: compilation failure for missing metrics classes.

- [ ] **Step 3: Implement portable metrics only**

Collect board/product/manufacturer, SDK/release/build fingerprint, total and
available memory, app PSS, process CPU time from
`android.os.Process.getElapsedCpuTime()`, storage total/free, display mode, app
version, and thermal status. Catch permission/API failures and emit explicit
unavailable fields; never substitute zero.

- [ ] **Step 4: Implement thermal workload stop**

Map `PowerManager.THERMAL_STATUS_SEVERE` and higher to
`ThermalDecision(stopStress=true, status=FAILED, code="thermal_severe")`.
The coordinator must preserve the partial report before stopping load.

- [ ] **Step 5: Run local and instrumentation metrics tests**

Run: `gradlew.bat testDebugUnitTest connectedDebugAndroidTest`

Expected: evaluator passes boundary tests; emulator collector returns real
identity/memory values while physical thermal acceptance remains not run.

- [ ] **Step 6: Commit metrics and thermal safety**

```powershell
git add software-prototype/device-android/app/src
git commit -m "feat: add acceptance metrics and thermal guard"
```

---

### Task 7: Microphone And Stereo Speaker Tests

**Files:**
- Create: `software-prototype/device-android/app/src/main/java/com/ai3dcompanion/acceptance/audio/AudioSignalAnalyzer.kt`
- Create: `software-prototype/device-android/app/src/main/java/com/ai3dcompanion/acceptance/audio/AudioTestController.kt`
- Create: `software-prototype/device-android/app/src/main/java/com/ai3dcompanion/acceptance/audio/AndroidAudioTestController.kt`
- Modify: `software-prototype/device-android/app/src/main/AndroidManifest.xml`
- Test: `software-prototype/device-android/app/src/test/java/com/ai3dcompanion/acceptance/audio/AudioSignalAnalyzerTest.kt`
- Test: `software-prototype/device-android/app/src/androidTest/java/com/ai3dcompanion/acceptance/audio/AudioLifecycleTest.kt`

**Interfaces:**
- Produces: `AudioAnalysis`, `AudioTestResult`, `SpeakerChannel`, `captureFor(durationMs: Long): AudioTestResult`, `playChannel(channel: SpeakerChannel, durationMs: Long): AudioTestResult`, and `deleteTemporaryAudio(): Boolean`.
- Consumes: Android `AudioRecord`, `AudioTrack`, `AcousticEchoCanceler`, and `NoiseSuppressor`.

- [ ] **Step 1: Write failing pure PCM analysis tests**

Use generated signed 16-bit PCM to verify silence, normal signal, and clipped
signal. Assert the analyzer reports RMS, peak, non-zero sample count, and
clipped-sample ratio without retaining PCM.

Define channels as:

```kotlin
enum class SpeakerChannel { LEFT, RIGHT }
```

- [ ] **Step 2: Run tests and verify failure**

Run: `gradlew.bat testDebugUnitTest --tests "*AudioSignalAnalyzerTest"`

Expected: compilation failure for missing analyzer.

- [ ] **Step 3: Implement bounded microphone capture**

Use 16 kHz, mono, PCM 16-bit; reject unsupported configurations; cap explicit
capture at 10 seconds; stop/release in `finally`; write a temporary file only
when the operator explicitly requests playback; delete it after playback or
cancellation.

- [ ] **Step 4: Implement safe stereo test tones**

Generate a bounded-amplitude 440 Hz sine wave, route left then right using
stereo PCM, cap each channel test at three seconds, and always release
`AudioTrack`. The application must not override the user's system volume.

- [ ] **Step 5: Report AEC and NS support without claiming effectiveness**

Record `isAvailable()` and whether an effect instance can be enabled for the
active capture session. Do not mark acoustic quality as passed until a physical
listening test is reviewed.

- [ ] **Step 6: Add permission and lifecycle instrumentation tests**

Declare `RECORD_AUDIO`. On the emulator, grant permission through test
automation, start and cancel capture, then assert no temporary audio file
remains. Mark absent emulator input as `NOT_RUN`, not pass.

- [ ] **Step 7: Run audio tests and lint**

Run: `gradlew.bat testDebugUnitTest connectedDebugAndroidTest lintDebug`

Expected: signal analysis passes; lifecycle cleanup passes; no retained audio.

- [ ] **Step 8: Commit audio acceptance**

```powershell
git add software-prototype/device-android/app
git commit -m "feat: add microphone and speaker acceptance tests"
```

---

### Task 8: Wi-Fi And Bluetooth Low Energy Checks

**Files:**
- Create: `software-prototype/device-android/app/src/main/java/com/ai3dcompanion/acceptance/connectivity/ConnectivityChecker.kt`
- Create: `software-prototype/device-android/app/src/main/java/com/ai3dcompanion/acceptance/connectivity/ReconnectTracker.kt`
- Modify: `software-prototype/device-android/app/src/main/AndroidManifest.xml`
- Test: `software-prototype/device-android/app/src/test/java/com/ai3dcompanion/acceptance/connectivity/ReconnectTrackerTest.kt`
- Test: `software-prototype/device-android/app/src/androidTest/java/com/ai3dcompanion/acceptance/connectivity/ConnectivityCheckerTest.kt`

**Interfaces:**
- Produces: `ConnectivitySnapshot`, `ReconnectTracker.networkAvailable(atEpochMs: Long)`, and `ReconnectTracker.backendConnected(atEpochMs: Long)`.
- Consumes: Android `ConnectivityManager`, `BluetoothManager`, and runtime BLE permissions.

- [ ] **Step 1: Write failing reconnect tests**

Test a backend reconnect at exactly 60 seconds as pass, 60,001 ms as failed,
and a run without an intentional interruption as `NOT_RUN`.

- [ ] **Step 2: Run tests and verify failure**

Run: `gradlew.bat testDebugUnitTest --tests "*ReconnectTrackerTest"`

Expected: compilation failure for missing tracker.

- [ ] **Step 3: Implement network-state collection**

Record active transport, validated internet capability, local backend
reachability, interruption start, and reconnect time. Do not log SSID, BSSID,
or nearby network identifiers in the report.

- [ ] **Step 4: Implement BLE capability checks**

Declare `BLUETOOTH_SCAN` with `neverForLocation`, `BLUETOOTH_ADVERTISE`, and
`BLUETOOTH_CONNECT` for API 31+. Declare `BLUETOOTH`, `BLUETOOTH_ADMIN`, and
`ACCESS_FINE_LOCATION` with `android:maxSdkVersion="30"` for Android 11
compatibility. Perform a bounded five-second scan or advertising start/stop and
discard device names, addresses, and payloads.

- [ ] **Step 5: Add instrumentation checks**

Assert adapter availability and permission-state reporting. Emulator BLE
absence must produce `NOT_RUN` or `BLOCKED`; only the RK3588 sample can pass
the radio operation.

- [ ] **Step 6: Run connectivity tests**

Run: `gradlew.bat testDebugUnitTest connectedDebugAndroidTest lintDebug`

Expected: reconnect boundaries pass; no nearby-device identifier is retained.

- [ ] **Step 7: Commit connectivity acceptance**

```powershell
git add software-prototype/device-android/app
git commit -m "feat: add Wi-Fi and BLE acceptance checks"
```

---

### Task 9: Boot Autostart, Run Coordinator, And Operator Flow

**Files:**
- Create: `software-prototype/device-android/app/src/main/java/com/ai3dcompanion/acceptance/boot/BootReceiver.kt`
- Create: `software-prototype/device-android/app/src/main/java/com/ai3dcompanion/acceptance/coordinator/AcceptanceRunCoordinator.kt`
- Create: `software-prototype/device-android/app/src/main/java/com/ai3dcompanion/acceptance/coordinator/AcceptanceState.kt`
- Create: `software-prototype/device-android/app/src/main/java/com/ai3dcompanion/acceptance/AcceptanceApplication.kt`
- Create: `software-prototype/device-android/app/src/main/java/com/ai3dcompanion/acceptance/report/CrashRecordStore.kt`
- Create: `software-prototype/device-android/app/src/main/java/com/ai3dcompanion/acceptance/report/DiagnosticsSnapshotStore.kt`
- Modify: `software-prototype/device-android/app/src/main/java/com/ai3dcompanion/acceptance/MainActivity.kt`
- Modify: `software-prototype/device-android/app/src/main/AndroidManifest.xml`
- Test: `software-prototype/device-android/app/src/test/java/com/ai3dcompanion/acceptance/coordinator/AcceptanceRunCoordinatorTest.kt`
- Test: `software-prototype/device-android/app/src/androidTest/java/com/ai3dcompanion/acceptance/boot/BootReceiverTest.kt`

**Interfaces:**
- Produces: `AcceptanceRunCoordinator.startFastRun(metadata: SampleMetadata): String`, `startStabilityRun(metadata: SampleMetadata, durationMs: Long): String`, `cancel(reason: String): Boolean`, one final report per run, and `files/diagnostics/latest.json` for debug-only ADB smoke inspection.
- Consumes: renderer, metrics, audio, connectivity, report store, and device service from earlier tasks.

- [ ] **Step 1: Write failing coordinator tests**

Use fakes to verify: missing microphone permission becomes `BLOCKED`, thermal
`SEVERE` stops stress and writes a partial report, cancellation deletes
temporary audio, and an emulator-only run cannot produce an overall physical
pass.

- [ ] **Step 2: Run tests and verify failure**

Run: `gradlew.bat testDebugUnitTest --tests "*AcceptanceRunCoordinatorTest"`

Expected: compilation failure for missing coordinator.

- [ ] **Step 3: Implement explicit run phases**

Use:

```kotlin
enum class RunPhase { IDLE, PRECHECK, DISPLAY, AUDIO, CONNECTIVITY, STABILITY, FINALIZING, COMPLETE, STOPPED }
```

Only one run may be active. Fast acceptance runs bounded component checks;
its display phase lasts 30 minutes. Stability mode cycles display/audio for an
operator-selected duration, with eight hours as the formal initial value, while
sampling metrics from a ten-minute warm-up baseline. Every stop path must
finalize a report.

- [ ] **Step 4: Add engineering operator controls without resizing the render surface**

Keep the default screen as the full render scene. A deliberate five-second
long press opens a compact diagnostic overlay for start, stop, config, and
report export. Export uses Android `ACTION_CREATE_DOCUMENT` and copies only the
explicitly selected JSON report after the operator chooses a destination.
Closing the overlay restores the unchanged render surface.

- [ ] **Step 5: Implement boot startup evidence**

Declare `RECEIVE_BOOT_COMPLETED`. `BootReceiver` records receipt time, starts
the foreground agent, and requests the main activity using
`FLAG_ACTIVITY_NEW_TASK`. The formal sample check compares boot completion to
the first rendered frame and fails after 45 seconds. Emulator background-start
restrictions are recorded and cannot be waived as a physical pass.

- [ ] **Step 6: Add receiver and coordinator tests**

Verify the receiver handles only the completed-boot action and the coordinator
always writes a final or partial report. Do not claim the emulator proves
vendor-firmware autostart.

`DiagnosticsSnapshotStore` must atomically write a bounded
`android.acceptance.diagnostics.v1` object containing package version, current
run phase, first-frame time, latest frame summary, service state, and last
error code. It must not include backend authorization, complete command
payloads, audio samples, or dialogue text. This file exists only in debug
builds and is read during smoke testing with:

```powershell
adb shell run-as com.ai3dcompanion.acceptance cat files/diagnostics/latest.json
```

`AcceptanceApplication` installs an uncaught-exception recorder before
delegating to Android's previous handler. `CrashRecordStore` records only UTC
time, exception class, and the top ten class/method/file/line frames; it omits
the exception message and local-variable values so URLs, tokens, or dialogue
cannot leak. Retain at most ten crash records and import them into the next
acceptance report.

Wire command actions explicitly: `avatar_state` changes
`DisplayTestView.setAvatarState`; an `audio_tts` command with `mode="mock"`
plays the bounded acceptance tone and is acknowledged after playback finishes.
Modes `url` and `base64` remain unclaimed in this APK until a separately tested
audio-content downloader/decoder exists.

- [ ] **Step 7: Run coordinator verification**

Run: `gradlew.bat testDebugUnitTest connectedDebugAndroidTest lintDebug`

Expected: coordinator safety cases pass; app launch and receiver wiring pass.

- [ ] **Step 8: Commit the complete operator flow**

```powershell
git add software-prototype/device-android/app
git commit -m "feat: add hardware acceptance run coordinator"
```

---

### Task 10: Backend Protocol Smoke, Operator Script, And Documentation

**Files:**
- Create: `software-prototype/scripts/Run-AndroidAcceptanceSmoke.ps1`
- Create: `software-prototype/docs/HARDWARE_ACCEPTANCE.md`
- Modify: `software-prototype/README.md`
- Modify: `software-prototype/SOFTWARE_TEST_PLAN.md`
- Test: `software-prototype/backend/tests/test_android_acceptance_files.py`

**Interfaces:**
- Consumes: Python backend at `127.0.0.1:8787`, Android emulator alias `10.0.2.2`, ADB, and the debug APK.
- Produces: one-command emulator smoke output and documented physical-sample procedure.

- [ ] **Step 1: Write a failing repository-contract test**

Add a Python test that asserts the Android manifest, Gradle wrapper, smoke
script, hardware acceptance doc, and debug APK build command are documented.
Also assert README states simulator results cannot pass physical acceptance.

- [ ] **Step 2: Run the repository test and verify failure**

Run: `pymanager exec -3.12 -m unittest software-prototype.backend.tests.test_android_acceptance_files -v`

Expected: FAIL because the script and operator document do not exist.

- [ ] **Step 3: Implement the bounded smoke script**

The script must:

```text
1. Run Check-AndroidToolchain.ps1 and stop on exit 2.
2. Build the debug APK.
3. Require exactly one online emulator/device or an explicit -Serial.
4. Install with adb install -r.
5. Start MainActivity and wait at most 30 seconds.
6. Read `files/diagnostics/latest.json` through debug `run-as` and verify a non-empty render timing diagnostic.
7. Print structured android.acceptance.smoke.v1 JSON.
8. Never classify the emulator result as physical acceptance.
```

Use PowerShell process APIs with explicit timeouts; no unbounded polling loop.

- [ ] **Step 4: Document emulator and RK3588 procedures**

`HARDWARE_ACCEPTANCE.md` must include exact ADB install/start commands, backend
URL configuration, fast-run setup, eight-hour run, 72-hour gate, report pull,
human display/audio review, failure interpretation, and the rule that automatic
pass is not a procurement decision.

- [ ] **Step 5: Run protocol and repository regression tests**

Run:

```powershell
pymanager exec -3.12 -m unittest discover -s software-prototype/backend/tests -v
```

Expected: all existing and new Python tests pass.

- [ ] **Step 6: Run the Android emulator smoke**

Start `RK3588_Acceptance_API31`, wait for `sys.boot_completed=1`, start the
existing backend, then run:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "software-prototype\scripts\Run-AndroidAcceptanceSmoke.ps1"
```

Expected: schema `android.acceptance.smoke.v1`, `ok=true`,
`physical_acceptance=false`.

- [ ] **Step 7: Commit scripts and operator documentation**

```powershell
git add software-prototype/scripts/Run-AndroidAcceptanceSmoke.ps1 software-prototype/docs/HARDWARE_ACCEPTANCE.md software-prototype/README.md software-prototype/SOFTWARE_TEST_PLAN.md software-prototype/backend/tests/test_android_acceptance_files.py
git commit -m "docs: add RK3588 hardware acceptance workflow"
```

---

### Task 11: Full Verification And Engineering APK Handoff

**Files:**
- Modify only if verification exposes a scoped defect in files created by Tasks 1-10.
- Generate, do not commit: `software-prototype/device-android/app/build/outputs/apk/debug/app-debug.apk`
- Generate, do not commit: emulator smoke JSON and test reports under ignored build/runtime directories.

**Interfaces:**
- Consumes: every deliverable in Tasks 1-10.
- Produces: a verified engineering APK and a precise list of physical checks that remain unverified until sample arrival.

- [ ] **Step 1: Run Android unit tests from a clean build**

```powershell
& '.\software-prototype\device-android\gradlew.bat' -p '.\software-prototype\device-android' clean testDebugUnitTest
```

Expected: `BUILD SUCCESSFUL` and zero failed tests.

- [ ] **Step 2: Run lint and assemble both build types**

```powershell
& '.\software-prototype\device-android\gradlew.bat' -p '.\software-prototype\device-android' lintDebug lintRelease assembleDebug assembleRelease
```

Expected: `BUILD SUCCESSFUL`; release manifest denies cleartext traffic.

- [ ] **Step 3: Run Android 12 instrumentation tests**

```powershell
& '.\software-prototype\device-android\gradlew.bat' -p '.\software-prototype\device-android' connectedDebugAndroidTest
```

Expected: zero failed instrumentation tests on `RK3588_Acceptance_API31`.

- [ ] **Step 4: Run all Python regressions**

```powershell
pymanager exec -3.12 -m unittest discover -s software-prototype/backend/tests -v
```

Expected: zero failures and zero errors.

- [ ] **Step 5: Run the end-to-end emulator smoke**

Run `Run-AndroidAcceptanceSmoke.ps1` against the Android 12 AVD and archive the
structured output outside Git. Expected: `ok=true` and
`physical_acceptance=false`.

- [ ] **Step 6: Verify privacy and secret boundaries mechanically**

Search tracked files and generated reports for `api_key`, `token`,
`Authorization`, `raw_audio`, and full test utterances. Any legitimate config
field name must have no value; generated reports must contain none of these
fields.

- [ ] **Step 7: Record remaining physical verification truthfully**

Report these as not yet verified until the RK3588 sample is present: holographic
image quality, native physical resolution/refresh, microphone input quality,
speaker channels and distortion, BLE radio operation, thermal behavior,
power-cycle autostart, eight-hour stability, and 72-hour endurance.

- [ ] **Step 8: Commit only scoped verification fixes**

If verification required code changes, rerun the affected checks and commit
them with a narrow `fix:` message. If no source changes were required, do not
create an empty commit.

## Source Notes

- Android Studio Quail 1 supports AGP 7.1 through 9.2: https://developer.android.com/build/releases/about-agp
- AGP 9.1.1 requires Gradle 9.3.1 and supports API 37 and lower: https://developer.android.com/build/releases/agp-9-1-0-release-notes
- AGP 9 enables built-in Kotlin by default: https://developer.android.com/build/migrate-to-built-in-kotlin
- Android 16/API 36 is stable: https://developer.android.com/tools/releases/platforms
- Current stable AndroidX Test versions: https://developer.android.com/jetpack/androidx/releases/test
- Official command-line-tools package and checksum: https://developer.android.com/studio
