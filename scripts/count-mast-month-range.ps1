param(
    [Parameter(Mandatory = $true)]
    [string]$StartMonth,

    [Parameter(Mandatory = $true)]
    [string]$EndMonth,

    [int]$PageSize = 250,
    [int]$ProductBatchSize = 100,
    [int]$TimeoutSeconds = 90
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

if ($PageSize -lt 1 -or $ProductBatchSize -lt 1 -or $TimeoutSeconds -lt 1) {
    throw "PageSize, ProductBatchSize and TimeoutSeconds must be positive integers."
}

$firstMonth = ConvertTo-MonthStart $StartMonth "StartMonth"
$lastMonth = ConvertTo-MonthStart $EndMonth "EndMonth"
if ($firstMonth -gt $lastMonth) {
    throw "StartMonth must be earlier than or equal to EndMonth."
}

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$python = Join-Path $repoRoot ".venv\Scripts\python.exe"
$countScript = Join-Path $PSScriptRoot "count-mast-month.py"
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw "Repository virtual environment Python was not found: $python"
}
if (-not (Test-Path -LiteralPath $countScript -PathType Leaf)) {
    throw "Monthly inventory script was not found: $countScript"
}

Push-Location $repoRoot
try {
    for ($month = $firstMonth; $month -le $lastMonth; $month = $month.AddMonths(1)) {
        $monthText = $month.ToString("yyyy-MM", [Globalization.CultureInfo]::InvariantCulture)
        Write-Host "`n=== Counting MAST products for $monthText ==="
        & $python $countScript --month $monthText --page-size $PageSize --product-batch-size $ProductBatchSize --timeout-seconds $TimeoutSeconds
        if ($LASTEXITCODE -ne 0) {
            throw "Monthly inventory failed for $monthText (exit code $LASTEXITCODE). Later months were not started."
        }
    }
}
finally {
    Pop-Location
}

Write-Host "Completed monthly product inventory from $StartMonth through $EndMonth, inclusive."
