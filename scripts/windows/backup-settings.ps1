<#
.SYNOPSIS
    Back up PAR's settings, podcast list and listening state, without any audio (fork helper).

.DESCRIPTION
    Makes one small zip per run, its size depends on the database, not on how much audio you have:

      podcasts.db        Online, integrity-checked database snapshot. It holds all settings,
                         the podcasts and their per-podcast settings, episode state and history,
                         the episode picker's start points and the OpenSwim list order.
      subscriptions.opml The original source feeds, importable into PAR or any podcast app.
      summary.json       The same settings and lists in readable form, with secrets redacted.
      env.txt            Only with -IncludeEnv: a copy of .env.

    Episodes, MP3s, transcripts, artwork and models are not included.

    The database holds your provider API keys and login password hashes, so keep the zips private.

    Needs the container running (docker compose up -d). Run it from anywhere; the repository root
    is found from the script's own path. The script keeps the newest -Keep zips that it made in the
    destination folder and never touches other files there.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\windows\backup-settings.ps1

.EXAMPLE
    # To a USB stick, including .env, keeping the last 10:
    powershell -ExecutionPolicy Bypass -File scripts\windows\backup-settings.ps1 -Destination E:\PAR-Settings -IncludeEnv -Keep 10

.EXAMPLE
    # Daily at 2am (run once in PowerShell to register the task):
    $script = (Resolve-Path scripts\windows\backup-settings.ps1).Path
    $action = New-ScheduledTaskAction -Execute powershell.exe `
        -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$script`""
    Register-ScheduledTask -TaskName "PAR settings backup" -Action $action `
        -Trigger (New-ScheduledTaskTrigger -Daily -At 2am) -User $env:USERNAME
#>
[CmdletBinding()]
param(
    [string]$Destination = (Join-Path $env:USERPROFILE "Documents\PAR-Settings-Backups"),
    [int]$Keep = 30,
    [switch]$IncludeEnv,
    [string]$Service = "app"
)

$ErrorActionPreference = "Stop"

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$dataDir = Join-Path $repoRoot "data"
if (-not (Test-Path (Join-Path $dataDir "db"))) {
    throw "No data\db folder under $repoRoot. Run this from the PAR checkout used by docker compose."
}
$destFull = [System.IO.Path]::GetFullPath($Destination)
if ($destFull.TrimEnd('\').StartsWith($dataDir.TrimEnd('\'), [StringComparison]::OrdinalIgnoreCase)) {
    throw "Destination must be outside the data folder."
}
if (-not (Test-Path -LiteralPath $destFull -PathType Container)) {
    New-Item -ItemType Directory -Force -Path $destFull | Out-Null
}

# 1. The container writes the snapshot, OPML and summary into a new folder under data\backups.
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$stageName = "settings-$stamp"
$stage = Join-Path $dataDir "backups\$stageName"
Write-Host "==> Exporting settings from the running container"
Push-Location $repoRoot
try {
    docker compose exec -T $Service python scripts/export_settings_backup.py --output "/data/backups/$stageName"
    if ($LASTEXITCODE -ne 0) {
        throw "Export failed (exit $LASTEXITCODE). Is the container running? Try: docker compose ps"
    }
} finally {
    Pop-Location
}
if (-not (Test-Path -LiteralPath (Join-Path $stage "podcasts.db"))) { throw "Export produced no podcasts.db in $stage" }

# 2. Zip it (plus .env if asked), then remove only the staging folder this run created.
try {
    if ($IncludeEnv) {
        $envFile = Join-Path $repoRoot ".env"
        if (Test-Path -LiteralPath $envFile) { Copy-Item -LiteralPath $envFile (Join-Path $stage "env.txt") }
        else { Write-Host "    (no .env found; skipped)" }
    }
    $zip = Join-Path $destFull "PAR-settings-$stamp.zip"
    Compress-Archive -Path (Join-Path $stage "*") -DestinationPath $zip
} finally {
    Remove-Item -LiteralPath $stage -Recurse -Force -ErrorAction SilentlyContinue
}
$sizeKB = [math]::Ceiling((Get-Item -LiteralPath $zip).Length / 1KB)
Write-Host "==> Wrote $zip ($sizeKB KB)"
if ($IncludeEnv) { Write-Host "    It contains .env with secrets; keep it private." }

# 3. Keep the newest -Keep zips made by this script.
if ($Keep -gt 0) {
    Get-ChildItem -LiteralPath $destFull -Filter "PAR-settings-*.zip" -File |
        Where-Object { $_.Name -match '^PAR-settings-\d{8}-\d{6}\.zip$' } |
        Sort-Object Name -Descending |
        Select-Object -Skip $Keep |
        ForEach-Object {
            Write-Host "==> Removing old backup $($_.Name)"
            Remove-Item -LiteralPath $_.FullName
        }
}

Write-Host "Settings backup complete."
exit 0
