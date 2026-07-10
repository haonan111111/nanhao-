param(
    [switch]$OpenBrowser,
    [switch]$NoSmoke
)

$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
$WorkspaceRoot = Split-Path -Parent $Root
$PythonFile = Join-Path $WorkspaceRoot ".tools\Python312\python.exe"
$PythonArgsPrefix = @()
$Readiness = Join-Path $PSScriptRoot "Check-Readiness.ps1"
$ExpectedServerVersionPrefix = "CompanionPrototype/0.6"

function Set-PrototypePythonCommand {
    if (Test-Path -LiteralPath $PythonFile) {
        return
    }

    $pythonManager = Get-Command "pymanager" -ErrorAction SilentlyContinue
    if ($pythonManager) {
        $resolvedPython = $null
        $pythonManagerExitCode = 1
        try {
            $resolvedPython = & $pythonManager.Source exec -3.12 -c "import sys; print(sys.executable)" 2>$null
            $pythonManagerExitCode = $LASTEXITCODE
        }
        catch {
            $pythonManagerExitCode = 1
        }

        if ($pythonManagerExitCode -eq 0 -and $resolvedPython) {
            $candidate = ($resolvedPython | Select-Object -Last 1).Trim()
            if (Test-Path -LiteralPath $candidate) {
                $script:PythonFile = $candidate
                $script:PythonArgsPrefix = @()
                return
            }
        }

        $script:PythonFile = $pythonManager.Source
        $script:PythonArgsPrefix = @("exec", "-3.12")
        return
    }

    throw "Python 3.12 runtime is required. Do not continue with a fallback runtime. Install Python 3.12 or enable Python Manager with pymanager."
}

function Invoke-PrototypePython {
    param([string[]]$Arguments)

    $allArguments = @()
    $allArguments += $PythonArgsPrefix
    $allArguments += $Arguments
    & $PythonFile @allArguments
}

function ConvertTo-ProcessArgumentList {
    param([string[]]$Arguments)

    $quoted = foreach ($argument in $Arguments) {
        $escaped = $argument.Replace('"', '\"')
        if ($escaped -match '\s') {
            '"' + $escaped + '"'
        }
        else {
            $escaped
        }
    }
    return ($quoted -join " ")
}

$Server = Join-Path $Root "backend\server.py"
$Smoke = Join-Path $Root "backend\tools\e2e_smoke.py"
$BackendDir = Join-Path $Root "backend"
$BaseUrl = "http://127.0.0.1:8787"

& $Readiness -BaseUrl $BaseUrl -ExpectedServerVersionPrefix $ExpectedServerVersionPrefix -AllowRunningBackend
Set-PrototypePythonCommand

function Test-PrototypeHealth {
    try {
        Invoke-RestMethod -Method Get -Uri "$BaseUrl/health" -TimeoutSec 1 | Out-Null
        return $true
    }
    catch {
        return $false
    }
}

function Test-PrototypeDiagnostics {
    try {
        $diagnostics = Invoke-RestMethod -Method Get -Uri "$BaseUrl/diagnostics" -TimeoutSec 1
        return $diagnostics.schema_version -eq "diagnostics.v1"
    }
    catch {
        return $false
    }
}

function Wait-PrototypeReady {
    for ($i = 0; $i -lt 40; $i++) {
        if ((Test-PrototypeHealth) -and (Test-PrototypeDiagnostics)) {
            return
        }
        Start-Sleep -Milliseconds 250
    }
    throw "Prototype backend did not become ready at $BaseUrl"
}

$startedProcess = $null
$alreadyHealthy = Test-PrototypeHealth
if ($alreadyHealthy -and -not (Test-PrototypeDiagnostics)) {
    throw "Port 8787 is already responding, but it is not the current prototype backend. Stop the old process and run this script again."
}

if (-not $alreadyHealthy) {
    # Avoid Start-Process failures in shells that expose both Path and PATH.
    [Environment]::SetEnvironmentVariable("PATH", $null, [EnvironmentVariableTarget]::Process)
    $serverArguments = @()
    $serverArguments += $PythonArgsPrefix
    $serverArguments += $Server
    $startedProcess = Start-Process `
        -FilePath $PythonFile `
        -ArgumentList (ConvertTo-ProcessArgumentList $serverArguments) `
        -WorkingDirectory $BackendDir `
        -WindowStyle Hidden `
        -PassThru
}

Wait-PrototypeReady

if (-not $NoSmoke) {
    Invoke-PrototypePython @($Smoke, "--base-url", $BaseUrl, "--device-id", "prototype-device", "--text", "hello device", "--limit", "20")
    if ($LASTEXITCODE -ne 0) {
        if ($startedProcess -and -not $startedProcess.HasExited) {
            Stop-Process -Id $startedProcess.Id -Force
        }
        exit $LASTEXITCODE
    }
}

Write-Host ""
Write-Host "Prototype backend is ready:"
Write-Host $BaseUrl
Write-Host ""
Write-Host "Frontend:"
Write-Host "$BaseUrl/index.html"
Write-Host ""

if ($OpenBrowser) {
    Start-Process "$BaseUrl/index.html"
}
