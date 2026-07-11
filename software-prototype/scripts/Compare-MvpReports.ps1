param(
    [string]$ReportsDir = "",
    [string[]]$Reports = @(),
    [ValidateSet("csv", "json", "jsonl")]
    [string]$Format = "csv",
    [string]$OutputFile = ""
)

$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
$WorkspaceRoot = Split-Path -Parent $Root
$WorkspacePython = Join-Path $WorkspaceRoot ".tools\Python312\python.exe"
$Compare = Join-Path $Root "backend\tools\mvp_report_compare.py"

function Fail-MvpReportCompare {
    param([string]$Message)

    Write-Error "MVP report comparison failed: $Message"
    exit 1
}

function Resolve-Python312 {
    if (Test-Path -LiteralPath $WorkspacePython) {
        return $WorkspacePython
    }

    $pythonManager = Get-Command "pymanager" -ErrorAction SilentlyContinue
    if (-not $pythonManager) {
        Fail-MvpReportCompare "Python 3.12 runtime is required, but neither workspace Python nor pymanager is available. Do not continue with a fallback runtime."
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
        Fail-MvpReportCompare "Python 3.12 runtime is required, but pymanager could not resolve it. Do not continue with a fallback runtime."
    }

    $candidate = ($resolvedPython | Select-Object -Last 1).Trim()
    if (-not (Test-Path -LiteralPath $candidate)) {
        Fail-MvpReportCompare "Python 3.12 runtime was reported by pymanager, but the executable was not found at $candidate. Do not continue with a fallback runtime."
    }

    return $candidate
}

function Assert-Python312 {
    param([string]$PythonPath)

    $version = & $PythonPath -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"
    if ($LASTEXITCODE -ne 0 -or $version.Trim() -ne "3.12") {
        Fail-MvpReportCompare "Python 3.12 is required, but $PythonPath reported '$version'. Do not continue with a fallback runtime."
    }
}

if (-not (Test-Path -LiteralPath $Compare)) {
    Fail-MvpReportCompare "mvp_report_compare.py is missing at $Compare"
}

$python = Resolve-Python312
Assert-Python312 -PythonPath $python

$arguments = @($Compare, "--format", $Format)
if (-not [string]::IsNullOrWhiteSpace($ReportsDir)) {
    $arguments += "--reports-dir"
    $arguments += $ReportsDir
}
if (-not [string]::IsNullOrWhiteSpace($OutputFile)) {
    $arguments += "--output-file"
    $arguments += $OutputFile
}
foreach ($report in $Reports) {
    if (-not [string]::IsNullOrWhiteSpace($report)) {
        $arguments += $report
    }
}

& $python @arguments
exit $LASTEXITCODE
