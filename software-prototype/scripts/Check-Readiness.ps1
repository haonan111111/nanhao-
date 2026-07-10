param(
    [string]$BaseUrl = "http://127.0.0.1:8787",
    [string]$ExpectedServerVersionPrefix = "CompanionPrototype/0.6",
    [switch]$AllowRunningBackend
)

$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
$WorkspaceRoot = Split-Path -Parent $Root
$WorkspacePython = Join-Path $WorkspaceRoot ".tools\Python312\python.exe"
$Server = Join-Path $Root "backend\server.py"
$Smoke = Join-Path $Root "backend\tools\e2e_smoke.py"

function Fail-Readiness {
    param([string]$Message)

    throw "Readiness check failed: $Message"
}

function Assert-FileExists {
    param(
        [string]$Path,
        [string]$Description
    )

    if (-not (Test-Path -LiteralPath $Path)) {
        Fail-Readiness "$Description is missing at $Path"
    }
}

function Resolve-Python312 {
    if (Test-Path -LiteralPath $WorkspacePython) {
        return $WorkspacePython
    }

    $pythonManager = Get-Command "pymanager" -ErrorAction SilentlyContinue
    if (-not $pythonManager) {
        Fail-Readiness "Python 3.12 runtime is required, but neither workspace Python nor pymanager is available. Do not continue with a fallback runtime."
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
        Fail-Readiness "Python 3.12 runtime is required, but pymanager could not resolve it. Do not continue with a fallback runtime."
    }

    $candidate = ($resolvedPython | Select-Object -Last 1).Trim()
    if (-not (Test-Path -LiteralPath $candidate)) {
        Fail-Readiness "Python 3.12 runtime was reported by pymanager, but the executable was not found at $candidate. Do not continue with a fallback runtime."
    }

    return $candidate
}

function Assert-Python312 {
    param([string]$PythonPath)

    $version = & $PythonPath -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"
    if ($LASTEXITCODE -ne 0 -or $version.Trim() -ne "3.12") {
        Fail-Readiness "Python 3.12 is required, but $PythonPath reported '$version'. Do not continue with a fallback runtime."
    }
}

function Get-LocalPort {
    param([string]$Url)

    $uri = [Uri]$Url
    if ($uri.Port -gt 0) {
        return $uri.Port
    }
    if ($uri.Scheme -eq "https") {
        return 443
    }
    return 80
}

function Test-PortListening {
    param([int]$Port)

    try {
        $listener = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
        if ($null -ne $listener) {
            return $true
        }
    }
    catch {
    }

    $netstatLines = netstat -ano 2>$null
    foreach ($line in $netstatLines) {
        $parts = ($line -split "\s+") | Where-Object { $_ }
        if ($parts.Count -ge 5 -and $parts[1] -match ":$Port$" -and $parts[3] -eq "LISTENING") {
            return $true
        }
    }

    return $false
}

function Get-Diagnostics {
    try {
        return Invoke-RestMethod -Method Get -Uri "$BaseUrl/diagnostics" -TimeoutSec 1
    }
    catch {
        return $null
    }
}

function Assert-BackendIfRunning {
    $port = Get-LocalPort $BaseUrl
    if (-not (Test-PortListening $port)) {
        return
    }

    $diagnostics = Get-Diagnostics
    if (-not $diagnostics) {
        Fail-Readiness "Port 8787 is already responding, but it is not the current prototype backend. Stop the old process and run this script again."
    }

    if ($diagnostics.schema_version -ne "diagnostics.v1") {
        Fail-Readiness "Port 8787 returned diagnostics, but schema_version was '$($diagnostics.schema_version)' instead of diagnostics.v1."
    }

    if (-not ([string]$diagnostics.server_version).StartsWith($ExpectedServerVersionPrefix)) {
        Fail-Readiness "Port 8787 is running '$($diagnostics.server_version)', expected '$ExpectedServerVersionPrefix'. Stop the stale backend before continuing."
    }

    if ($AllowRunningBackend) {
        Write-Host "Readiness: current backend already running at $BaseUrl"
    }
}

Assert-FileExists -Path $Server -Description "Backend server"
Assert-FileExists -Path $Smoke -Description "End-to-end smoke script"

$python = Resolve-Python312
Assert-Python312 -PythonPath $python
Assert-BackendIfRunning

Write-Host "Readiness OK"
Write-Host "Python: $python"
Write-Host "Expected backend: $ExpectedServerVersionPrefix"
