param()
$desktop  = [Environment]::GetFolderPath("Desktop")
$linkPath = Join-Path $desktop "NOVA Job Hunter AI.lnk"
$projectRoot = "c:\Users\Adil\OneDrive\Desktop\adil assesstend ai agent"
$targetBat   = Join-Path $projectRoot "launch_native.bat"
$iconPath    = Join-Path $projectRoot "assets\nova.ico"

$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($linkPath)
$shortcut.TargetPath       = $targetBat
$shortcut.WorkingDirectory = $projectRoot
$shortcut.Description      = "NOVA Job Hunter AI - Native Desktop Dashboard"
$shortcut.WindowStyle      = 7 # Minimized/Hidden launch style for bat

if (Test-Path $iconPath) {
    $shortcut.IconLocation = "$iconPath,0"
}

$shortcut.Save()
Write-Host "[OK] Desktop shortcut updated successfully."
