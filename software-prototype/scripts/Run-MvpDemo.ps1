param(
    [string]$BaseUrl = "http://127.0.0.1:8787",
    [string]$DeviceId = "prototype-device",
    [int]$Limit = 20,
    [string]$Adapter = "",
    [string]$ReportFile = "",
    [string]$SupplierName = "",
    [string]$HardwareSampleId = "",
    [string]$FirmwareVersion = "",
    [string]$HardwareNotes = "",
    [string]$TestBatchId = "",
    [string]$TestOperator = "",
    [string]$TestLocation = "",
    [ValidateSet("supplier_sample", "regression", "comparison", "other")]
    [string]$TestPurpose = "supplier_sample",
    [string]$TestNotes = "",
    [ValidateSet("not_flagged", "needs_review")]
    [string]$ReviewStatus = "not_flagged",
    [string]$ReviewNotes = ""
)

$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
$WorkspaceRoot = Split-Path -Parent $Root
$WorkspacePython = Join-Path $WorkspaceRoot ".tools\Python312\python.exe"
$Demo = Join-Path $Root "backend\tools\mvp_demo_check.py"

function Fail-MvpDemo {
    param([string]$Message)

    Write-Error "MVP demo check failed: $Message"
    exit 1
}

function Resolve-Python312 {
    if (Test-Path -LiteralPath $WorkspacePython) {
        return $WorkspacePython
    }

    $pythonManager = Get-Command "pymanager" -ErrorAction SilentlyContinue
    if (-not $pythonManager) {
        Fail-MvpDemo "Python 3.12 runtime is required, but neither workspace Python nor pymanager is available. Do not continue with a fallback runtime."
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
        Fail-MvpDemo "Python 3.12 runtime is required, but pymanager could not resolve it. Do not continue with a fallback runtime."
    }

    $candidate = ($resolvedPython | Select-Object -Last 1).Trim()
    if (-not (Test-Path -LiteralPath $candidate)) {
        Fail-MvpDemo "Python 3.12 runtime was reported by pymanager, but the executable was not found at $candidate. Do not continue with a fallback runtime."
    }

    return $candidate
}

function Assert-Python312 {
    param([string]$PythonPath)

    $version = & $PythonPath -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"
    if ($LASTEXITCODE -ne 0 -or $version.Trim() -ne "3.12") {
        Fail-MvpDemo "Python 3.12 is required, but $PythonPath reported '$version'. Do not continue with a fallback runtime."
    }
}

if (-not (Test-Path -LiteralPath $Demo)) {
    Fail-MvpDemo "mvp_demo_check.py is missing at $Demo"
}

$python = Resolve-Python312
Assert-Python312 -PythonPath $python

$TestPurpose = $TestPurpose.ToLowerInvariant()
$ReviewStatus = $ReviewStatus.ToLowerInvariant()

$arguments = @($Demo, "--base-url", $BaseUrl, "--device-id", $DeviceId, "--limit", "$Limit")
if (-not [string]::IsNullOrWhiteSpace($Adapter)) {
    $arguments += "--adapter"
    $arguments += $Adapter
}
if (-not [string]::IsNullOrWhiteSpace($ReportFile)) {
    $arguments += "--report-file"
    $arguments += $ReportFile
}
if (-not [string]::IsNullOrWhiteSpace($SupplierName)) {
    $arguments += "--supplier-name"
    $arguments += $SupplierName
}
if (-not [string]::IsNullOrWhiteSpace($HardwareSampleId)) {
    $arguments += "--hardware-sample-id"
    $arguments += $HardwareSampleId
}
if (-not [string]::IsNullOrWhiteSpace($FirmwareVersion)) {
    $arguments += "--firmware-version"
    $arguments += $FirmwareVersion
}
if (-not [string]::IsNullOrWhiteSpace($HardwareNotes)) {
    $arguments += "--hardware-notes"
    $arguments += $HardwareNotes
}
if (-not [string]::IsNullOrWhiteSpace($TestBatchId)) {
    $arguments += "--test-batch-id"
    $arguments += $TestBatchId
}
if (-not [string]::IsNullOrWhiteSpace($TestOperator)) {
    $arguments += "--test-operator"
    $arguments += $TestOperator
}
if (-not [string]::IsNullOrWhiteSpace($TestLocation)) {
    $arguments += "--test-location"
    $arguments += $TestLocation
}
$arguments += "--test-purpose"
$arguments += $TestPurpose
if (-not [string]::IsNullOrWhiteSpace($TestNotes)) {
    $arguments += "--test-notes"
    $arguments += $TestNotes
}
$arguments += "--review-status"
$arguments += $ReviewStatus
if (-not [string]::IsNullOrWhiteSpace($ReviewNotes)) {
    $arguments += "--review-notes"
    $arguments += $ReviewNotes
}

& $python @arguments
exit $LASTEXITCODE
