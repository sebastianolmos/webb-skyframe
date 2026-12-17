param(
    [string]$Generation = "",
    [string]$RenderVersion = ""
)

$ErrorActionPreference = "Stop"
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $repoRoot
if (-not $RenderVersion) {
    $RenderVersion = [string](Get-Content -LiteralPath (Join-Path $repoRoot "scripts/render-versions.json") -Raw | ConvertFrom-Json).realCard
}
$downloadsRoot = Join-Path $repoRoot "downloads\increment-6"
$stamp = [DateTime]::UtcNow.ToString("yyyyMMddTHHmmssZ").ToLowerInvariant()
if (-not $Generation) { $Generation = "published-render-$stamp" }
if ($Generation -notmatch '^[a-z0-9][a-z0-9._-]{0,99}$') { throw "Invalid catalog generation ID: $Generation" }
if ($RenderVersion.Length -lt 1 -or $RenderVersion.Length -gt 100) { throw "Invalid renderer version." }

$baseDirectory = Join-Path $downloadsRoot "render-base-$Generation"
$packageDirectory = Join-Path $downloadsRoot "catalog-$Generation"
foreach ($directory in @($baseDirectory, $packageDirectory)) {
    if (Test-Path -LiteralPath $directory) { throw "Refusing to overwrite existing output: $directory" }
}
$pointerPath = Join-Path $baseDirectory "published.json"
$manifestDirectory = Join-Path $baseDirectory "manifests"
New-Item -ItemType Directory -Force -Path $manifestDirectory | Out-Null
$wranglerName = if ([IO.Path]::DirectorySeparatorChar -eq '\') { "wrangler.cmd" } else { "wrangler" }
$wrangler = Join-Path $repoRoot (Join-Path "worker" (Join-Path "node_modules" (Join-Path ".bin" $wranglerName)))
if (-not (Test-Path -LiteralPath $wrangler -PathType Leaf)) { throw "Wrangler is missing; install worker dependencies first." }

function Get-R2Object([string]$Key, [string]$Destination) {
    $parent = Split-Path -Parent $Destination
    New-Item -ItemType Directory -Force -Path $parent | Out-Null
    $output = & $wrangler r2 object get "webb-skyframe-bucket/$Key" --remote --file $Destination 2>&1
    if ($LASTEXITCODE -ne 0) {
        $output | Out-Host
        throw "Could not read the remote catalog object: $Key"
    }
    if (-not (Test-Path -LiteralPath $Destination -PathType Leaf)) { throw "R2 returned no local object for $Key." }
}

Get-R2Object "catalog/published.json" $pointerPath
$pointer = Get-Content -LiteralPath $pointerPath -Raw | ConvertFrom-Json
if ($pointer.schemaVersion -ne "published-pointer-1" -or
    $pointer.manifestKey -notmatch '^catalog/[a-f0-9]{64}\.json$' -or
    $pointer.manifestSha256 -ne ($pointer.manifestKey -replace '^catalog/|\.json$', '')) {
    throw "Remote catalog pointer failed validation."
}
$manifestPath = Join-Path $manifestDirectory (($pointer.manifestKey -split '/')[-1])
Get-R2Object ([string]$pointer.manifestKey) $manifestPath
$manifestSha = (Get-FileHash -LiteralPath $manifestPath -Algorithm SHA256).Hash.ToLowerInvariant()
if ($manifestSha -ne $pointer.manifestSha256) { throw "Remote catalog manifest digest does not match its pointer." }
$manifest = Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json
if ($manifest.schemaVersion -ne "published-catalog-1" -or
    $manifest.generation -ne $pointer.generation -or
    $manifest.renderVersion -eq $RenderVersion -or
    $manifest.entries.Count -lt 1) {
    throw "Remote catalog manifest failed renderer-version migration checks."
}

$currentPointerPath = Join-Path $baseDirectory "pointer-recheck.json"
Get-R2Object "catalog/published.json" $currentPointerPath
$currentPointerSha = (Get-FileHash -LiteralPath $currentPointerPath -Algorithm SHA256).Hash.ToLowerInvariant()
$basePointerSha = (Get-FileHash -LiteralPath $pointerPath -Algorithm SHA256).Hash.ToLowerInvariant()
Remove-Item -LiteralPath $currentPointerPath
if ($currentPointerSha -ne $basePointerSha) { throw "The active catalog changed while observations were being downloaded; package was not built." }

$python = Join-Path $repoRoot ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) { $python = "python" }
& $python "scripts/prepare_render_version_catalog.py" `
    --base-directory $baseDirectory `
    --output $packageDirectory `
    --generation $Generation `
    --render-version $RenderVersion
if ($LASTEXITCODE -ne 0) { throw "Renderer-version catalog package preparation failed." }
