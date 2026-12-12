<#
.SYNOPSIS
    Back up Podcast Ad Remover data on the Windows laptop (fork helper).

.DESCRIPTION
    1. Asks the running container for an online, integrity-checked SQLite snapshot
       (scripts/backup_database.py), written to data\backups\podcasts-scheduled-<timestamp>.db.
    2. Copies the data folder to -Destination with robocopy. The copy is additive: it never
       deletes anything at the destination. It skips the live database folder (the snapshot
       covers it) and re-downloadable models/runtimes.
    3. Optionally copies .env (it holds secrets, so keep the destination private).
    4. Keeps only the newest -KeepSnapshots snapshots that this script created
       (podcasts-scheduled-*.db). It never touches other files in data\backups.

    Run it from anywhere. The repository root is located from this script's own path.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\windows\backup-par.ps1 -Destination D:\PAR-Backup

.EXAMPLE
    # Nightly at 3am (run once in an elevated PowerShell to register the task):
    $script = (Resolve-Path scripts\windows\backup-par.ps1).Path
    $action = New-ScheduledTaskAction -Execute powershell.exe `
        -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$script`" -Destination D:\PAR-Backup"
    Register-ScheduledTask -TaskName "PAR backup" -Action $action `
        -Trigger (New-ScheduledTaskTrigger -Daily -At 3am) -User $env:USERNAME
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$Destination,

    [int]$KeepSnapshots = 14,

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
New-Item -ItemType Directory -Force -Path $destFull | Out-Null

# 1. Online database snapshot through the running container.
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$snapshotName = "podcasts-scheduled-$stamp.db"
Write-Host "==> Database snapshot: data\backups\$snapshotName"
Push-Location $repoRoot
try {
    docker compose exec -T $Service python scripts/backup_database.py --output "/data/backups/$snapshotName"
    if ($LASTEXITCODE -ne 0) {
        throw "Snapshot failed (exit $LASTEXITCODE). Is the container running? Try: docker compose ps"
    }
} finally {
    Pop-Location
}

# 2. Additive copy of the data folder. Robocopy exit codes 0-7 mean success.
$dataDest = Join-Path $destFull "data"
Write-Host "==> Copying data to $dataDest"
$excludeDirs = @(
    (Join-Path $dataDir "db"),
    (Join-Path $dataDir "models"),
    (Join-Path $dataDir "runtimes")
)
robocopy $dataDir $dataDest /E /COPY:DAT /R:2 /W:5 /NP /NFL /NDL /XD @excludeDirs
if ($LASTEXITCODE -ge 8) {
    throw "robocopy failed with exit code $LASTEXITCODE"
}

# 3. Optional configuration copy.
if ($IncludeEnv) {
    $envFile = Join-Path $repoRoot ".env"
    if (Test-Path $envFile) {
        Copy-Item $envFile (Join-Path $destFull "env-$stamp.txt")
        Write-Host "==> Copied .env (contains secrets; keep $destFull private)"
    }
}

# 4. Prune only this script's own snapshots, newest kept.
$backupDir = Join-Path $dataDir "backups"
if ($KeepSnapshots -gt 0 -and (Test-Path $backupDir)) {
    Get-ChildItem -Path $backupDir -Filter "podcasts-scheduled-*.db" -File |
        Sort-Object Name -Descending |
        Select-Object -Skip $KeepSnapshots |
        ForEach-Object {
            Write-Host "==> Removing old snapshot $($_.Name)"
            Remove-Item $_.FullName
        }
}

Write-Host "Backup complete: $destFull"
exit 0
