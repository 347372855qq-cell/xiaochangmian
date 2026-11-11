@echo off
chcp 65001 >nul
echo 有谱 YOUPU · 正在停止本地服务...
powershell -NoProfile -Command "Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue | ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue; Write-Host ('已停止进程 ' + $_.OwningProcess) }"
powershell -NoProfile -Command "Start-Sleep -Seconds 1"
exit /b 0