param(
    [Parameter(Mandatory = $true)]
    [string]$PackageDirectory,

    [switch]$ConfirmWorkerManifestLimitDeployed,
    [switch]$ConfirmRemoteWrite,
    [switch]$SkipExistingDependencyReadback,
    [switch]$StageOnly,
    [switch]$UseS3Api,
    [string]$LocalStoreDirectory,
    [switch]$InterruptBeforePointerSwitch,
    [switch]$InterruptDuringGrace,
    [ValidateRange(0, 100)]
    [int]$InjectDeleteFailureAfter = 0,
    [ValidateRange(0, 300)]
    [int]$GraceSeconds = 60
)

$ErrorActionPreference = "Stop"
if (-not $LocalStoreDirectory -and -not $ConfirmRemoteWrite) {
    throw "Remote R2 writes are disabled unless -ConfirmRemoteWrite is supplied after reviewing the package receipt."
}
if (-not $LocalStoreDirectory -and -not $StageOnly -and -not $ConfirmWorkerManifestLimitDeployed) {
    throw "Deploy the Worker with its 4 MB manifest limit first, then pass -ConfirmWorkerManifestLimitDeployed."
}
if ($InterruptBeforePointerSwitch -and -not $LocalStoreDirectory) {
    throw "Interruption injection is limited to an isolated local store."
}
if ($InterruptDuringGrace -and -not $LocalStoreDirectory) {
    throw "Interruption injection is limited to an isolated local store."
}
if ($InjectDeleteFailureAfter -and -not $LocalStoreDirectory) {
    throw "Deletion failure injection is limited to an isolated local store."
}
if (-not $LocalStoreDirectory -and $GraceSeconds -ne 60) {
    throw "Remote publication requires the 60-second grace interval."
}

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$packageInput = if ([IO.Path]::IsPathRooted($PackageDirectory)) { $PackageDirectory } else { Join-Path $repoRoot $PackageDirectory }
$packageRoot = [IO.Path]::GetFullPath($packageInput)
$downloadsRoot = [IO.Path]::GetFullPath((Join-Path (Join-Path $repoRoot "downloads") "increment-6")).TrimEnd([IO.Path]::DirectorySeparatorChar) + [IO.Path]::DirectorySeparatorChar
if (-not $packageRoot.StartsWith($downloadsRoot, [StringComparison]::OrdinalIgnoreCase)) {
    throw "Catalog package must stay under downloads/increment-6: $packageRoot"
}
$localStoreRoot = $null
if ($LocalStoreDirectory) {
    $localStoreInput = if ([IO.Path]::IsPathRooted($LocalStoreDirectory)) { $LocalStoreDirectory } else { Join-Path $repoRoot $LocalStoreDirectory }
    $localStoreRoot = [IO.Path]::GetFullPath($localStoreInput)
    if (-not $localStoreRoot.StartsWith($downloadsRoot, [StringComparison]::OrdinalIgnoreCase)) {
        throw "Local store must stay under downloads/increment-6: $localStoreRoot"
    }
}

$receiptPath = Join-Path $packageRoot "preparation-receipt.json"
$pointerPath = Join-Path $packageRoot "published.json"
$cleanupPath = Join-Path $packageRoot "cleanup-receipt.json"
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
$rendererMigration = $receipt.packageType -eq "renderer-version-migration-1"
if ($rendererMigration) {
    if ([int]$receipt.newEntries -ne 0 -or @($receipt.entries).Count -ne 0 -or
        [int]$receipt.reversionedEntryCount -ne [int]$receipt.entryCount -or
        [int]$receipt.newObjectCount -ne 0 -or @($receipt.newObjects).Count -ne 0) {
        throw "Renderer migration receipt must only reversion active catalog entries."
    }
} elseif ($receipt.newObjectCount -ne ([int]$receipt.newEntries * 4) -or $receipt.entries.Count -ne $receipt.newEntries) {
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
if (-not (Test-Path -LiteralPath $cleanupPath -PathType Leaf)) {
    throw "Catalog package is missing its durable cleanup receipt."
}
$cleanup = Get-Content -LiteralPath $cleanupPath -Raw | ConvertFrom-Json
$cleanupItem = Get-Item -LiteralPath $cleanupPath
$cleanupSha = (Get-FileHash -LiteralPath $cleanupPath -Algorithm SHA256).Hash.ToLowerInvariant()
$pointerSha = (Get-FileHash -LiteralPath $pointerPath -Algorithm SHA256).Hash.ToLowerInvariant()
$cleanupKey = "collector/retirement/$($pointer.generation).json"
if ($cleanup.schemaVersion -ne "retirement-cleanup-1" -or
    $cleanup.baseGeneration -ne $receipt.baseGeneration -or
    $cleanup.basePointerSha256 -ne $receipt.basePointerSha256 -or
    $cleanup.baseEntryCount -ne $receipt.baseEntryCount -or
    $cleanup.generation -ne $pointer.generation -or
    $cleanup.manifestKey -ne $pointer.manifestKey -or
    $cleanup.manifestSha256 -ne $pointer.manifestSha256 -or
    $cleanup.pointerSha256 -ne $pointerSha -or
    $cleanup.activeCardLimit -ne $receipt.activeCardLimit -or
    $receipt.cleanupReceiptKey -ne $cleanupKey -or
    $receipt.cleanupReceiptSha256 -ne $cleanupSha -or
    $receipt.cleanupReceiptBytes -ne $cleanupItem.Length -or
    @($cleanup.retired).Count -ne @($receipt.newlyRetired).Count -or
    $manifest.entries.Count -gt [int]$cleanup.activeCardLimit) {
    throw "Cleanup receipt, manifest and publication package disagree."
}
$retiredInManifest = @{}
foreach ($item in @($manifest.retired)) { $retiredInManifest["$($item.id)/$($item.cardVersion)"] = $true }
foreach ($item in @($cleanup.retired)) {
    if (-not $retiredInManifest.ContainsKey("$($item.id)/$($item.cardVersion)")) {
        throw "Cleanup receipt contains a card absent from the retired manifest list."
    }
    foreach ($kind in @("observation", "photo", "sky", "orbit")) {
        if ([string]$item.objectKeys.$kind -notmatch "^$kind/[a-z0-9][a-z0-9_-]{0,99}/[a-f0-9]{64}/[A-Za-z0-9._-]{1,80}$") {
            throw "Invalid retired $kind key for $($item.id)."
        }
    }
}
if ($cleanup.activeCardLimit -eq 808 -and @($cleanup.retired).Count -gt 0 -and
    ($cleanup.baseEntryCount -ne 808 -or @($cleanup.retired).Count -ne 1)) {
    throw "The temporary 808-card exercise requires exactly 808 baseline entries and one retirement."
}

$stagedByKey = @{}
foreach ($item in $receipt.newObjects) {
    $allowedObjectPattern = if ($rendererMigration) {
        '^observation/[a-z0-9][a-z0-9_-]{0,99}/[a-f0-9]{64}/[A-Za-z0-9._-]{1,80}$'
    } else {
        '^(observation|photo|sky|orbit)/[a-z0-9][a-z0-9_-]{0,99}/[a-f0-9]{64}/[A-Za-z0-9._-]{1,80}$'
    }
    if ($item.key -notmatch $allowedObjectPattern) {
        throw "Invalid staged object key in receipt: $($item.key)"
    }
    if ($stagedByKey.ContainsKey([string]$item.key)) { throw "Duplicate staged object key: $($item.key)" }
    $stagedByKey[[string]$item.key] = $item
}
foreach ($entry in $manifest.entries) {
    foreach ($kind in @("observation", "photo", "sky", "orbit")) {
        $key = [string]$entry.objectKeys.$kind
        $digest = $entry.digests.$kind
        if ($key -notmatch "^$kind/[a-z0-9][a-z0-9_-]{0,99}/$($digest.sha256)/[A-Za-z0-9._-]{1,80}$") {
            throw "Invalid $kind object key for catalog entry $($entry.id)."
        }
        if ($stagedByKey.ContainsKey($key)) {
            if ([int64]$digest.bytes -ne [int64]$stagedByKey[$key].bytes -or [string]$digest.sha256 -ne [string]$stagedByKey[$key].sha256) {
                throw "Manifest and receipt disagree about staged object $key."
            }
        }
        if ($rendererMigration) {
            if ($manifest.renderVersion -ne $receipt.renderVersion -or $stagedByKey.Count -ne 0 -or
                @($receipt.reversioned).Count -ne $manifest.entries.Count) {
                throw "Renderer migration manifest and receipt have different versions or entry counts."
            }
            $reversionedById = @{}
            foreach ($item in $receipt.reversioned) {
                if ($item.id -notmatch '^[a-z0-9][a-z0-9_-]{0,99}$' -or
                    $item.priorCardVersion -notmatch '^[a-f0-9]{64}$' -or
                    $item.cardVersion -notmatch '^[a-f0-9]{64}$' -or
                    $item.priorCardVersion -eq $item.cardVersion -or
                    $reversionedById.ContainsKey([string]$item.id)) {
                    throw "Renderer migration receipt contains an invalid or duplicate card version."
                }
                $reversionedById[[string]$item.id] = [string]$item.cardVersion
            }
            foreach ($entry in $manifest.entries) {
                if ($entry.versions.render -ne $manifest.renderVersion -or
                    -not $reversionedById.ContainsKey([string]$entry.id) -or
                    $reversionedById[[string]$entry.id] -ne [string]$entry.cardVersion) {
                    throw "Renderer migration receipt does not match the catalog entry $($entry.id)."
                }
            }
        }
    }
}

$workerRoot = Join-Path $repoRoot "worker"
$isWindowsHost = [IO.Path]::DirectorySeparatorChar -eq '\'
$wranglerName = if ($isWindowsHost) { "wrangler.cmd" } else { "wrangler" }
$wrangler = Join-Path $workerRoot (Join-Path "node_modules" (Join-Path ".bin" $wranglerName))
$r2Helper = Join-Path $PSScriptRoot "increment-6-r2-object.py"
if ($localStoreRoot) {
    if (-not (Test-Path -LiteralPath $localStoreRoot -PathType Container)) { throw "Local store does not exist: $localStoreRoot" }
} elseif ($UseS3Api) {
    if (-not (Test-Path -LiteralPath $r2Helper -PathType Leaf)) { throw "R2 S3 helper is missing: $r2Helper" }
} elseif (-not (Test-Path -LiteralPath $wrangler -PathType Leaf)) {
    throw "Wrangler is not installed. Run npm install from worker/."
}
$bucket = "webb-skyframe-bucket"
if ($env:WEBB_SKYFRAME_R2_BUCKET) { $bucket = $env:WEBB_SKYFRAME_R2_BUCKET }
$tempRoot = if ($env:TEMP) { $env:TEMP } elseif ($env:RUNNER_TEMP) { $env:RUNNER_TEMP } else { [IO.Path]::GetTempPath() }
$verificationPath = Join-Path $tempRoot ("webb-skyframe-increment-6-r2-" + [Guid]::NewGuid().ToString("N") + ".tmp")
$lockPath = Join-Path ($downloadsRoot.TrimEnd([IO.Path]::DirectorySeparatorChar)) ".catalog-publish.lock"
$lockCreated = $false
$remoteChecked = 0
$publishedBytes = 0L

function Get-RemoteObject([string]$key) {
    if (Test-Path -LiteralPath $verificationPath) { Remove-Item -LiteralPath $verificationPath }
    if ($localStoreRoot) {
        $source = Join-Path $localStoreRoot ($key.Replace("/", [string][IO.Path]::DirectorySeparatorChar))
        if (-not (Test-Path -LiteralPath $source -PathType Leaf)) { throw "Local object is missing: $key" }
        Copy-Item -LiteralPath $source -Destination $verificationPath
    } elseif ($UseS3Api) {
        # The helper prints a PASS JSON record. Send it to the host, not the
        # function output stream: callers expect only the downloaded FileInfo.
        & python $r2Helper get --key $key --file $verificationPath | Out-Host
    } else {
        & $wrangler r2 object get "$bucket/$key" --remote --file $verificationPath | Out-Host
    }
    if (-not $localStoreRoot -and $LASTEXITCODE -ne 0) { throw "Remote R2 object is missing or could not be read: $key" }
    return Get-Item -LiteralPath $verificationPath
}

function Put-RemoteObject([string]$key, [string]$sourcePath, [string]$contentType) {
    if ($localStoreRoot) {
        $destination = Join-Path $localStoreRoot ($key.Replace("/", [string][IO.Path]::DirectorySeparatorChar))
        $directory = Split-Path -Parent $destination
        New-Item -ItemType Directory -Force -Path $directory | Out-Null
        Copy-Item -LiteralPath $sourcePath -Destination $destination -Force
    } elseif ($UseS3Api) {
        & python $r2Helper put --key $key --file $sourcePath --content-type $contentType
    } else {
        & $wrangler r2 object put "$bucket/$key" --remote --file $sourcePath --content-type $contentType | Out-Host
    }
    if (-not $localStoreRoot -and $LASTEXITCODE -ne 0) { throw "Remote R2 upload failed: $key" }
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
    if ($StageOnly) {
        $null = Get-RemoteObject "catalog/published.json"
        $stagePointerSha = (Get-FileHash -LiteralPath $verificationPath -Algorithm SHA256).Hash.ToLowerInvariant()
        if ($stagePointerSha -ne [string]$receipt.basePointerSha256) {
            throw "Catalog pointer changed during staged publication; it was not switched by this operation."
        }
        [pscustomobject]@{
            result = "PASS"
            target = if ($localStoreRoot) { "isolated local store" } else { "remote R2 bucket $bucket" }
            mode = "immutable dependencies and manifest only"
            generation = $pointer.generation
            baseGeneration = $receipt.baseGeneration
            entries = $manifest.entries.Count
            stagedObjectsReadChecked = $receipt.newObjectCount
            manifestKey = $pointer.manifestKey
            manifestSha256 = $manifestSha
            pointerUnchanged = $true
            pointerSwitched = $false
        } | ConvertTo-Json -Depth 3
        return
    }

    # Persist the exact outgoing resource keys before the mutable pointer changes.
    # A restart can read this receipt after the Actions runner and package vanish.
    Put-RemoteObject $cleanupKey $cleanupPath "application/json; charset=utf-8"
    Verify-RemoteObject $cleanupKey $cleanupItem.Length $cleanupSha
    if ($InterruptBeforePointerSwitch) { throw "Injected local interruption before catalog pointer switch." }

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

    $graceApplied = @($cleanup.retired).Count -gt 0
    if (-not $graceApplied) {
        $statusPath = Join-Path $tempRoot ("webb-skyframe-retirement-status-" + [Guid]::NewGuid().ToString("N") + ".json")
        try {
            $status = [ordered]@{
                schemaVersion = "retirement-cleanup-status-1"
                generation = $pointer.generation
                state = "complete"
                candidateCount = 0
                deletedCount = 0
                keptSharedCount = 0
            }
            $utf8NoBom = New-Object System.Text.UTF8Encoding -ArgumentList $false
            [IO.File]::WriteAllText($statusPath, (ConvertTo-Json -InputObject $status -Depth 3), $utf8NoBom)
            $statusKey = "collector/retirement/$($pointer.generation).status.json"
            Put-RemoteObject $statusKey $statusPath "application/json; charset=utf-8"
            $statusBytes = [IO.File]::ReadAllBytes($statusPath).Length
            $statusSha = (Get-FileHash -LiteralPath $statusPath -Algorithm SHA256).Hash.ToLowerInvariant()
            Verify-RemoteObject $statusKey $statusBytes $statusSha
        } finally {
            if (Test-Path -LiteralPath $statusPath) { Remove-Item -LiteralPath $statusPath }
        }
    } else {
        # The cleanup command persists pending state, waits the full grace interval
        # and then checks live references before each idempotent deletion.
        $cleanupHelper = Join-Path $PSScriptRoot "cleanup-increment-7-catalog.py"
        $cleanupArguments = @($cleanupHelper, "--generation", [string]$pointer.generation,
                              "--lock-held", "--grace-seconds", [string]$GraceSeconds)
        if ($localStoreRoot) { $cleanupArguments += @("--local-store", $localStoreRoot) }
        if ($InterruptDuringGrace) { $cleanupArguments += "--interrupt-during-grace" }
        if ($InjectDeleteFailureAfter) { $cleanupArguments += @("--fail-after-deletes", [string]$InjectDeleteFailureAfter) }
        & python @cleanupArguments | Out-Host
        if ($LASTEXITCODE -ne 0) { throw "Catalog pointer was published, but retirement cleanup remains pending. Rerun this publication or the standalone cleanup command." }
    }

    [pscustomobject]@{
        result = "PASS"
        target = if ($localStoreRoot) { "isolated local store" } else { "remote R2 bucket $bucket" }
        generation = $pointer.generation
        entries = $manifest.entries.Count
        newDataObjects = $receipt.newObjectCount
        remoteObjectsReadChecked = $remoteChecked
        readCheckedBytes = $publishedBytes
        pointerPublishedLast = $true
        cleanupReceiptKey = $cleanupKey
        cleanupReceiptSha256 = $cleanupSha
        graceSeconds = if ($graceApplied) { $GraceSeconds } else { 0 }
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
