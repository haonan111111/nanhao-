# Task 4 Report: Android Device Agent Service

## Result

Task 4 is implemented in the isolated checkout. The implementation adds the
typed backend boundary, bounded retry policy, validated app-private
configuration, testable command loop, foreground service, notification
permission status, and debug-only cleartext manifest override.

No authorization token is persisted. Execution events contain only a fixed
event type and sanitized outcome code; they do not contain command payloads,
TTS text, or dialogue.

## TDD Evidence

### Initial RED

Tests were created before Task 4 production classes. The first focused run was
discarded because the test fixture used unavailable `arrayDequeOf`; after only
the fixture was corrected, the valid RED run was:

```powershell
./gradlew.bat testDebugUnitTest --tests "*RetryPolicyTest" --tests "*DeviceAgentLoopTest" --no-daemon --console=plain --stacktrace --max-workers=4
```

Result: failed at `compileDebugUnitTestKotlin` because `RetryPolicy`,
`BackendClient`, `AcceptanceConfigStore`, and `DeviceAgentLoop` did not exist.
The failure was the expected missing-production-code failure.

The Android HTTP boundary also had a compile RED:

```powershell
./gradlew.bat compileDebugAndroidTestKotlin --no-daemon --console=plain --stacktrace --max-workers=4
```

Result: failed because `HttpBackendClient`, `BackendClientException`, and
`ConnectionFactory` did not exist.

### Initial GREEN

After the minimum production implementation and one required debug-manifest
merger correction, the focused command completed successfully. The focused
suites contain 9 tests: 4 `RetryPolicyTest` and 5 `DeviceAgentLoopTest`.

The HTTP instrumentation suite then compiled and passed 4/4 tests on the API
31 emulator.

### Self-review RED/GREEN

Self-review found that `HttpURLConnection` would follow redirects by default
and that `JSONObject(String)` accepted trailing content after a JSON object.
Tests were added before the fixes:

```powershell
./gradlew.bat connectedDebugAndroidTest '-Pandroid.testInstrumentationRunnerArguments.class=com.ai3dcompanion.acceptance.network.HttpBackendClientTest' --no-daemon --console=plain --stacktrace --max-workers=4
```

RED result: 4 tests run, 2 failed. The failures proved redirects were enabled
and `{} trailing` was accepted.

The implementation then disabled instance redirects and switched response
parsing to `JSONTokener` with an end-of-input check. The same command passed
4/4 tests.

## Implementation

- `BackendClient` defines typed pending, acknowledgement, event, and capability operations.
- `HttpBackendClient` uses `HttpURLConnection` and `org.json` only.
- Connect and read timeouts are exactly 5,000 ms.
- Request JSON is UTF-8 and sets `application/json; charset=utf-8`.
- Success and error bodies share the named `MAX_RESPONSE_BYTES = 1_048_576` cap.
- Non-object, malformed, oversized, protocol-invalid, HTTP-error, and transport failures use fixed sanitized error codes.
- Redirects are disabled; exceptions do not include a URL, token, authorization header, or raw response body.
- Pending responses require `device.commands.pending.v1` and parse each item through `DeviceCommandJsonParser.parse(String)`.
- Ack responses require `device.commands.ack.v1`; rejected device-bound acks return false.
- Capability payloads contain exactly `type`, `device_id`, and `capabilities`, with `avatar_state` and `audio_tts` only.
- `RetryPolicy` applies exponential delay and factor 0.5 through 1.5, then caps at 30,000 ms.
- Base URLs reject userinfo, fragments, queries, invalid ports, missing hosts, ambiguous IPv4 forms, and public HTTP hosts without DNS lookup.
- Release accepts HTTPS only. Debug additionally accepts localhost, `::1`, numeric IPv4 loopback/RFC1918, and `10.0.2.2` over HTTP.
- `DeviceAgentLoop` injects clock, sleeper, jitter, and stop state for deterministic tests.
- Every loop iteration sleeps. Successful cycles reset retry attempt; failures use bounded retry delays.
- Each command posts a payload-free execution event. Only `shouldAck=true` outcomes are sent to ack.
- The same journal transitions `SUCCEEDED -> ACKNOWLEDGED` only after backend ack returns true.
- `ack_only` duplicates are acknowledged without replay.
- `DeviceAgentService` owns one single-thread executor and one `AtomicBoolean` stop flag.
- The service has explicit start/stop actions, a notification channel, and `dataSync` foreground type.
- `MainActivity` is the only notification permission requester. It requests only on API 33+ and records granted/denied/not-required status in app-private preferences.

## Changed Files

- `software-prototype/device-android/app/src/main/java/com/ai3dcompanion/acceptance/network/BackendClient.kt`
- `software-prototype/device-android/app/src/main/java/com/ai3dcompanion/acceptance/network/HttpBackendClient.kt`
- `software-prototype/device-android/app/src/main/java/com/ai3dcompanion/acceptance/network/RetryPolicy.kt`
- `software-prototype/device-android/app/src/main/java/com/ai3dcompanion/acceptance/config/AcceptanceConfigStore.kt`
- `software-prototype/device-android/app/src/main/java/com/ai3dcompanion/acceptance/service/DeviceAgentService.kt`
- `software-prototype/device-android/app/src/main/java/com/ai3dcompanion/acceptance/MainActivity.kt`
- `software-prototype/device-android/app/src/main/AndroidManifest.xml`
- `software-prototype/device-android/app/src/debug/AndroidManifest.xml`
- `software-prototype/device-android/app/src/main/res/values/strings.xml`
- `software-prototype/device-android/app/src/test/java/com/ai3dcompanion/acceptance/network/RetryPolicyTest.kt`
- `software-prototype/device-android/app/src/test/java/com/ai3dcompanion/acceptance/config/AcceptanceConfigStoreTest.kt`
- `software-prototype/device-android/app/src/test/java/com/ai3dcompanion/acceptance/service/DeviceAgentLoopTest.kt`
- `software-prototype/device-android/app/src/androidTest/java/com/ai3dcompanion/acceptance/network/HttpBackendClientTest.kt`
- `.superpowers/sdd/task-4-report.md`

No Task 3 production file was modified. The only earlier application file
changed was the explicitly authorized minimal `MainActivity` permission flow.

## Final Verification

All Gradle commands used local `JAVA_HOME=D:\Android\jbr`,
`ANDROID_HOME=C:\Users\Administrator\AppData\Local\Android\Sdk`, and
`ANDROID_SDK_ROOT` equal to `ANDROID_HOME`.

```powershell
./gradlew.bat testDebugUnitTest --no-daemon --console=plain --stacktrace --max-workers=4
```

Result: `BUILD SUCCESSFUL`; 5 suites, 25 tests, 0 failures, 0 errors, 0 skipped.

```powershell
./gradlew.bat lintDebug --no-daemon --console=plain --stacktrace --max-workers=4
```

Result: `BUILD SUCCESSFUL`; 0 errors and 2 warnings. Warnings are the existing
Gradle-version update notice and missing application icon.

```powershell
./gradlew.bat processDebugMainManifest processReleaseMainManifest --no-daemon --console=plain --stacktrace --max-workers=4
```

Result: `BUILD SUCCESSFUL`.

Merged manifest inspection:

- Debug: `usesCleartextTraffic=true`.
- Release: `usesCleartextTraffic=false`.
- Both: `INTERNET`, `FOREGROUND_SERVICE`, `FOREGROUND_SERVICE_DATA_SYNC`, and `POST_NOTIFICATIONS` are present.
- Both: `DeviceAgentService` is present with `foregroundServiceType=dataSync` and `exported=false`.

```powershell
./gradlew.bat assembleDebug --no-daemon --console=plain --stacktrace --max-workers=4
```

Result: `BUILD SUCCESSFUL`. APK size is 2,666,115 bytes. SHA-256 is
`423C012EB8F106E9F3C6667CCD2393D18582667ECECFB06DAB67FC428F571353`.

```powershell
./gradlew.bat connectedDebugAndroidTest --no-daemon --console=plain --stacktrace --max-workers=4
```

Result: `BUILD SUCCESSFUL` on `emulator-5554`, Android API 31; 20 tests, 0
failures, 0 errors, 0 skipped. This includes 4/4 `HttpBackendClientTest` tests.

The final debug APK was also installed on the API 31 emulator and cold-launched
with `am start -W`. Launch status was `ok` in 406 ms. App-private preferences
contained `notification_permission_status=not_required`, confirming the API
31 branch. The temporary app installation was then removed.

`git diff --check` reports no whitespace errors; it only reports the repository
line-ending conversion notice for tracked files.

## Self-review

- Checked the implementation against every requirement in `task-4-brief.md` and the resolved decisions supplied with the task.
- Re-read API protocol sections 470-690 and backend endpoint handlers.
- Confirmed no `reminder_sync` capability is posted.
- Confirmed no response body or token is attached as an exception cause or message.
- Confirmed no command payload, TTS text, or dialogue is added to events.
- Confirmed ack happens after local success and journal acknowledgement happens after backend ack success.
- Confirmed one executor and no thread-per-poll construction.
- Confirmed no unrelated or Task 3 production files were modified.

## Concerns And Unverified Items

- Physical RK3588 behavior is unverified. Emulator checks are software evidence only and do not satisfy physical hardware acceptance.
- The available emulator is API 31. The API 33+ notification denial callback is implemented and stores `denied`, but that branch was not exercised on an API 33+ device in this task.
- Per the existing multi-task plan, Task 9 wires renderer and audio controllers into the service. Task 4 therefore uses a fail-closed action runner: it never reports local execution success or acknowledges a command until that later wiring exists. The loop's success/ack contract is covered with injected executors in unit tests.
- Some compile runs could not create the Kotlin daemon marker under the user-local Kotlin directory and automatically used the compiler fallback. The builds and tests completed successfully; no project files were changed to work around this machine-level condition.
- Lint retains two non-blocking warnings: Gradle update availability and the pre-existing missing application icon.

## Fix Handoff: Review Hardening

The in-progress review fix was taken over without reverting or replacing its
uncommitted work. The existing changes were inspected against all three review
findings before regression testing. No additional production change was needed
after that inspection.

All commands below ran from `software-prototype/device-android` with:

```powershell
$env:JAVA_HOME='D:\Android\jbr'
$env:ANDROID_HOME='C:\Users\Administrator\AppData\Local\Android\Sdk'
$env:ANDROID_SDK_ROOT=$env:ANDROID_HOME
```

Focused service regression:

```powershell
.\gradlew.bat testDebugUnitTest --tests "*DeviceAgentLifecycleTest" --tests "*DeviceAgentLoopTest" --no-daemon --console=plain --stacktrace --max-workers=4
```

Result: `BUILD SUCCESSFUL`; 2 suites, 9 tests, 0 failures, 0 errors, 0
skipped. This includes 4 lifecycle tests and 5 loop tests.

API 31 HTTP regression:

```powershell
.\gradlew.bat connectedDebugAndroidTest '-Pandroid.testInstrumentationRunnerArguments.class=com.ai3dcompanion.acceptance.network.HttpBackendClientTest' --no-daemon --console=plain --stacktrace --max-workers=4
```

Result: `BUILD SUCCESSFUL` on `emulator-5554`, Android 12/API 31; 9 tests,
0 failures, 0 errors, 0 skipped.

Full JVM regression:

```powershell
.\gradlew.bat testDebugUnitTest --no-daemon --console=plain --stacktrace --max-workers=4
```

Result: `BUILD SUCCESSFUL`; 6 suites, 29 tests, 0 failures, 0 errors, 0
skipped.

Full instrumentation regression:

```powershell
.\gradlew.bat connectedDebugAndroidTest --no-daemon --console=plain --stacktrace --max-workers=4
```

Result: `BUILD SUCCESSFUL` on `emulator-5554`, Android 12/API 31; 25 tests,
0 failures, 0 errors, 0 skipped.

Lint, manifest, and package verification:

```powershell
.\gradlew.bat lintDebug --no-daemon --console=plain --stacktrace --max-workers=4
.\gradlew.bat processDebugMainManifest processReleaseMainManifest --no-daemon --console=plain --stacktrace --max-workers=4
.\gradlew.bat assembleDebug --no-daemon --console=plain --stacktrace --max-workers=4
```

Results: all three commands completed with `BUILD SUCCESSFUL`. Lint reports
0 errors and 2 existing non-blocking warnings (`AndroidGradlePluginVersion`
and `MissingApplicationIcon`). The merged debug manifest permits cleartext;
the merged release manifest sets `usesCleartextTraffic=false`. Both retain the
required foreground-service permissions and the non-exported `dataSync`
service. The debug APK is 2,644,419 bytes with SHA-256
`CF5CBB051CE05D4D2FD2DE614DCFB5A6E5DD0EBFD5C09F8EC756B3F2E8339ED9`.

Final repository check:

```powershell
git diff --check
```

Result: exit code 0 with no whitespace errors. Git emitted only the existing
LF-to-CRLF working-copy conversion notices for four tracked Kotlin files.

### Fix Self-review

- `acknowledge()` rejects an empty request, blank IDs, and duplicate requested
  IDs before transport. It returns true only when `missing` and `rejected` are
  empty and the nonblank, well-formed `acked.command_id` values form the exact
  requested set with no duplicates or unexpected IDs.
- The HTTP tests cover exact matches in a different order, backend missing and
  rejected IDs, duplicate and unexpected acked IDs, malformed ack entries, and
  duplicate requested IDs. `DeviceAgentLoopTest` separately proves a false
  backend acknowledgement leaves the journal in `SUCCEEDED`, not
  `ACKNOWLEDGED`.
- An unconfigured or invalid foreground start maps to the fixed
  `not_configured` status, resets `loopStarted`, removes the foreground
  notification, and calls `stopSelf`.
- Loop setup and execution run inside `DeviceAgentWorker`; any unexpected
  throwable selects only the fixed `failed` status, and lifecycle cleanup runs
  from `finally`. Nested `finally` blocks preserve reset, notification removal,
  and `stopSelf` cleanup even if an earlier lifecycle action throws.
- Git scope remains limited to the five inherited Task 4 fix files/tests, the
  new lifecycle regression test, and this report. No unrelated work was
  reverted or modified.

### Fix Handoff Concerns

- Physical RK3588 behavior remains unverified. Emulator evidence does not
  satisfy physical-device acceptance.
- The available emulator is API 31. API 33+ notification permission grant and
  denial behavior was not exercised in this handoff.
- The Task 9 fail-closed action-runner limitation described above remains; this
  Task 4 fix hardens acknowledgement and service lifecycle behavior only.

## Re-review Handoff: Protocol Edges

The second Task 4 review reported one important URL-validation issue and two
minor protocol/lifecycle issues. The fixes were implemented with tests first
and without reverting the previous review hardening.

### Re-review TDD Evidence

The new JVM tests were run before production changes:

```powershell
.\gradlew.bat testDebugUnitTest --tests "*AcceptanceConfigStoreTest" --tests "*DeviceAgentLifecycleTest" --no-daemon --console=plain --stacktrace --max-workers=4
```

RED result: failed at `compileDebugUnitTestKotlin` because
`DeviceAgentStartDecision.Failed` did not exist. The Kotlin daemon marker could
not be created in the user-local directory; Gradle's compiler fallback exposed
the expected missing-production-code error.

The new Android HTTP tests were also run before production changes:

```powershell
.\gradlew.bat connectedDebugAndroidTest '-Pandroid.testInstrumentationRunnerArguments.class=com.ai3dcompanion.acceptance.network.HttpBackendClientTest' --no-daemon --console=plain --stacktrace --max-workers=4
```

RED result: 11 tests ran on `emulator-5554`, Android 12/API 31; 2 failed.
`malformedMissingAckEntriesUseFixedProtocolError` and
`malformedRejectedAckEntriesUseFixedProtocolError` both observed false instead
of the required fixed protocol exception.

After the minimum production fixes, the focused JVM regression was:

```powershell
.\gradlew.bat testDebugUnitTest --tests "*AcceptanceConfigStoreTest" --tests "*DeviceAgentLifecycleTest" --tests "*DeviceAgentLoopTest" --no-daemon --console=plain --stacktrace --max-workers=4
```

GREEN result: `BUILD SUCCESSFUL`; 3 suites, 18 tests, 0 failures, 0 errors,
0 skipped. This includes 5 URL/config tests, 8 lifecycle tests, and 5 loop
tests.

The focused API 31 HTTP regression was:

```powershell
.\gradlew.bat connectedDebugAndroidTest '-Pandroid.testInstrumentationRunnerArguments.class=com.ai3dcompanion.acceptance.network.HttpBackendClientTest' --no-daemon --console=plain --stacktrace --max-workers=4
```

GREEN result: `BUILD SUCCESSFUL`; 11 tests, 0 failures, 0 errors, 0 skipped.

### Re-review Implementation

- HTTPS now rejects any host made only of decimal digits and dots unless it is
  exactly four decimal octets in the range 0 through 255, with no leading zero
  except the literal `0`. DNS names, strict IPv4, and URI-validated IPv6 remain
  accepted over HTTPS.
- ACK parsing validates every `missing` value as a nonblank string before
  returning false. Every `rejected` value must be an object with a nonblank
  string `command_id` and the backend ACK protocol reason
  `device_mismatch`; malformed nested values throw only
  `backend_response_protocol_invalid`.
- Configuration load now maps absence or store-validated invalid data to
  `NotConfigured`, while recoverable loader exceptions map to the fixed
  `Failed` decision and persisted `failed` status.
- `DeviceAgentWorker` restores the interrupt flag and finishes `stopped` for
  `InterruptedException`, finishes `failed` for recoverable `Exception`, and
  lets `Error` propagate after fixed failure recording and lifecycle cleanup.

### Re-review Final Verification

All commands ran from `software-prototype/device-android` with:

```powershell
$env:JAVA_HOME='D:\Android\jbr'
$env:ANDROID_HOME='C:\Users\Administrator\AppData\Local\Android\Sdk'
$env:ANDROID_SDK_ROOT=$env:ANDROID_HOME
```

```powershell
.\gradlew.bat testDebugUnitTest --no-daemon --console=plain --stacktrace --max-workers=4
```

Result: `BUILD SUCCESSFUL`; 6 suites, 34 tests, 0 failures, 0 errors, 0
skipped.

```powershell
.\gradlew.bat connectedDebugAndroidTest --no-daemon --console=plain --stacktrace --max-workers=4
```

Result: `BUILD SUCCESSFUL` on `emulator-5554`, Android 12/API 31; 27 tests,
0 failures, 0 errors, 0 skipped.

```powershell
.\gradlew.bat lintDebug --no-daemon --console=plain --stacktrace --max-workers=4
```

Result: `BUILD SUCCESSFUL`; 0 errors and the same 2 non-blocking warnings:
`AndroidGradlePluginVersion` and `MissingApplicationIcon`.

```powershell
.\gradlew.bat processDebugMainManifest processReleaseMainManifest --no-daemon --console=plain --stacktrace --max-workers=4
```

Result: `BUILD SUCCESSFUL`. The merged debug manifest has
`usesCleartextTraffic=true`; the merged release manifest has
`usesCleartextTraffic=false`. Both contain the required permissions and the
non-exported `dataSync` service.

```powershell
.\gradlew.bat assembleDebug --no-daemon --console=plain --stacktrace --max-workers=4
```

Result: `BUILD SUCCESSFUL`. The debug APK is 2,645,927 bytes with SHA-256
`32461881E605F873DD1E0C76BD694358E851FCFEB7E302D8DF71A2DFD79A648A`.

### Re-review Self-review

- Confirmed the rejected HTTPS examples `010.0.0.1`, `127.1`,
  `2130706433`, and `999.1.1.1` cannot reach the HTTPS allow branch.
- Confirmed valid HTTPS DNS, strict public/private IPv4, and IPv6 cases remain
  covered and accepted.
- Confirmed ACK arrays are fully validated before a nonempty `missing` or
  `rejected` result returns false.
- Confirmed `Error` is not caught by either start-decision or worker exception
  handling and that worker cleanup executes from `finally`.
- Confirmed no command payload, URL, token, or exception detail is persisted in
  the new fixed statuses or exposed through backend protocol errors.

### Re-review Concerns

- Physical RK3588 behavior remains unverified.
- The available emulator remains API 31; API 33+ notification permission
  behavior was not exercised.
- Kotlin compilation may log a user-local daemon marker access warning before
  succeeding through the compiler fallback.
