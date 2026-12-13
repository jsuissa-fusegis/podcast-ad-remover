<#
.SYNOPSIS
    Copy the OpenSwim export folder to the headphones, one file at a time, in list order (fork helper).

.DESCRIPTION
    The OpenSwim Pro plays files in the order they were written to its FAT32 drive, not by name.
    This script:

    1. Reads the export folder (EXPORT_HOST_DIR from .env, default .\data\openswim_ready) and sorts
       its NNN_*.mp3 files by number, which is the order saved on the app's OpenSwim page.
    2. Finds the headphones: the only removable drive, or -Drive.
    3. Deletes the podcast files this script copied last time (named 001.MP3, 002.MP3, ...) from the
       target folder. Other files on the headphones are never touched.
    4. Copies the new list one file at a time as 001.MP3, 002.MP3, ... Short 8.3 names take exactly
       one FAT directory entry each, so every new file lands after the previous one even where
       deleted files left gaps. Episode titles are in the ID3 tags.
    5. Reads the folder back in raw directory order and confirms it matches the list.

    Run it from anywhere; the repository root is found from the script's own path.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\windows\copy-to-openswim.ps1

.EXAMPLE
    # Explicit drive, no prompt, into a folder on the device:
    powershell -ExecutionPolicy Bypass -File scripts\windows\copy-to-openswim.ps1 -Drive E: -TargetFolder Podcasts -Yes

.EXAMPLE
    # Show the plan without changing anything:
    powershell -ExecutionPolicy Bypass -File scripts\windows\copy-to-openswim.ps1 -DryRun
#>
[CmdletBinding()]
param(
    [string]$Drive,
    [string]$TargetFolder = "",
    [string]$Source,
    [string]$TargetPath,
    [switch]$Yes,
    [switch]$DryRun
)

$ErrorActionPreference = "Stop"
$OurDeviceName = '^\d{3}\.mp3$'          # names this script writes on the device
$ExportName = '^\d{3}_.+\.mp3$'           # names the app writes in the export folder
$MarginBytes = 20MB

function Fail([string]$Message) {
    Write-Host "ERROR: $Message" -ForegroundColor Red
    exit 1
}

# --- 1. Source: the app's export folder ---------------------------------------------------------
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
if (-not $Source) {
    $Source = ".\data\openswim_ready"
    $envFile = Join-Path $repoRoot ".env"
    if (Test-Path $envFile) {
        foreach ($line in Get-Content $envFile) {
            if ($line -match '^\s*EXPORT_HOST_DIR\s*=\s*(.+?)\s*$') { $Source = $Matches[1].Trim('"', "'") }
        }
    }
}
if (-not [System.IO.Path]::IsPathRooted($Source)) { $Source = Join-Path $repoRoot $Source }
if (-not (Test-Path -LiteralPath $Source -PathType Container)) { Fail "Export folder not found: $Source" }
$Source = (Resolve-Path -LiteralPath $Source).Path

$files = @(Get-ChildItem -LiteralPath $Source -File | Where-Object { $_.Name -match $ExportName } |
    Sort-Object -Property Name -Culture "" )   # ordinal-ish: names start with zero-padded numbers
if ($files.Count -eq 0) { Fail "No exported episodes in $Source. Export some from the app first." }
if ($files.Count -gt 999) { Fail "More than 999 files; clear some on the OpenSwim page first." }
$newBytes = ($files | Measure-Object -Property Length -Sum).Sum

# --- 2. Target: the headphones ----------------------------------------------------------------------
if ($TargetPath) {
    $target = $TargetPath
} else {
    if (-not $Drive) {
        $removable = @(Get-CimInstance Win32_LogicalDisk -Filter "DriveType=2" | Where-Object { $_.Size })
        if ($removable.Count -eq 0) { Fail "No removable drive found. Plug in the headphones (or pass -Drive E:)." }
        if ($removable.Count -gt 1) {
            $list = ($removable | ForEach-Object { "$($_.DeviceID) '$($_.VolumeName)'" }) -join ", "
            Fail "Several removable drives found ($list). Pick one with -Drive."
        }
        $Drive = $removable[0].DeviceID
    }
    $Drive = $Drive.TrimEnd('\').TrimEnd(':') + ":"
    $disk = Get-CimInstance Win32_LogicalDisk -Filter "DeviceID='$Drive'"
    if (-not $disk) { Fail "Drive $Drive not found." }
    if ($disk.DeviceID -eq $env:SystemDrive) { Fail "Refusing to use the system drive $Drive." }
    Write-Host "Headphones: $Drive '$($disk.VolumeName)' ($($disk.FileSystem)), $([math]::Round($disk.FreeSpace / 1MB)) MB free"
    $target = if ($TargetFolder) { Join-Path "$Drive\" $TargetFolder } else { "$Drive\" }
}
# Only create a missing folder: PowerShell 5.1's New-Item rejects a drive root ("E:\") as
# "not of a legal form" even with -Force.
if (-not $DryRun -and -not (Test-Path -LiteralPath $target -PathType Container)) {
    New-Item -ItemType Directory -Force -Path $target | Out-Null
}
$targetFull = [System.IO.Path]::GetFullPath($target)
if ($targetFull.TrimEnd('\').StartsWith($Source.TrimEnd('\'), [StringComparison]::OrdinalIgnoreCase) -or
    $Source.TrimEnd('\').StartsWith($targetFull.TrimEnd('\'), [StringComparison]::OrdinalIgnoreCase)) {
    Fail "The target must not overlap the export folder."
}

# --- 3. Plan ------------------------------------------------------------------------------------------
$old = @()
if (Test-Path -LiteralPath $targetFull) {
    $old = @(Get-ChildItem -LiteralPath $targetFull -File | Where-Object { $_.Name -match $OurDeviceName })
}
$oldBytes = ($old | Measure-Object -Property Length -Sum).Sum
$freeBytes = (Get-PSDrive -Name $targetFull.Substring(0, 1)).Free
if ($freeBytes -ne $null -and ($freeBytes + $oldBytes) -lt ($newBytes + $MarginBytes)) {
    Fail ("Not enough space: need {0} MB, have {1} MB after removing the previous podcasts." -f
        [math]::Round(($newBytes + $MarginBytes) / 1MB), [math]::Round(($freeBytes + $oldBytes) / 1MB))
}

Write-Host ""
Write-Host "From: $Source"
Write-Host "To:   $targetFull"
Write-Host ("Replace {0} podcast file(s) from last time with {1} file(s), {2} MB, in this order:" -f
    $old.Count, $files.Count, [math]::Round($newBytes / 1MB, 1))
$index = 0
foreach ($file in $files) {
    $index++
    Write-Host ("  {0:D3}.MP3  <-  {1}" -f $index, $file.Name)
}
if ($DryRun) { Write-Host "`nDry run: nothing changed."; exit 0 }
if (-not $Yes) {
    $answer = Read-Host "`nContinue? [y/N]"
    if ($answer -notmatch '^(y|yes)$') { Write-Host "Cancelled."; exit 0 }
}

# --- 4. Replace, one file at a time ----------------------------------------------------------------
foreach ($file in $old) { Remove-Item -LiteralPath $file.FullName -Force }
$expected = New-Object System.Collections.Generic.List[string]
$index = 0
foreach ($file in $files) {
    $index++
    $name = "{0:D3}.MP3" -f $index
    Write-Progress -Activity "Copying to headphones" -Status "$name ($($file.Name))" -PercentComplete ($index * 100 / $files.Count)
    [System.IO.File]::Copy($file.FullName, (Join-Path $targetFull $name), $false)
    $expected.Add($name)
}
Write-Progress -Activity "Copying to headphones" -Completed

# --- 5. Verify raw directory order ------------------------------------------------------------------
# On FAT, directory enumeration returns entries in on-disk order, which is the order the headphones use.
$actual = @([System.IO.Directory]::EnumerateFiles($targetFull) | ForEach-Object { [System.IO.Path]::GetFileName($_) } |
    Where-Object { $_ -match $OurDeviceName })
$inOrder = ($actual.Count -eq $expected.Count)
for ($i = 0; $inOrder -and $i -lt $actual.Count; $i++) {
    if ($actual[$i] -ine $expected[$i]) { $inOrder = $false }
}
Write-Host ""
if ($inOrder) {
    Write-Host "Done: $($expected.Count) episode(s) copied in order. Eject the headphones safely before unplugging." -ForegroundColor Green
    exit 0
}
Write-Host "WARNING: the headphones' directory order doesn't match the list:" -ForegroundColor Yellow
Write-Host "  expected: $($expected -join ', ')"
Write-Host "  found:    $($actual -join ', ')"
Write-Host "Try -TargetFolder Podcasts (a fresh folder), or move other files off the headphones and run again."
exit 2
