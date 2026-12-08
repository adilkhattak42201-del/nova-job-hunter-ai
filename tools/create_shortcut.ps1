# ==========================================================================
#  NOVA Job Hunter AI - create a desktop shortcut
# --------------------------------------------------------------------------
#  Creates "NOVA Job Hunter AI.lnk" on the current user's Desktop pointing at
#  run.bat, with the branded icon when assets/nova.ico exists.
#
#  Usage:   powershell -ExecutionPolicy Bypass -File tools\create_shortcut.ps1
# ==========================================================================

$ErrorActionPreference = "Stop"

# --- Resolve project root (the parent of this script's folder) ------------
$scriptDir   = Split-Path -Parent $MyInvocation.MyCommand.Path
$projectRoot = Split-Path -Parent $scriptDir
$targetBat   = Join-Path $projectRoot "run.bat"
$iconPath    = Join-Path $projectRoot "assets\nova.ico"

if (-not (Test-Path $targetBat)) {
    Write-Error "run.bat not found at $targetBat"
    exit 1
}

$desktop  = [Environment]::GetFolderPath("Desktop")
$linkPath = Join-Path $desktop "NOVA Job Hunter AI.lnk"

$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($linkPath)
$shortcut.TargetPath       = $targetBat
$shortcut.WorkingDirectory = $projectRoot
$shortcut.Description      = "NOVA Job Hunter AI - Gmail job collection dashboard"
$shortcut.WindowStyle      = 1

if (Test-Path $iconPath) {
    $shortcut.IconLocation = "$iconPath,0"
} else {
    # Fallback: a Windows shell icon (toolbox / briefcase style).
    $shortcut.IconLocation = "$env:SystemRoot\System32\shell32.dll,13"
}

$shortcut.Save()

Write-Host "[OK] Desktop shortcut created:" -ForegroundColor Green
Write-Host "     $linkPath"
Write-Host "     Target: $targetBat"
