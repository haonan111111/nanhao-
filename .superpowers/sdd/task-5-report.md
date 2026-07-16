# Task 5 Report: Full-Screen Display Acceptance Renderer

## Result

Task 5 is implemented in the isolated checkout. The Android acceptance app now
uses a stable match-parent OpenGL ES 3.0 surface, renders a continuously animated
high-contrast geometric subject on black, exposes bounded frame-timing evidence,
and maintains API 30+ immersive mode across focus and lifecycle changes.

The Task 4 `POST_NOTIFICATIONS` request and status flow remains in
`MainActivity`; Task 5 only replaced the placeholder view and added renderer
lifecycle/full-screen integration.

## TDD Evidence

### Frame Aggregation RED

`FrameTimingAggregatorTest` was created before the production frame types. The
first focused run was:

```powershell
.\gradlew.bat testDebugUnitTest --tests "*FrameTimingAggregatorTest" --no-daemon --console=plain --stacktrace --max-workers=4
```

Result: failed at `compileDebugUnitTestKotlin` because
`FrameTimingAggregator` and `FrameTimingSnapshot` were unresolved. This was the
expected missing-production-code RED.

The minimum constant-memory, synchronized implementation was then added. The
same focused command passed 5/5 tests covering even 60 FPS timestamps, strict
stall threshold behavior, empty/one-sample not-run values, ignored duplicate
and backward timestamps, and concurrent record/snapshot access.

### Renderer RED

`FullscreenRendererTest` was created before the renderer/view and activity
accessors. The instrumentation compile/run command was:

```powershell
.\gradlew.bat connectedDebugAndroidTest '-Pandroid.testInstrumentationRunnerArguments.class=com.ai3dcompanion.acceptance.FullscreenRendererTest' --no-daemon --console=plain --stacktrace --max-workers=4
```

Result: failed to compile because `DisplayTestView`, its stable ID, and the
`MainActivity` renderer accessors did not exist. This was the expected renderer
RED.

### Renderer GREEN And Debugging Evidence

After the minimum renderer integration, the focused instrumentation tests found
three real defects that were corrected without weakening assertions:

- Applying insets before `setContentView` caused an API 31 launch NPE. Immersive
  mode is now applied after content attachment and reapplied from resume/focus.
- GLSL source initially placed a newline before `#version`, producing fixed
  `display_shader_compile_failed` evidence. The source now starts with
  `#version` as its first bytes; normal-path evidence is asserted to remain null.
- The first `PixelCopy` could return `ERROR_SOURCE_NO_DATA`. The test now uses a
  bounded five-second conditional retry and still requires both black and
  non-black pixel samples.

An installed-APK screenshot then exposed a composition issue: a regular black
view background obscured the `SurfaceView` layer even though direct `PixelCopy`
proved the GL buffer was nonblank. Removing that background made the GL surface
visible in the composed screen. The GL renderer itself continues to clear every
normal frame to black.

The focused renderer command then passed 2/2 tests.

## Implementation

- `FrameTimingAggregator` receives monotonic frame timestamps and retains only
  the previous timestamp plus aggregate counters and totals.
- `record` and `snapshot` are synchronized because the GL thread records while
  UI/test threads read.
- `FrameTimingSnapshot` exposes timestamp/sample count, interval count, nullable
  total/minimum/maximum/average interval, nullable FPS, and stall count.
- Fewer than two accepted timestamps returns null interval/FPS values rather
  than inventing a zero result.
- FPS is `(intervalCount * 1e9) / totalDurationNanos`; stalls are intervals
  strictly greater than `50_000_000` ns.
- Duplicate and backward timestamps are ignored without changing the accepted
  timestamp, counts, duration, extrema, FPS, or stall count.
- `DisplayTestView` requests an OpenGL ES 3 context, preserves its EGL context,
  renders continuously, fills its parent, and has stable ID `0x00A13D05`.
- `DisplayTestRenderer` compiles and links shaders and uploads geometry once in
  `onSurfaceCreated`; normal frames use `System.nanoTime()` for evidence.
- The scene is a black clear plus an animated high-contrast hexagonal subject.
  Each exact allowed state changes color and motion: `idle`, `listening`,
  `thinking`, `speaking`, `sleeping`, `offline`, `error`.
- Any other state throws `display_avatar_state_invalid`; the fixed error contains
  no rejected state or other payload.
- Shader compile/link/setup failure is caught, persists only fixed
  `display_shader_compile_failed` evidence, and clears subsequent frames to a
  visible solid error color. Raw GLSL and driver output are never persisted.
- `MainActivity` calls `Window.setDecorFitsSystemWindows(false)`, hides status
  and navigation bars with transient swipe behavior, and reapplies immersive
  mode on focus/resume.
- `MainActivity` forwards pause/resume to `GLSurfaceView` and retains all Task 4
  notification permission request/callback/status behavior.

## Changed Files

- `software-prototype/device-android/app/src/main/java/com/ai3dcompanion/acceptance/MainActivity.kt`
- `software-prototype/device-android/app/src/main/java/com/ai3dcompanion/acceptance/render/FrameTimingAggregator.kt`
- `software-prototype/device-android/app/src/main/java/com/ai3dcompanion/acceptance/render/DisplayTestRenderer.kt`
- `software-prototype/device-android/app/src/main/java/com/ai3dcompanion/acceptance/render/DisplayTestView.kt`
- `software-prototype/device-android/app/src/test/java/com/ai3dcompanion/acceptance/render/FrameTimingAggregatorTest.kt`
- `software-prototype/device-android/app/src/androidTest/java/com/ai3dcompanion/acceptance/FullscreenRendererTest.kt`
- `.superpowers/sdd/task-5-report.md`

No dependency, manifest, resource, Task 1-3 production file, or Task 4 service,
network, configuration, journal, or notification contract was changed.

## Final Verification

All Gradle commands used `JAVA_HOME=D:\Android\jbr`,
`ANDROID_HOME=C:\Users\Administrator\AppData\Local\Android\Sdk`, and
`ANDROID_SDK_ROOT` equal to `ANDROID_HOME`.

```powershell
.\gradlew.bat testDebugUnitTest --tests "*FrameTimingAggregatorTest" --no-daemon --console=plain --stacktrace --max-workers=4
```

Result: `BUILD SUCCESSFUL`; 5 tests passed.

```powershell
.\gradlew.bat testDebugUnitTest --no-daemon --console=plain --stacktrace --max-workers=4
```

Result: `BUILD SUCCESSFUL`; 7 suites, 39 tests, 0 failures, 0 errors, 0 skipped.

```powershell
.\gradlew.bat connectedDebugAndroidTest --no-daemon --console=plain --stacktrace --max-workers=4
```

Result: connected result exit code `0` on `emulator-5554`, Android API 31; 29
tests, 0 failures, 0 errors, 0 skipped. This includes 2/2
`FullscreenRendererTest` tests. The generated XML reports 14.728 seconds.

```powershell
.\gradlew.bat lintDebug --no-daemon --console=plain --stacktrace --max-workers=4
```

Result: `BUILD SUCCESSFUL`; 0 errors and 2 warnings. The warnings are the
existing Gradle-version update notice and missing application icon.

```powershell
.\gradlew.bat assembleDebug --no-daemon --console=plain --stacktrace --max-workers=4
```

Result: `BUILD SUCCESSFUL`. The final APK is 2,645,985 bytes with SHA-256
`74E658B247E54E24A342DF3239F4F2831B6B8CC9F36F82FFFE7A8E46F28CBB2A`.

The final APK was installed with `adb install -r` and cold-launched on the API
31 emulator with `am start -W`. Launch status was `ok`, cold launch total time
was 395 ms, and wait time was 398 ms.

After two seconds, `adb screencap` captured a temporary screenshot outside the
tracked checkout. The `1080 x 2280` image was sampled every four pixels:

- 153,900 total samples.
- 144,708 black samples.
- 9,192 non-black samples (5.973%).
- 9,192 bright samples with at least one RGB channel greater than or equal to 128.
- 2 quantized four-bit RGB colors, matching a black background and bright subject.

Visual inspection confirmed the composed screenshot shows the cyan geometric
subject on black. This is nonblank software-rendering evidence only.

`git diff --check` reports no whitespace errors; Git emits only the repository's
line-ending conversion notices for affected tracked files.

## Self-review

- Re-read `task-5-brief.md` and checked every supplied resolved decision against
  the implementation and tests.
- Confirmed frame timestamps, not precomputed durations, cross the aggregator
  boundary and no per-frame collection grows in memory.
- Confirmed every aggregate field is read from one synchronized snapshot and
  invalid timestamps cannot move the baseline backward.
- Confirmed all seven and only seven protocol states are accepted.
- Confirmed shader source and driver output never enter persistent evidence or
  exception messages exposed by the renderer.
- Confirmed shader compilation/linking is outside `onDrawFrame` and normal
  drawing reuses the program, vertex array, and vertex buffer.
- Confirmed the surface remains match-parent and continuous, with no label or
  dynamic view hierarchy capable of resizing it.
- Confirmed the instrumentation suite waits conditionally for frame evidence and
  does not assert emulator FPS or a physical acceptance threshold.
- Compared the `MainActivity` diff and confirmed Task 4 notification methods,
  request code, permission request, callback, and status writes are preserved.
- Confirmed no unrelated files or new dependencies were introduced.

## Concerns And Unverified Items

- Physical RK3588 display behavior, physical FPS, panel timing, and hardware
  acceptance are unverified. Emulator results are software evidence only and do
  not satisfy physical display acceptance.
- The fixed shader failure fallback is implemented and the normal shader path is
  exercised on API 31. No production-only shader injection hook was added solely
  to force a compile failure in instrumentation.
- The direct API 30+ `Window.setDecorFitsSystemWindows` call is deprecated by the
  latest compile SDK but is intentionally used because `WindowCompat` is not
  available and the task explicitly requires the platform API.
- Some Gradle runs could not create the Kotlin daemon marker under the user-local
  Kotlin directory and automatically used the compiler fallback. All requested
  builds and tests still completed successfully; no project configuration was
  changed for this machine-level condition.
- Lint retains two non-blocking pre-existing warnings: Gradle update availability
  and the missing application icon.
