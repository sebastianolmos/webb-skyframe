param(
    [Parameter(Mandatory = $true)]
    [ValidateSet("prepare", "restore-review", "record-decision", "save-state")]
    [string]$Operation,

    [string]$Month,
    [string]$ArtifactRoot = "downloads/increment-6/actions-artifact",
    [string]$ProductId,
    [ValidateSet("approve", "reject")]
    [string]$Decision,
    [string]$Reviewer = "github-owner",
    [string]$RunId = "",
    [ValidateRange(1, 32)]
    [int]$MaxCandidatesThisRun = 5,
    [ValidateSet("true", "false")]
    [string]$FallbackToPreviousMonth = "true"
)

$ErrorActionPreference = "Stop"
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $repoRoot
$artifact = Join-Path $repoRoot $ArtifactRoot
$stateRoot = Join-Path $repoRoot "downloads/increment-6/sampling-state"
$preparedRoot = Join-Path $repoRoot "downloads/increment-6/prepared"

function Invoke-Checked([string]$Executable, [string[]]$Arguments, [string]$Label) {
    & $Executable @Arguments | Out-Host
    if ($LASTEXITCODE -ne 0) { throw "$Label failed with exit code $LASTEXITCODE." }
}

function Assert-PathWithin([string]$Base, [string]$Target) {
    $root = [IO.Path]::GetFullPath($Base).TrimEnd([IO.Path]::DirectorySeparatorChar) + [IO.Path]::DirectorySeparatorChar
    $fullTarget = [IO.Path]::GetFullPath($Target)
    if (-not $fullTarget.StartsWith($root, [StringComparison]::OrdinalIgnoreCase)) {
        throw "Refusing filesystem operation outside the expected workspace root: $fullTarget"
    }
}

function Invoke-R2([string]$Operation, [string]$Key, [string]$File, [switch]$AllowMissing) {
    $arguments = @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", (Join-Path $repoRoot "scripts/increment-6-r2.ps1"),
              "-Operation", $Operation, "-Key", $Key, "-File", $File)
    if ($AllowMissing) { $arguments += "-AllowMissing" }
    Invoke-Checked "pwsh" $arguments "R2 $Operation $Key"
}

function Copy-ReviewPayload([string]$Root, [string]$CandidateMonth) {
    $candidatePath = Join-Path $Root "candidate.json"
    if (-not (Test-Path -LiteralPath $candidatePath -PathType Leaf)) { throw "Review artifact is missing candidate.json." }
    $candidate = Get-Content -LiteralPath $candidatePath -Raw | ConvertFrom-Json
    if ($candidate.schemaVersion -ne "actions-candidate-review-2") { throw "Review artifact has an unsupported candidate schema." }
    if ($candidate.month -ne $CandidateMonth) { throw "Review month does not match the artifact." }
    if ($ProductId -and $candidate.productId -ne $ProductId) { throw "Review product ID does not match the artifact." }
    $bundleName = [IO.Path]::GetFileName([string]$candidate.bundlePath)
    if (-not $bundleName -or $bundleName -eq "." -or $bundleName -eq "..") { throw "Invalid bundle path in review artifact." }
    $artifactBundle = Join-Path $Root (Join-Path "prepared" (Join-Path $CandidateMonth $bundleName))
    if (-not (Test-Path -LiteralPath (Join-Path $artifactBundle "observation.json") -PathType Leaf)) {
        throw "Review artifact does not contain the complete prepared bundle."
    }
    $targetMonth = Join-Path $preparedRoot $CandidateMonth
    New-Item -ItemType Directory -Force -Path $targetMonth | Out-Null
    $targetBundle = Join-Path $targetMonth $bundleName
    Assert-PathWithin $preparedRoot $targetBundle
    if (Test-Path -LiteralPath $targetBundle) { Remove-Item -LiteralPath $targetBundle -Recurse -Force }
    Copy-Item -LiteralPath $artifactBundle -Destination $targetBundle -Recurse

    $artifactState = Join-Path $Root (Join-Path "sampling-state" $CandidateMonth)
    if (-not (Test-Path -LiteralPath $artifactState -PathType Container)) { throw "Review artifact has no sampler state." }
    $targetState = Join-Path $stateRoot $CandidateMonth
    New-Item -ItemType Directory -Force -Path $targetState | Out-Null
    foreach ($name in @("state.json", "outcomes.jsonl")) {
        $source = Join-Path $artifactState $name
        if (-not (Test-Path -LiteralPath $source -PathType Leaf)) { throw "Review artifact is missing $name." }
        Copy-Item -LiteralPath $source -Destination (Join-Path $targetState $name) -Force
    }
    return $candidate
}

function Save-MonthState([string]$CandidateMonth) {
    $monthState = Join-Path $stateRoot $CandidateMonth
    Invoke-R2 "put" "collector/checkpoints/$CandidateMonth/state.json" (Join-Path $monthState "state.json")
    Invoke-R2 "put" "collector/outcomes/$CandidateMonth.jsonl" (Join-Path $monthState "outcomes.jsonl")
}

if ($Operation -eq "prepare") {
    if ($Month -notmatch '^\d{4}-(0[1-9]|1[0-2])$') { throw "Provide --Month in YYYY-MM format." }
    $runRoot = Join-Path $repoRoot "downloads/increment-6/actions-artifact"
    Assert-PathWithin (Join-Path $repoRoot "downloads/increment-6") $runRoot
    if (Test-Path -LiteralPath $runRoot) { Remove-Item -LiteralPath $runRoot -Recurse -Force }
    $null = New-Item -ItemType Directory -Force -Path $runRoot
    $baseManifests = Join-Path $runRoot "base-catalog/manifests"
    $pointerPath = Join-Path $runRoot "base-catalog/published.json"
    Invoke-R2 "get" "catalog/published.json" $pointerPath
    $pointer = Get-Content -LiteralPath $pointerPath -Raw | ConvertFrom-Json
    if ($pointer.schemaVersion -ne "published-pointer-1" -or $pointer.manifestKey -notmatch '^catalog/[a-f0-9]{64}\.json$') {
        throw "Remote catalog pointer is invalid."
    }
    $manifestPath = Join-Path $baseManifests ($pointer.manifestKey -split "/")[-1]
    Invoke-R2 "get" ([string]$pointer.manifestKey) $manifestPath
    $manifestHash = (Get-FileHash -LiteralPath $manifestPath -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($manifestHash -ne [string]$pointer.manifestSha256) { throw "Remote catalog manifest digest does not match its pointer." }

    function Find-PendingCandidate([string]$CandidateMonth) {
        $monthState = Join-Path $stateRoot $CandidateMonth
        New-Item -ItemType Directory -Force -Path $monthState | Out-Null
        Invoke-R2 "get" "collector/checkpoints/$CandidateMonth/state.json" (Join-Path $monthState "state.json") -AllowMissing
        $outcomesPath = Join-Path $monthState "outcomes.jsonl"
        Invoke-R2 "get" "collector/outcomes/$CandidateMonth.jsonl" $outcomesPath -AllowMissing
        if (-not (Test-Path -LiteralPath $outcomesPath -PathType Leaf)) {
            New-Item -ItemType File -Path $outcomesPath | Out-Null
        }

        Invoke-Checked "python" @("scripts/count-mast-month.py", "--month", $CandidateMonth, "--timeout-seconds", "90") "MAST monthly inventory for $CandidateMonth"
        Invoke-Checked "python" @("scripts/sample-mast-month.py", "--month", $CandidateMonth, "--total-per-month", "5000", "--target", "1",
                                    "--max-candidates-this-run", "$MaxCandidatesThisRun", "--max-minutes-this-run", "25",
                                    "--active-manifest", $manifestPath, "--prepare-one-new") "Bounded candidate preparation for $CandidateMonth"

        $rows = @(Get-Content -LiteralPath $outcomesPath | Where-Object { $_.Trim() } | ForEach-Object { $_ | ConvertFrom-Json })
        $pending = @()
        foreach ($row in $rows) {
            if ($row.status -ne "pending-review" -or -not $row.bundle) { continue }
            $rowBundle = [IO.Path]::GetFullPath((Join-Path $repoRoot ([string]$row.bundle)))
            if (Test-Path -LiteralPath (Join-Path $rowBundle "observation.json") -PathType Leaf) { $pending += $row }
        }
        if ($pending.Count -gt 0) { return $pending[-1] }
        return $null
    }

    $selectedMonth = $Month
    $candidate = Find-PendingCandidate $selectedMonth
    $shouldFallback = $FallbackToPreviousMonth -eq "true"
    if (-not $candidate -and $shouldFallback) {
        $previousMonth = ([datetime]::ParseExact("$Month-01", "yyyy-MM-dd", [Globalization.CultureInfo]::InvariantCulture)).AddMonths(-1).ToString("yyyy-MM")
        Write-Host "No hay candidata elegible en $Month; buscando una en $previousMonth (UTC)."
        $candidate = Find-PendingCandidate $previousMonth
        if ($candidate) { $selectedMonth = $previousMonth }
    }
    if (-not $candidate) {
        $monthMessage = if ($shouldFallback) { "$Month or its previous month" } else { $Month }
        throw "No visually eligible candidate was prepared in $monthMessage after at most $MaxCandidatesThisRun candidate attempts per month."
    }

    $monthState = Join-Path $stateRoot $selectedMonth
    $outcomesPath = Join-Path $monthState "outcomes.jsonl"
    $bundlePath = [string]$candidate.bundle
    $bundleFullPath = [IO.Path]::GetFullPath((Join-Path $repoRoot $bundlePath))
    $allowedRoot = [IO.Path]::GetFullPath((Join-Path $preparedRoot $selectedMonth)).TrimEnd([IO.Path]::DirectorySeparatorChar) + [IO.Path]::DirectorySeparatorChar
    if (-not $bundleFullPath.StartsWith($allowedRoot, [StringComparison]::OrdinalIgnoreCase)) { throw "Candidate bundle escaped its month preparation directory." }
    $renderReceiptPath = Join-Path $bundleFullPath "render-receipt.json"
    if (-not (Test-Path -LiteralPath $renderReceiptPath -PathType Leaf)) { throw "Candidate bundle is missing render-receipt.json." }
    $renderReceipt = Get-Content -LiteralPath $renderReceiptPath -Raw | ConvertFrom-Json
    $renderVersionsPath = Join-Path $repoRoot "scripts/render-versions.json"
    $expectedRenderVersion = [string](Get-Content -LiteralPath $renderVersionsPath -Raw | ConvertFrom-Json).realCard
    if ($renderReceipt.result -ne "PASS" -or $renderReceipt.renderVersion -ne $expectedRenderVersion) {
        throw "Candidate preview renderer '$($renderReceipt.renderVersion)' does not match required renderer '$expectedRenderVersion'."
    }
    $bundleName = Split-Path -Leaf $bundleFullPath
    $payloadPrepared = Join-Path $runRoot (Join-Path "prepared" $selectedMonth)
    New-Item -ItemType Directory -Force -Path $payloadPrepared | Out-Null
    Copy-Item -LiteralPath $bundleFullPath -Destination (Join-Path $payloadPrepared $bundleName) -Recurse
    $payloadState = Join-Path $runRoot (Join-Path "sampling-state" $selectedMonth)
    New-Item -ItemType Directory -Force -Path $payloadState | Out-Null
    Copy-Item -LiteralPath (Join-Path $monthState "state.json") -Destination $payloadState -Force
    Copy-Item -LiteralPath $outcomesPath -Destination $payloadState -Force
    $candidateRecord = @{
        schemaVersion = "actions-candidate-review-2"
        runId = $RunId
        sourceRevision = [string]$env:GITHUB_SHA
        renderVersion = [string]$renderReceipt.renderVersion
        month = $selectedMonth
        productId = [string]$candidate.productId
        dataURI = [string]$candidate.dataURI
        candidateKey = [string]$candidate.candidateKey
        bundlePath = $bundlePath
        baseGeneration = [string]$pointer.generation
        basePointerSha256 = (Get-FileHash -LiteralPath $pointerPath -Algorithm SHA256).Hash.ToLowerInvariant()
        sourcePhoto = "prepared/$selectedMonth/$bundleName/photo-1024.png"
        renderedCardPng = "prepared/$selectedMonth/$bundleName/real-card.png"
        renderedCardSvg = "prepared/$selectedMonth/$bundleName/real-card.svg"
    }
    $candidatePath = Join-Path $runRoot "candidate.json"
    $candidateRecord | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $candidatePath -Encoding utf8
    "month=$selectedMonth" | Add-Content -LiteralPath $env:GITHUB_OUTPUT -Encoding utf8
    "product_id=$($candidateRecord.productId)" | Add-Content -LiteralPath $env:GITHUB_OUTPUT -Encoding utf8
    "render_version=$($candidateRecord.renderVersion)" | Add-Content -LiteralPath $env:GITHUB_OUTPUT -Encoding utf8
    "source_revision=$($candidateRecord.sourceRevision)" | Add-Content -LiteralPath $env:GITHUB_OUTPUT -Encoding utf8
    "artifact_root=downloads/increment-6/actions-artifact" | Add-Content -LiteralPath $env:GITHUB_OUTPUT -Encoding utf8
    exit 0
}

if ($Operation -eq "save-state") {
    if (-not $Month) { throw "Month is required to persist collector state." }
    Save-MonthState $Month
    exit 0
}

if ($Operation -in @("restore-review", "record-decision")) {
    if (-not $Month -or -not $ProductId) { throw "Month and ProductId are required for review operations." }
    $candidate = Copy-ReviewPayload $artifact $Month
    if ($Decision) {
        $reason = if ($Decision -eq "reject") { "Owner rejected the Actions preview." } else { "Owner approved the Actions preview." }
        Invoke-Checked "python" @("scripts/review-mast-month.py", "--month", $Month, "--product-id", $ProductId,
                                    "--decision", $Decision, "--reviewer", $Reviewer, "--reason", $reason) "Owner review journal update"
        if ($Operation -eq "record-decision") { Save-MonthState $Month }
    }
    "bundle_path=$($candidate.bundlePath)" | Add-Content -LiteralPath $env:GITHUB_OUTPUT -Encoding utf8
    exit 0
}
