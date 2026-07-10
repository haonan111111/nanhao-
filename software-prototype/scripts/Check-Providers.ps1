param(
    [string]$EnvFile = ""
)

$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
$WorkspaceRoot = Split-Path -Parent $Root
$BackendDir = Join-Path $Root "backend"
$WorkspacePython = Join-Path $WorkspaceRoot ".tools\Python312\python.exe"

if ([string]::IsNullOrWhiteSpace($EnvFile)) {
    $EnvFile = Join-Path $Root ".env"
}

function Fail-ProviderCheck {
    param(
        [string]$Message,
        [int]$ExitCode = 1
    )

    Write-Error "Provider check failed: $Message"
    exit $ExitCode
}

function Resolve-Python312 {
    if (Test-Path -LiteralPath $WorkspacePython) {
        return $WorkspacePython
    }

    $pythonManager = Get-Command "pymanager" -ErrorAction SilentlyContinue
    if (-not $pythonManager) {
        Fail-ProviderCheck "Python 3.12 runtime is required, but neither workspace Python nor pymanager is available. Do not continue with a fallback runtime."
    }

    $resolvedPython = $null
    $pythonManagerExitCode = 1
    try {
        $resolvedPython = & $pythonManager.Source exec -3.12 -c "import sys; print(sys.executable)" 2>$null
        $pythonManagerExitCode = $LASTEXITCODE
    }
    catch {
        $pythonManagerExitCode = 1
    }

    if ($pythonManagerExitCode -ne 0 -or -not $resolvedPython) {
        Fail-ProviderCheck "Python 3.12 runtime is required, but pymanager could not resolve it. Do not continue with a fallback runtime."
    }

    $candidate = ($resolvedPython | Select-Object -Last 1).Trim()
    if (-not (Test-Path -LiteralPath $candidate)) {
        Fail-ProviderCheck "Python 3.12 runtime was reported by pymanager, but the executable was not found at $candidate. Do not continue with a fallback runtime."
    }

    return $candidate
}

function Assert-Python312 {
    param([string]$PythonPath)

    $version = & $PythonPath -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"
    if ($LASTEXITCODE -ne 0 -or $version.Trim() -ne "3.12") {
        Fail-ProviderCheck "Python 3.12 is required, but $PythonPath reported '$version'. Do not continue with a fallback runtime."
    }
}

function Import-EnvFile {
    param([string]$Path)

    if (-not (Test-Path -LiteralPath $Path)) {
        return
    }

    foreach ($rawLine in Get-Content -LiteralPath $Path) {
        $line = $rawLine.Trim()
        if (-not $line -or $line.StartsWith("#")) {
            continue
        }

        $separator = $line.IndexOf("=")
        if ($separator -le 0) {
            continue
        }

        $key = $line.Substring(0, $separator).Trim()
        $value = $line.Substring($separator + 1).Trim()
        if ($value.Length -ge 2) {
            $quotedWithDouble = $value.StartsWith('"') -and $value.EndsWith('"')
            $quotedWithSingle = $value.StartsWith("'") -and $value.EndsWith("'")
            if ($quotedWithDouble -or $quotedWithSingle) {
                $value = $value.Substring(1, $value.Length - 2)
            }
        }

        if ($key -match "^[A-Za-z_][A-Za-z0-9_]*$") {
            [Environment]::SetEnvironmentVariable($key, $value, [EnvironmentVariableTarget]::Process)
        }
    }
}

$providerStatus = Join-Path $BackendDir "services\provider_status.py"
if (-not (Test-Path -LiteralPath $providerStatus)) {
    Fail-ProviderCheck "provider_status.py is missing at $providerStatus"
}

$python = Resolve-Python312
Assert-Python312 -PythonPath $python
Import-EnvFile -Path $EnvFile

$statusScript = @'
import json
from services.provider_status import build_provider_status

print(json.dumps(build_provider_status(), ensure_ascii=False, indent=2))
'@

Push-Location $BackendDir
try {
    $output = & $python -c $statusScript
    $pythonExitCode = $LASTEXITCODE
}
finally {
    Pop-Location
}

if ($pythonExitCode -ne 0) {
    Fail-ProviderCheck "provider readiness calculation failed." $pythonExitCode
}

$jsonText = ($output -join [Environment]::NewLine)
Write-Output $jsonText

try {
    $status = $jsonText | ConvertFrom-Json
}
catch {
    Fail-ProviderCheck "provider readiness output was not valid JSON."
}

if (@($status.blocking).Count -gt 0) {
    exit 2
}

exit 0
