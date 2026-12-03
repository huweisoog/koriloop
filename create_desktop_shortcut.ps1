$ErrorActionPreference = "Stop"

$projectDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$targetBat = Join-Path $projectDir "start.bat"
if (-not (Test-Path $targetBat)) {
    throw "start.bat not found at $targetBat"
}

$desktopDir = [Environment]::GetFolderPath("Desktop")
if ([string]::IsNullOrWhiteSpace($desktopDir)) {
    $desktopDir = Join-Path $env:USERPROFILE "Desktop"
}
$shortcutPath = Join-Path $desktopDir "KoriLoop.lnk"

$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($shortcutPath)
$shortcut.TargetPath = $targetBat
$shortcut.WorkingDirectory = $projectDir
$shortcut.Description = "KoriLoop - Korean Speaking & Listening Coach"
$shortcut.IconLocation = "$env:SystemRoot\System32\shell32.dll,13"
$shortcut.WindowStyle = 7
$shortcut.Save()

Write-Output "Created desktop shortcut: $shortcutPath -> $targetBat"
