@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "DATA=%LOCALAPPDATA%\Youpu\data"
if not exist "%DATA%" mkdir "%DATA%"
set "MIRROR_DATA_DIR=%DATA%"
set "EDGE=C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
if not exist "%EDGE%" set "EDGE=C:\Program Files\Microsoft\Edge\Application\msedge.exe"

powershell -NoProfile -Command "$healthy=$false; try { $r=Invoke-WebRequest -UseBasicParsing -TimeoutSec 1 'http://127.0.0.1:8765/api/health'; if($r.StatusCode -eq 200){$healthy=$true} } catch {}; if (-not $healthy) { Start-Process -WindowStyle Hidden -FilePath '%~dp0小场面-server.exe' -WorkingDirectory '%~dp0' }"

powershell -NoProfile -Command "$ok=$false; for($i=0;$i -lt 80;$i++){ try { $r=Invoke-WebRequest -UseBasicParsing -TimeoutSec 1 'http://127.0.0.1:8765/api/health'; if($r.StatusCode -eq 200){$ok=$true;break} } catch {}; Start-Sleep -Milliseconds 250 }; if(-not $ok){ exit 1 }"
if errorlevel 1 goto failed

if exist "%EDGE%" (
  start "" "%EDGE%" --app=http://127.0.0.1:8765 --start-maximized --window-position=0,0 --disable-features=Translate
) else (
  start "" http://127.0.0.1:8765
)
exit /b 0

:failed
echo 本地服务启动失败，请查看 %DATA%\logs\server.log
pause
exit /b 1
