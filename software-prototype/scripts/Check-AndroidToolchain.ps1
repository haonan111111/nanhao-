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
