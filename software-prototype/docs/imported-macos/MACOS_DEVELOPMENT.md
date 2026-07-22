# macOS Development Baseline

## Scope

This guide configures an Apple Silicon Mac for the existing Python prototype
and native Android acceptance application. It does not change production
runtime assumptions and does not count emulator results as RK3568 acceptance.

## Required local tools

- Python 3.12 for the prototype backend and operational commands.
- JDK 17 or newer for Gradle and Android builds.
- Apple Silicon Android Studio or official Android command-line tools.
- Android SDK Platform 36 and Build Tools 36.0.0.
- Platform Tools (`adb`) and Android Emulator.
- An ARM64 Android system image for emulator-only regression checks. The
  existing Android 12 / API 31 AVD may remain as a compatibility environment.

The unpacked Windows Android Studio directory must not be placed on `PATH` or
used as `JAVA_HOME`; its executables and bundled runtime target Windows x64.

## Machine-local configuration

Use environment variables or an ignored `device-android/local.properties`:

```bash
export JAVA_HOME="/path/to/jdk-17-or-newer"
export ANDROID_SDK_ROOT="$HOME/Library/Android/sdk"
export PATH="$ANDROID_SDK_ROOT/platform-tools:$ANDROID_SDK_ROOT/emulator:$PATH"
```

Do not commit `JAVA_HOME`, SDK paths, `local.properties`, `.env`, API keys, or
device credentials.

## Verification

Run the read-only toolchain check:

```bash
PYTHON=/path/to/python3.12 ./scripts/Check-AndroidToolchain.sh
```

When it reports `ready: true`, run:

```bash
cd device-android
./gradlew testDebugUnitTest lintDebug assembleDebug
```

After an ARM64 emulator is running:

```bash
./gradlew connectedDebugAndroidTest
```

Emulator verification covers build, launch, protocol, persistence, and UI
wiring only. Physical display, microphone, stereo output, BLE radio, thermal,
8-hour stability, and 72-hour endurance remain unverified until the physical
RK3568 8+128 GB, Android 13, 800×1280 sample is tested. The old local AVD name
`RK3588_Acceptance_API31`, if present, is only a machine-local historical alias
and does not define the formal product target.

Create the U-disk offline delivery after Android verification:

```bash
PYTHON=/path/to/python3.12 ./scripts/Build-Rk3568UsbBundle.sh
```

The generated Debug bundle is under `device-android/app/build/distributions/`
and must not be committed. Use `--skip-build` only when the exact APK was
already built and verified in the same working tree.
