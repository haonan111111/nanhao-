# RK3588 Hardware Acceptance App Design

## Status

- Date: 2026-07-15
- Scope: engineering-sample acceptance only
- Target hardware: supplier-integrated RK3588, 8 GB RAM, 128 GB eMMC, Android 12
- Display assumption: a normal full-screen Android application is rendered directly as the holographic image without a vendor SDK or player
- Supplier access assumption: ADB installation, third-party APK execution, boot autostart, and full-screen operation are allowed

## Goal

Build a native Kotlin Android acceptance application that gives repeatable,
reviewable evidence about whether the supplier's integrated RK3588 sample can
support the product. The application validates display, audio, connectivity,
device-command execution, recovery, and sustained operation before Unity or
final character assets are introduced.

The acceptance application is an internal engineering tool. It uses the
application ID `com.ai3dcompanion.acceptance` and is not the production device
application.

## Non-Goals

- Final Unity character rendering or production art assets
- The production phone setup and control application
- Production OTA, account, payment, or entitlement systems
- Vendor cloud or vendor media-player integration
- Local large-language-model inference
- Production firmware hardening or final manufacturing certification

## Architecture

### Android Components

1. `BootReceiver`
   - Receives the completed-boot event.
   - Requests startup of the acceptance experience through the supported Android and vendor firmware path.
   - Records a blocked result when firmware policy prevents unattended startup.

2. `DeviceAgentService`
   - Runs as a visible foreground service during an active acceptance run.
   - Polls the existing backend for commands over the isolated test network.
   - Applies bounded reconnect backoff with jitter and a maximum 30-second delay.
   - Publishes device capabilities and execution events.

3. `DisplayTestRenderer`
   - Uses OpenGL ES to render a continuous animated test scene.
   - Records the actual display mode, frame intervals, average FPS, and frame stalls.
   - Provides visible states for `idle`, `listening`, `thinking`, `speaking`, `sleeping`, `offline`, and `error`.

4. `AudioTestController`
   - Uses Android audio APIs for microphone level detection and explicit short recording/playback tests.
   - Exercises left and right speaker channels independently.
   - Reports platform availability of acoustic echo cancellation and noise suppression.
   - Deletes temporary test audio when the test finishes or is cancelled.

5. `ConnectivityChecker`
   - Reports Wi-Fi and Bluetooth adapter state.
   - Verifies backend reachability and Wi-Fi disconnect/reconnect behavior.
   - Verifies that the device can perform the required BLE scan or advertising operation with the granted permissions.

6. `SystemMetricsCollector`
   - Records device identity, Android build, memory, storage, process CPU, Android thermal state, application crashes, and render timing.
   - Does not claim generic GPU utilization because Android does not expose a reliable public cross-device GPU-load API.
   - Uses render FPS and frame-stall evidence as the portable graphics-performance measurement.

7. `CommandExecutor`
   - Executes validated `avatar_state` and `audio_tts` commands from the existing protocol.
   - Preserves command IDs and acknowledges only successful local actions.
   - Records unsupported or invalid commands without attempting execution.

8. `AcceptanceReportStore`
   - Writes app-private, structured JSON reports using schema `hardware.acceptance.v1`.
   - Supports explicit engineering export without placing secrets or raw audio in the report.
   - Keeps bounded report and diagnostic-log retention.

### Test Data Flow

```text
Existing backend on the engineering PC
  -> Wi-Fi device-command polling
  -> RK3588 DeviceAgentService
  -> display/audio command execution
  -> command acknowledgement and device event
  -> local hardware.acceptance.v1 JSON report
```

The current development backend is used only on an isolated engineering
network. It must not be exposed directly to the public internet. Production
authentication and transport security are separate release requirements.

## Command Reliability

Each received command is persisted through these states:

```text
received -> executing -> succeeded -> acknowledged
```

- A command is acknowledged only after its local action succeeds.
- A succeeded command whose acknowledgement failed is acknowledged after restart without replaying the local action.
- An executing command interrupted by process death is reported as indeterminate and is not silently treated as successful.
- Device-side TTL validation rejects expired commands even if a backend error delivered one.
- Recently completed command IDs are retained in a bounded journal to prevent duplicate audio or animation execution.
- Network retries are bounded and use increasing delays with jitter, capped at 30 seconds.

## Acceptance Report

Each run contains:

- `schema_version`, fixed to `hardware.acceptance.v1`
- `run_id`, device ID, supplier, sample ID, board model, and firmware version
- APK version, Android build, start time, and end time using timezone-aware timestamps
- A list of checks with `pass`, `failed`, `blocked`, or `not_run` status
- Expected value, observed value, error code, and concise evidence for every check
- Summary metrics for FPS, frame stalls, memory, thermal state, reconnects, and command execution
- An overall automatic result that remains separate from the human procurement decision

The report must not contain API keys, authorization tokens, complete dialogue
history, or raw microphone recordings.

## Acceptance Criteria

### Fast Acceptance

1. Startup
   - A cold boot enters the full-screen test experience within 45 seconds.
   - No touch or remote-control action is required after power is restored.

2. Display
   - Actual resolution and refresh rate are recorded.
   - The animated test scene runs for 30 minutes at an average of at least 30 FPS.
   - No black screen, corrupted frame, persistent tearing, or unintended exit from full screen occurs.

3. Microphone
   - Normal speech produces non-zero input without continuous clipping or capture interruption.
   - Test recording is temporary and deleted automatically after explicit playback testing.

4. Speaker
   - Left and right test channels play independently.
   - Continuous playback has no dropouts, and Android volume control changes the output.

5. Wi-Fi
   - The device reaches the engineering backend.
   - After an intentional network interruption, the device reconnects within 60 seconds of network availability returning.

6. Bluetooth Low Energy
   - Adapter state is reported.
   - The required scan or advertising operation completes with the expected runtime permission state.

7. Command loop
   - `avatar_state` and `audio_tts` commands execute and are acknowledged.
   - A repeated command ID does not replay the local action.
   - An expired command is not executed.

8. Device identity
   - Board, Android, memory, storage, display, APK, and firmware identifiers are present in the report.

### Stability Acceptance

- Run an initial eight-hour display and audio cycle.
- The app must not crash, become unresponsive, leave full screen, or require manual recovery.
- Android thermal status must not reach `SEVERE` or a higher level.
- Memory is measured from a post-warm-up baseline at ten minutes. End-of-run use must not exceed that baseline by more than 20 percent or show sustained unbounded growth.
- Network, audio, command, permission, and thermal errors must appear in the report.
- After fast and eight-hour acceptance pass, run a 72-hour endurance test before the hardware design is formally frozen.

The simulator cannot satisfy physical display, microphone, speaker, BLE radio,
thermal, eight-hour, or 72-hour acceptance. Those checks remain `not_run` or
`blocked` until executed on the supplier sample.

## Failure Handling

- Missing runtime permissions produce a blocked check with the missing permission name.
- Unavailable audio input or output produces a failed check and stops the affected test.
- A `SEVERE` or higher thermal state stops the stress workload, records a failed thermal result, and preserves the report.
- Network failure does not discard pending command state or mark commands as executed.
- Unexpected exceptions are recorded in a bounded local crash record without secret values.
- Autostart failure is reported rather than hidden by a manual launch during formal acceptance.

## Security And Privacy

- Raw audio is not retained by default.
- Test recordings require an explicit action and are deleted after playback or cancellation.
- Logs exclude tokens, keys, complete voice content, and complete dialogue history.
- Debug screens and ADB access are engineering-sample capabilities only.
- Production firmware must disable unrestricted ADB and must not depend on root access.
- The development backend remains on an isolated test network until authenticated production transport is designed and implemented.

## Repository Scope

The implementation plan may add:

- `software-prototype/device-android/` for the native Kotlin Android project
- Android unit tests for report validation, command journaling, TTL handling, and retry policy
- Android instrumentation tests for activity startup and core UI/service wiring
- `software-prototype/docs/HARDWARE_ACCEPTANCE.md` for operator instructions and result interpretation

The first implementation should consume the existing device-command protocol
without bypassing backend validation, TTL, device ID, retries, or
acknowledgement rules. Backend protocol changes require a separately justified
schema change and regression tests.

## Verification Strategy

Before physical hardware is available:

1. Verify the installed stable Android SDK, JDK, Gradle, emulator, and ADB rather than substituting an unverified runtime.
2. Run Gradle unit tests.
3. Run Android lint.
4. Build the debug APK.
5. Install and launch it on an Android emulator compatible with the supplier's Android version.
6. Run instrumentation tests that do not claim physical-hardware results.
7. Run the existing Python backend test suite to prevent protocol regressions.

After the RK3588 sample arrives:

1. Record supplier, sample ID, firmware, and physical test context.
2. Install the same reviewed APK through ADB.
3. Run fast acceptance, then the eight-hour cycle.
4. Review automatic results and physical image/audio quality separately.
5. Run the 72-hour endurance test before hardware freeze.

## Decision After Acceptance

Passing this design's checks authorizes integration of the production avatar
renderer; it does not authorize mass production. The real application load is
then profiled on RK3588 and compared with a lower-cost candidate such as
RK3576 before the production SoC and storage configuration are frozen.
