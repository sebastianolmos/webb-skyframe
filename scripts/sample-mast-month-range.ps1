param(
    [Parameter(Mandatory = $true)]
    [string]$StartMonth,

    [Parameter(Mandatory = $true)]
    [string]$EndMonth,

    [Parameter(Mandatory = $true)]
    [ValidateRange(1, 1000000)]
    [int]$TotalPerMonth,

    [Parameter(Mandatory = $true)]
    [ValidateRange(1, 1000000)]
    [int]$TargetPerMonth,

    [ValidateRange(1, 1000000)]
    [int]$MaxCandidatesThisRun = 50,

    [ValidateRange(0.1, 1000000)]
    [double]$MaxMinutesThisRun = 30,

    [ValidateRange(1, 1000000)]
    [int]$TimeoutSeconds = 90,

    [switch]$RetryFailed
)

$ErrorActionPreference = "Stop"

function ConvertTo-MonthStart([string]$Value, [string]$ParameterName) {
    $parsed = [datetime]::MinValue
    $valid = [datetime]::TryParseExact(
        $Value,
        "yyyy-MM",
        [Globalization.CultureInfo]::InvariantCulture,
        [Globalization.DateTimeStyles]::None,
        [ref]$parsed
    )
    if (-not $valid) {
        throw "$ParameterName must use a real YYYY-MM month; received '$Value'."
    }
    return [datetime]::new($parsed.Year, $parsed.Month, 1)
}

if ($TargetPerMonth -gt $TotalPerMonth) {
    throw "TargetPerMonth must be less than or equal to TotalPerMonth."
}

$firstMonth = ConvertTo-MonthStart $StartMonth "StartMonth"
$lastMonth = ConvertTo-MonthStart $EndMonth "EndMonth"
if ($firstMonth -gt $lastMonth) {
    throw "StartMonth must be earlier than or equal to EndMonth."
}

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$python = Join-Path $repoRoot ".venv\Scripts\python.exe"
$sampleScript = Join-Path $PSScriptRoot "sample-mast-month.py"
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw "Repository virtual environment Python was not found: $python"
}
if (-not (Test-Path -LiteralPath $sampleScript -PathType Leaf)) {
    throw "Monthly sampling script was not found: $sampleScript"
}

Push-Location $repoRoot
try {
    for ($month = $firstMonth; $month -le $lastMonth; $month = $month.AddMonths(1)) {
        $monthText = $month.ToString("yyyy-MM", [Globalization.CultureInfo]::InvariantCulture)
        Write-Host "`n=== Sampling MAST products for $monthText ==="

        $pythonArgs = @(
            $sampleScript,
            "--month", $monthText,
            "--total-per-month", $TotalPerMonth,
            "--target", $TargetPerMonth,
            "--max-candidates-this-run", $MaxCandidatesThisRun,
            "--max-minutes-this-run", $MaxMinutesThisRun,
            "--timeout-seconds", $TimeoutSeconds
        )
        if ($RetryFailed) {
            $pythonArgs += "--retry-failed"
        }

        & $python @pythonArgs
        if ($LASTEXITCODE -ne 0) {
            throw "Monthly sampling failed for $monthText (exit code $LASTEXITCODE). Later months were not started."
        }
    }
}
finally {
    Pop-Location
}

Write-Host "Completed monthly sampling from $StartMonth through $EndMonth, inclusive."
