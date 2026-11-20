# Install/refresh the 小场面 desktop shortcut.
# Run from anywhere: powershell -ExecutionPolicy Bypass -File tools\install_desktop_shortcut.ps1
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$candidates = @(
  (Join-Path $env:LOCALAPPDATA "Programs\小场面\xiaochangmian-launcher.exe"),
  "D:\小场面\xiaochangmian-launcher.exe"
)
$launcher = $candidates | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $launcher) { throw "找不到小场面启动器；请重新运行最新安装包。" }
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
$shortcutPath = Join-Path $desktop "小场面.lnk"
$ws = New-Object -ComObject WScript.Shell
$sc = $ws.CreateShortcut($shortcutPath)
$sc.TargetPath = $launcher
$sc.Arguments = ""
$sc.WorkingDirectory = Split-Path -Parent $launcher
$sc.IconLocation = "$localIcon,0"
$sc.WindowStyle = 1
$sc.Description = "小场面 · 语音面试"
$sc.Save()

# Nudge Explorer to drop a stale icon-cache entry for this shortcut.
if (Test-Path "$env:SystemRoot\System32\ie4uinit.exe") {
  Start-Process -FilePath "$env:SystemRoot\System32\ie4uinit.exe" -ArgumentList "-show" -WindowStyle Hidden -Wait
}
Write-Host "已更新快捷方式：$shortcutPath"
Write-Host "图标：$localIcon"
Write-Host "如果桌面仍显示旧图标，按 F5 刷新桌面，或注销/重启 Explorer。"
