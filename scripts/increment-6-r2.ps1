param(
    [Parameter(Mandatory = $true)]
    [ValidateSet("get", "put")]
    [string]$Operation,

    [Parameter(Mandatory = $true)]
    [string]$Key,

    [Parameter(Mandatory = $true)]
    [string]$File,

    [switch]$AllowMissing
)

$ErrorActionPreference = "Stop"
if ($Key -notmatch '^(catalog|collector)/[A-Za-z0-9._/-]+$' -or $Key.Contains("..")) {
    throw "R2 key must stay under catalog/ or collector/: $Key"
}
if (-not $env:CLOUDFLARE_ACCOUNT_ID) { throw "CLOUDFLARE_ACCOUNT_ID is not set." }
$resolvedFile = [IO.Path]::GetFullPath($File)
$helper = Join-Path $PSScriptRoot "increment-6-r2-object.py"

if ($Operation -eq "get") {
    $parent = Split-Path -Parent $resolvedFile
    if ($parent) { New-Item -ItemType Directory -Force -Path $parent | Out-Null }
    $arguments = @($helper, "get", "--key", $Key, "--file", $resolvedFile)
    if ($AllowMissing) { $arguments += "--allow-missing" }
    & python @arguments
    if ($LASTEXITCODE -ne 0) { throw "R2 GET failed for $Key." }
} else {
    if (-not (Test-Path -LiteralPath $resolvedFile -PathType Leaf)) { throw "Upload file does not exist: $resolvedFile" }
    $contentType = if ($resolvedFile.EndsWith(".jsonl", [StringComparison]::OrdinalIgnoreCase)) { "application/x-ndjson" } else { "application/json; charset=utf-8" }
    & python $helper put --key $Key --file $resolvedFile --content-type $contentType
    if ($LASTEXITCODE -ne 0) { throw "R2 PUT failed for $Key." }
}
