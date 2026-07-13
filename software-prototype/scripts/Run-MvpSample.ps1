param(
    [string]$SupplierName = "",
    [string]$HardwareSampleId = "",
    [string]$FirmwareVersion = "",
    [string]$TestBatchId = "",
    [string]$HardwareNotes = "",
    [string]$TestOperator = "",
    [string]$TestLocation = "",
    [ValidateSet("supplier_sample", "regression", "comparison", "other")]
    [string]$TestPurpose = "supplier_sample",
    [string]$TestNotes = "",
    [ValidateSet("not_flagged", "needs_review")]
    [string]$ReviewStatus = "not_flagged",
    [string]$ReviewNotes = "",
    [string]$ReportsDir = "",
    [string]$ComparisonFile = "",
    [string]$BaseUrl = "http://127.0.0.1:8787",
    [switch]$OpenBrowser,
    [switch]$UpdateComparison
)

$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
$StartMvpDemo = Join-Path $PSScriptRoot "Start-MvpDemo.ps1"
$CompareMvpReports = Join-Path $PSScriptRoot "Compare-MvpReports.ps1"

if ([string]::IsNullOrWhiteSpace($ReportsDir)) {
    $ReportsDir = Join-Path $Root "runtime-data\mvp-reports"
}
if ([string]::IsNullOrWhiteSpace($ComparisonFile)) {
    $ComparisonFile = Join-Path $Root "runtime-data\mvp-report-comparison.csv"
}

function Fail-MvpSample {
    param([string]$Message)

    Write-Error "MVP sample run failed: $Message"
    exit 1
}

function ConvertTo-ReportPart {
    param(
        [string]$Value,
        [string]$Fallback
    )

    $text = $Value.Trim()
    if ([string]::IsNullOrWhiteSpace($text)) {
        $text = $Fallback
    }

    foreach ($invalidChar in [IO.Path]::GetInvalidFileNameChars()) {
        $text = $text.Replace($invalidChar, "-")
    }
    $text = [regex]::Replace($text, "\s+", "-")
    $text = [regex]::Replace($text, "-+", "-").Trim("-")

    if ([string]::IsNullOrWhiteSpace($text)) {
        return $Fallback
    }

    return $text.ToLowerInvariant()
}

if ([string]::IsNullOrWhiteSpace($SupplierName)) {
    Fail-MvpSample "SupplierName is required for traceable sample reports."
}

if ([string]::IsNullOrWhiteSpace($HardwareSampleId)) {
    Fail-MvpSample "HardwareSampleId is required for traceable sample reports."
}

if ([string]::IsNullOrWhiteSpace($TestOperator)) {
    Fail-MvpSample "TestOperator is required for traceable sample reports."
}

if ($TestPurpose -eq "other" -and [string]::IsNullOrWhiteSpace($TestNotes)) {
    Fail-MvpSample "TestNotes is required when TestPurpose is other."
}

if ($ReviewStatus -eq "needs_review" -and [string]::IsNullOrWhiteSpace($ReviewNotes)) {
    Fail-MvpSample "ReviewNotes is required when ReviewStatus is needs_review."
}

if (-not (Test-Path -LiteralPath $StartMvpDemo)) {
    Fail-MvpSample "Start-MvpDemo.ps1 is missing at $StartMvpDemo"
}

if ($UpdateComparison -and -not (Test-Path -LiteralPath $CompareMvpReports)) {
    Fail-MvpSample "Compare-MvpReports.ps1 is missing at $CompareMvpReports"
}

New-Item -ItemType Directory -Force -Path $ReportsDir | Out-Null

$timestamp = Get-Date -Format "yyyyMMdd-HHmmss"
$supplierPart = ConvertTo-ReportPart -Value $SupplierName -Fallback "supplier"
$samplePart = ConvertTo-ReportPart -Value $HardwareSampleId -Fallback "sample"
$firmwarePart = ConvertTo-ReportPart -Value $FirmwareVersion -Fallback ""

$nameParts = @($timestamp, $supplierPart, $samplePart)
if (-not [string]::IsNullOrWhiteSpace($firmwarePart)) {
    $nameParts += $firmwarePart
}

$baseName = ($nameParts -join "-")
$reportFile = Join-Path $ReportsDir "$baseName.json"
$copyIndex = 2
while (Test-Path -LiteralPath $reportFile) {
    $reportFile = Join-Path $ReportsDir "$baseName-$copyIndex.json"
    $copyIndex += 1
}

if ($OpenBrowser) {
    & $StartMvpDemo `
        -OpenBrowser `
        -BaseUrl $BaseUrl `
        -ReportFile $reportFile `
        -SupplierName $SupplierName `
        -HardwareSampleId $HardwareSampleId `
        -FirmwareVersion $FirmwareVersion `
        -TestBatchId $TestBatchId `
        -HardwareNotes $HardwareNotes `
        -TestOperator $TestOperator `
        -TestLocation $TestLocation `
        -TestPurpose $TestPurpose `
        -TestNotes $TestNotes `
        -ReviewStatus $ReviewStatus `
        -ReviewNotes $ReviewNotes
}
else {
    & $StartMvpDemo `
        -BaseUrl $BaseUrl `
        -ReportFile $reportFile `
        -SupplierName $SupplierName `
        -HardwareSampleId $HardwareSampleId `
        -FirmwareVersion $FirmwareVersion `
        -TestBatchId $TestBatchId `
        -HardwareNotes $HardwareNotes `
        -TestOperator $TestOperator `
        -TestLocation $TestLocation `
        -TestPurpose $TestPurpose `
        -TestNotes $TestNotes `
        -ReviewStatus $ReviewStatus `
        -ReviewNotes $ReviewNotes
}
if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}

Write-Host ""
Write-Host "MVP sample report:"
Write-Host $reportFile
Write-Host ""
if ($UpdateComparison) {
    & $CompareMvpReports `
        -ReportsDir $ReportsDir `
        -Format csv `
        -OutputFile $ComparisonFile
    if ($LASTEXITCODE -ne 0) {
        exit $LASTEXITCODE
    }

    Write-Host "MVP comparison report:"
    Write-Host $ComparisonFile
}
else {
    Write-Host "Compare all sample reports:"
    Write-Host "powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$PSScriptRoot\Compare-MvpReports.ps1`" -ReportsDir `"$ReportsDir`" -Format csv"
}
