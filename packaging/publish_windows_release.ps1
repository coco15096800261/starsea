#requires -Version 5.1
<#
.SYNOPSIS
  Publish a built Windows installer to the self-hosted update feed.

.DESCRIPTION
  The counterpart of build_windows.ps1 on the release side. Tauri's updater reads
  https://starsea.qingteng.xin/releases/latest.json (tauri.conf.json
  plugins.updater.endpoints) and installs the platform entry for windows-x86_64, so a
  release is three files on the server:

    Starsea-windows-setup.exe   the NSIS installer (stable name — the .sig signs content)
    latest.json                 manifest with the minisign signature + that URL

  Steps: pick the newest bundled NSIS exe + .sig, stage them under their stable names,
  compose the manifest with make_update_manifest.py --base-url, refuse to publish a
  version that is not newer than what is already live, then upload.

  Usage:
    .\publish_windows_release.ps1                      # dry-run: shows what would go out
    .\publish_windows_release.ps1 -Publish             # actually upload
    .\publish_windows_release.ps1 -Publish -Force      # skip the "not newer" guard

  Requires: ssh/scp keys for the account service host (see -Server), and the updater
  signing key that build_windows.ps1 used (otherwise there is no .sig to publish).
#>
[CmdletBinding()]
param(
    [switch]$Publish,
    [switch]$Force,
    [string]$Server = "root@47.108.49.174",
    [string]$SshKey = "$env:USERPROFILE\.ssh\id_rsa_prod",
    [string]$FeedBase = "https://starsea.qingteng.xin/releases",
    [string]$RemoteDir = "/var/www/starsea-releases",
    [string]$BundleDir = ""
)
$ErrorActionPreference = "Stop"

$Here     = Split-Path -Parent $MyInvocation.MyCommand.Path
$Platform = Split-Path -Parent $Here
$Gui      = Join-Path $Platform "surfaces\gui"
$Conf     = Get-Content (Join-Path $Gui "src-tauri\tauri.conf.json") -Raw | ConvertFrom-Json
$Version  = $Conf.version
if (-not $BundleDir) {
    $BundleDir = Join-Path $Gui "src-tauri\target\release\bundle\nsis"
}

Write-Host "==> Staging Starsea $Version from $BundleDir" -ForegroundColor Cyan
if (-not (Test-Path $BundleDir)) { throw "bundle dir not found: $BundleDir (run build_windows.ps1 first)" }

$Exe = Get-ChildItem -Path $BundleDir -Filter "*.exe" -File |
    Where-Object { $_.Name -notlike "*.sig" } |
    Sort-Object LastWriteTime -Descending | Select-Object -First 1
if (-not $Exe) { throw "no NSIS .exe under $BundleDir" }
$Sig = Get-Item "$($Exe.FullName).sig" -ErrorAction SilentlyContinue
if (-not $Sig) {
    throw "missing $($Exe.Name).sig — the build was unsigned (no updater key), so this installer can never be installed as an update."
}

$Dist = Join-Path $Platform "..\starsea-releases\dist"
New-Item -ItemType Directory -Force -Path $Dist | Out-Null
$StagedExe = Join-Path $Dist "Starsea-windows-setup.exe"
Copy-Item -Force $Exe.FullName $StagedExe
Copy-Item -Force $Sig.FullName "$StagedExe.sig"
Write-Host "    installer : $($Exe.Name) -> Starsea-windows-setup.exe ($([math]::Round($Exe.Length/1MB,1)) MB)"

$Py = Join-Path $Platform ".venv\Scripts\python.exe"
if (-not (Test-Path $Py)) { $Py = "python" }
& $Py (Join-Path $Here "make_update_manifest.py") --version $Version `
    --base-url $FeedBase --dist $Dist --out (Join-Path $Dist "latest.json") `
    --notes "Starsea $Version"
if ($LASTEXITCODE -ne 0) { throw "make_update_manifest.py failed" }

Write-Host "==> Checking the live feed" -ForegroundColor Cyan
$live = $null
try {
    $live = (Invoke-WebRequest -UseBasicParsing "$FeedBase/latest.json" -TimeoutSec 20).Content | ConvertFrom-Json
} catch {
    Write-Host "    no manifest live yet (first publish)" -ForegroundColor DarkGray
}
if ($live) {
    Write-Host "    live version: $($live.version)"
    $lv = $null; $nv = $null
    if ([version]::TryParse([string]$live.version, [ref]$lv) -and [version]::TryParse([string]$Version, [ref]$nv)) {
        if ($lv -ge $nv -and -not $Force) {
            throw "refusing to publish $Version over the live $live.version (use -Force to override)."
        }
    } elseif (-not $Force) {
        throw "cannot compare the live version '$($live.version)' with $Version (use -Force to override)."
    }
}

if (-not $Publish) {
    Write-Host "==> Dry run. Re-run with -Publish to upload:" -ForegroundColor Yellow
    Write-Host "    $StagedExe"
    Write-Host "    $(Join-Path $Dist 'latest.json')"
    exit 0
}

Write-Host "==> Uploading to the feed host" -ForegroundColor Cyan
$Target = "${Server}:${RemoteDir}/"
scp -i $SshKey $StagedExe (Join-Path $Dist "latest.json") $Target
if ($LASTEXITCODE -ne 0) { throw "scp failed" }

Write-Host "==> Verifying" -ForegroundColor Cyan
foreach ($u in @("$FeedBase/latest.json", "$FeedBase/Starsea-windows-setup.exe")) {
    $r = Invoke-WebRequest -UseBasicParsing -Method Head -Uri $u -TimeoutSec 60
    Write-Host ("    {0}  HTTP {1}  {2} bytes" -f $u, $r.StatusCode, $r.Headers['Content-Length'])
}
Write-Host ""
Write-Host "Done. Running installs pick this up within 30 minutes (UpdateBanner recheck)." -ForegroundColor Green
