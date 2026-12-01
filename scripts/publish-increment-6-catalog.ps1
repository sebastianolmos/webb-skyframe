param(
    [Parameter(Mandatory = $true)]
    [string]$PackageDirectory,

    [switch]$ConfirmWorkerManifestLimitDeployed,
    [switch]$ConfirmRemoteWrite,
    [switch]$SkipExistingDependencyReadback,
    [switch]$UseS3Api
)

$ErrorActionPreference = "Stop"
if (-not $ConfirmRemoteWrite) {
    throw "Remote R2 writes are disabled unless -ConfirmRemoteWrite is supplied after reviewing the package receipt."
}
if (-not $ConfirmWorkerManifestLimitDeployed) {
    throw "Deploy the Worker with its 4 MB manifest limit first, then pass -ConfirmWorkerManifestLimitDeployed."
}

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$packageRoot = [IO.Path]::GetFullPath((Join-Path $repoRoot $PackageDirectory))
$downloadsRoot = [IO.Path]::GetFullPath((Join-Path (Join-Path $repoRoot "downloads") "increment-6")).TrimEnd([IO.Path]::DirectorySeparatorChar) + [IO.Path]::DirectorySeparatorChar
if (-not $packageRoot.StartsWith($downloadsRoot, [StringComparison]::OrdinalIgnoreCase)) {
    throw "Catalog package must stay under downloads/increment-6: $packageRoot"
}

$receiptPath = Join-Path $packageRoot "preparation-receipt.json"
$pointerPath = Join-Path $packageRoot "published.json"
if (-not (Test-Path -LiteralPath $receiptPath -PathType Leaf) -or -not (Test-Path -LiteralPath $pointerPath -PathType Leaf)) {
    throw "Catalog package is missing its receipt or published.json pointer."
}
$receipt = Get-Content -LiteralPath $receiptPath -Raw | ConvertFrom-Json
$pointer = Get-Content -LiteralPath $pointerPath -Raw | ConvertFrom-Json
if ($receipt.result -ne "PASS" -or $receipt.mode -ne "local package only; no remote R2 writes" -or
    $receipt.generation -ne $pointer.generation -or $receipt.manifestKey -ne $pointer.manifestKey -or
    $receipt.manifestSha256 -ne $pointer.manifestSha256 -or $pointer.schemaVersion -ne "published-pointer-1") {
    throw "Package receipt and publication pointer do not agree."
}
if ($receipt.newObjectCount -ne $receipt.newObjects.Count) {
    throw "Receipt object count does not match its staged object list."
}
if ($receipt.newObjectCount -ne ([int]$receipt.newEntries * 4) -or $receipt.entries.Count -ne $receipt.newEntries) {
    throw "Each new catalog entry must contribute exactly the four approved resources and a source record."
}

$manifestPath = Join-Path $packageRoot (Join-Path "manifests" (($pointer.manifestKey -split "/")[-1]))
$objectsRoot = Join-Path $packageRoot "objects"
if (-not (Test-Path -LiteralPath $manifestPath -PathType Leaf)) { throw "Catalog manifest is missing: $manifestPath" }
$manifestItem = Get-Item -LiteralPath $manifestPath
$manifestSha = (Get-FileHash -LiteralPath $manifestPath -Algorithm SHA256).Hash.ToLowerInvariant()
if ($manifestItem.Length -gt 4000000 -or $manifestSha -ne $pointer.manifestSha256) {
    throw "Manifest exceeds the Worker limit or does not match the pointer digest."
}
$manifest = Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json
if ($manifest.schemaVersion -ne "published-catalog-1" -or $manifest.generation -ne $pointer.generation -or
    $manifest.entries.Count -ne $receipt.entryCount -or $manifest.entries.Count -gt 5000) {
    throw "Catalog manifest failed basic schema/count validation."
}

$stagedByKey = @{}
foreach ($item in $receipt.newObjects) {
    if ($item.key -notmatch '^(observation|photo|sky|orbit)/[a-z0-9][a-z0-9_-]{0,99}/[a-f0-9]{64}/[A-Za-z0-9._-]{1,80}$') {
        throw "Invalid staged object key in receipt: $($item.key)"
    }
    if ($stagedByKey.ContainsKey([string]$item.key)) { throw "Duplicate staged object key: $($item.key)" }
    $stagedByKey[[string]$item.key] = $item
}
foreach ($entry in $manifest.entries) {
    foreach ($kind in @("observation", "photo", "sky", "orbit")) {
        $key = [string]$entry.objectKeys.$kind
        $digest = $entry.digests.$kind
        if ($key -notmatch "^$kind/$([regex]::Escape([string]$entry.id))/$($digest.sha256)/[A-Za-z0-9._-]{1,80}$") {
            throw "Invalid $kind object key for catalog entry $($entry.id)."
        }
        if ($stagedByKey.ContainsKey($key)) {
            if ([int64]$digest.bytes -ne [int64]$stagedByKey[$key].bytes -or [string]$digest.sha256 -ne [string]$stagedByKey[$key].sha256) {
                throw "Manifest and receipt disagree about staged object $key."
            }
        }
    }
}

$workerRoot = Join-Path $repoRoot "worker"
$isWindowsHost = [IO.Path]::DirectorySeparatorChar -eq '\'
$wranglerName = if ($isWindowsHost) { "wrangler.cmd" } else { "wrangler" }
$wrangler = Join-Path $workerRoot (Join-Path "node_modules" (Join-Path ".bin" $wranglerName))
$r2Helper = Join-Path $PSScriptRoot "increment-6-r2-object.py"
if ($UseS3Api) {
    if (-not (Test-Path -LiteralPath $r2Helper -PathType Leaf)) { throw "R2 S3 helper is missing: $r2Helper" }
} elseif (-not (Test-Path -LiteralPath $wrangler -PathType Leaf)) {
    throw "Wrangler is not installed. Run npm install from worker/."
}
$bucket = "webb-skyframe-bucket"
if ($env:WEBB_SKYFRAME_R2_BUCKET) { $bucket = $env:WEBB_SKYFRAME_R2_BUCKET }
$tempRoot = if ($env:TEMP) { $env:TEMP } elseif ($env:RUNNER_TEMP) { $env:RUNNER_TEMP } else { [IO.Path]::GetTempPath() }
$verificationPath = Join-Path $tempRoot ("webb-skyframe-increment-6-r2-" + [Guid]::NewGuid().ToString("N") + ".tmp")
$lockPath = Join-Path $packageRoot ".remote-publish.lock"
$lockCreated = $false
$remoteChecked = 0
$publishedBytes = 0L

function Get-RemoteObject([string]$key) {
    if (Test-Path -LiteralPath $verificationPath) { Remove-Item -LiteralPath $verificationPath }
    if ($UseS3Api) {
        # The helper prints a PASS JSON record. Send it to the host, not the
        # function output stream: callers expect only the downloaded FileInfo.
        & python $r2Helper get --key $key --file $verificationPath | Out-Host
    } else {
        & $wrangler r2 object get "$bucket/$key" --remote --file $verificationPath | Out-Host
    }
    if ($LASTEXITCODE -ne 0) { throw "Remote R2 object is missing or could not be read: $key" }
    return Get-Item -LiteralPath $verificationPath
}

function Put-RemoteObject([string]$key, [string]$sourcePath, [string]$contentType) {
    if ($UseS3Api) {
        & python $r2Helper put --key $key --file $sourcePath --content-type $contentType
    } else {
        & $wrangler r2 object put "$bucket/$key" --remote --file $sourcePath --content-type $contentType | Out-Host
    }
    if ($LASTEXITCODE -ne 0) { throw "Remote R2 upload failed: $key" }
}

function Verify-RemoteObject([string]$key, [int64]$expectedBytes, [string]$expectedSha) {
    $item = Get-RemoteObject $key
    $actualSha = (Get-FileHash -LiteralPath $verificationPath -Algorithm SHA256).Hash.ToLowerInvariant()
    if ([int64]$item.Length -ne $expectedBytes -or $actualSha -ne $expectedSha) {
        throw "Remote R2 size/digest mismatch for ${key}: expected $expectedBytes bytes/$expectedSha; got $($item.Length) bytes/$actualSha."
    }
    $script:remoteChecked++
    $script:publishedBytes += $item.Length
}

try {
    $lockStream = [System.IO.File]::Open($lockPath, [System.IO.FileMode]::CreateNew, [System.IO.FileAccess]::Write, [System.IO.FileShare]::None)
    $lockCreated = $true
    $lockText = "pid=$PID`nstarted=$([DateTime]::UtcNow.ToString('o'))`n"
    $lockBytes = [Text.Encoding]::UTF8.GetBytes($lockText)
    $lockStream.Write($lockBytes, 0, $lockBytes.Length)
    $lockStream.Dispose()

    # Refuse to replace a newer or unexpected catalog generation.
    $null = Get-RemoteObject "catalog/published.json"
    $remotePointer = Get-Content -LiteralPath $verificationPath -Raw | ConvertFrom-Json
    $remotePointerSha = (Get-FileHash -LiteralPath $verificationPath -Algorithm SHA256).Hash.ToLowerInvariant()
    $pointerSha = (Get-FileHash -LiteralPath $pointerPath -Algorithm SHA256).Hash.ToLowerInvariant()
    $alreadyPublished = ($remotePointerSha -eq $pointerSha)
    if (-not $alreadyPublished -and $remotePointerSha -ne [string]$receipt.basePointerSha256) {
        throw "Remote catalog pointer changed from the package baseline. Expected generation $($receipt.baseGeneration); found $($remotePointer.generation). No catalog objects were written."
    }
    if (-not $alreadyPublished -and $remotePointer.generation -ne $receipt.baseGeneration) {
        throw "Remote pointer generation does not match package baseline $($receipt.baseGeneration)."
    }

    # Publish all new immutable dependencies first. Content-addressed keys make retries idempotent.
    foreach ($item in $receipt.newObjects) {
        $key = [string]$item.key
        $sourcePath = Join-Path $objectsRoot ($key.Replace("/", [string][IO.Path]::DirectorySeparatorChar))
        if (-not (Test-Path -LiteralPath $sourcePath -PathType Leaf)) { throw "Staged resource is missing: $sourcePath" }
        $localFile = Get-Item -LiteralPath $sourcePath
        $localSha = (Get-FileHash -LiteralPath $sourcePath -Algorithm SHA256).Hash.ToLowerInvariant()
        if ($localFile.Length -ne [int64]$item.bytes -or $localSha -ne [string]$item.sha256) {
            throw "Staged resource size/digest mismatch: $key"
        }
        if (-not $alreadyPublished) {
            $contentType = if ($key.StartsWith("photo/")) { "image/png" } else { "application/json; charset=utf-8" }
            Put-RemoteObject $key $sourcePath $contentType
        }
        Verify-RemoteObject $key ([int64]$item.bytes) ([string]$item.sha256)
    }

    # Existing dependencies were checked when their generation was published.
    # A full audit is still available for explicit recovery runs, but normal
    # incremental publication checks only new immutable objects plus manifest/pointer.
    if (-not $SkipExistingDependencyReadback) {
        foreach ($entry in $manifest.entries) {
            foreach ($kind in @("observation", "photo", "sky", "orbit")) {
                $key = [string]$entry.objectKeys.$kind
                if (-not $stagedByKey.ContainsKey($key)) {
                    Verify-RemoteObject $key ([int64]$entry.digests.$kind.bytes) ([string]$entry.digests.$kind.sha256)
                }
            }
        }
    }

    if (-not $alreadyPublished) {
        Put-RemoteObject ([string]$pointer.manifestKey) $manifestPath "application/json; charset=utf-8"
    }
    Verify-RemoteObject ([string]$pointer.manifestKey) $manifestItem.Length $manifestSha

    if (-not $alreadyPublished) {
        Put-RemoteObject "catalog/published.json" $pointerPath "application/json; charset=utf-8"
    }
    $pointerItem = Get-RemoteObject "catalog/published.json"
    $remotePointerSha = (Get-FileHash -LiteralPath $verificationPath -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($pointerItem.Length -ne (Get-Item -LiteralPath $pointerPath).Length -or $remotePointerSha -ne $pointerSha) {
        throw "Remote catalog pointer does not match the complete local pointer."
    }
    $remoteChecked++
    $publishedBytes += $pointerItem.Length

    [pscustomobject]@{
        result = "PASS"
        target = "remote R2 bucket $bucket"
        generation = $pointer.generation
        entries = $manifest.entries.Count
        newDataObjects = $receipt.newObjectCount
        remoteObjectsReadChecked = $remoteChecked
        readCheckedBytes = $publishedBytes
        pointerPublishedLast = $true
        resumedAlreadyPublishedGeneration = $alreadyPublished
    } | ConvertTo-Json -Depth 3
} finally {
    if (Test-Path -LiteralPath $verificationPath) {
        $resolvedTemp = [IO.Path]::GetFullPath($tempRoot).TrimEnd([IO.Path]::DirectorySeparatorChar) + [IO.Path]::DirectorySeparatorChar
        $resolvedFile = [IO.Path]::GetFullPath($verificationPath)
        if (-not $resolvedFile.StartsWith($resolvedTemp, [StringComparison]::OrdinalIgnoreCase)) {
            throw "Refusing to remove a verification file outside TEMP: $resolvedFile"
        }
        Remove-Item -LiteralPath $resolvedFile
    }
    if ($lockCreated) { Remove-Item -LiteralPath $lockPath -Force }
}
