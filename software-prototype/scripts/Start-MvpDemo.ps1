param(
    [switch]$OpenBrowser,
    [string]$BaseUrl = "http://127.0.0.1:8787",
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
$StartPrototype = Join-Path $PSScriptRoot "Start-Prototype.ps1"
$RunMvpDemo = Join-Path $PSScriptRoot "Run-MvpDemo.ps1"
$DefaultReportFile = Join-Path $Root "runtime-data\mvp-demo-report.json"

function Fail-MvpDemoStartup {
    param([string]$Message)

    Write-Error "MVP demo startup failed: $Message"
    exit 1
}

if (-not (Test-Path -LiteralPath $StartPrototype)) {
    Fail-MvpDemoStartup "Start-Prototype.ps1 is missing at $StartPrototype"
}

if (-not (Test-Path -LiteralPath $RunMvpDemo)) {
    Fail-MvpDemoStartup "Run-MvpDemo.ps1 is missing at $RunMvpDemo"
}

if ([string]::IsNullOrWhiteSpace($ReportFile)) {
    $ReportFile = $DefaultReportFile
}

& $StartPrototype -NoSmoke
if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}

& $RunMvpDemo `
    -BaseUrl $BaseUrl `
    -ReportFile $ReportFile `
    -SupplierName $SupplierName `
    -HardwareSampleId $HardwareSampleId `
    -FirmwareVersion $FirmwareVersion `
    -HardwareNotes $HardwareNotes `
    -TestBatchId $TestBatchId `
    -TestOperator $TestOperator `
    -TestLocation $TestLocation `
    -TestPurpose $TestPurpose `
    -TestNotes $TestNotes `
    -ReviewStatus $ReviewStatus `
    -ReviewNotes $ReviewNotes
if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}

$frontendUrl = "$BaseUrl/index.html"
Write-Host ""
Write-Host "MVP demo is ready:"
Write-Host $frontendUrl
Write-Host ""
Write-Host "MVP demo report:"
Write-Host $ReportFile
Write-Host ""
Write-Host "Checked scenarios:"
Write-Host "- readiness visibility"
Write-Host "- homecoming wake"
Write-Host "- companion chat"
Write-Host "- reminder creation"
Write-Host "- memory privacy"
Write-Host ""

if ($OpenBrowser) {
    Start-Process $frontendUrl
}
