# Install/refresh the 有谱 desktop shortcut.
# Run from anywhere: powershell -ExecutionPolicy Bypass -File tools\install_desktop_shortcut.ps1
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$launcher = Join-Path $root "启动有谱.bat"
$sourceIcon = Join-Path $root "web\youpu-app-icon.ico"
if (-not (Test-Path $launcher)) { throw "找不到启动脚本：$launcher" }
if (-not (Test-Path $sourceIcon)) { throw "找不到图标：$sourceIcon（先运行 python tools\build_brand_assets.py）" }

# Windows shortcut icons must live outside the redirected Documents/synced
# source tree; LOCALAPPDATA is stable and always readable by the shell.
$iconDir = Join-Path $env:LOCALAPPDATA "Youpu"
New-Item -ItemType Directory -Force -Path $iconDir | Out-Null
$localIcon = Join-Path $iconDir "app-icon.ico"
Copy-Item $sourceIcon $localIcon -Force

$desktop = [Environment]::GetFolderPath("Desktop")
$shortcutPath = Join-Path $desktop "有谱 YOUPU.lnk"
$ws = New-Object -ComObject WScript.Shell
$sc = $ws.CreateShortcut($shortcutPath)
$sc.TargetPath = "$env:SystemRoot\System32\cmd.exe"
$sc.Arguments = '/c ""' + $launcher + '""'
$sc.WorkingDirectory = $root
$sc.IconLocation = "$localIcon,0"
$sc.WindowStyle = 7
$sc.Description = "有谱 YOUPU · 语音面试"
$sc.Save()

# Nudge Explorer to drop a stale icon-cache entry for this shortcut.
if (Test-Path "$env:SystemRoot\System32\ie4uinit.exe") {
  Start-Process -FilePath "$env:SystemRoot\System32\ie4uinit.exe" -ArgumentList "-show" -WindowStyle Hidden -Wait
}
Write-Host "已更新快捷方式：$shortcutPath"
Write-Host "图标：$localIcon"
Write-Host "如果桌面仍显示旧图标，按 F5 刷新桌面，或注销/重启 Explorer。"
