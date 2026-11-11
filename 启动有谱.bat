@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo.
echo   有谱 YOUPU · 语音模拟面试与复盘
echo   心里有谱，上场不慌。
echo.
set "PY=C:\Users\Admin\AppData\Local\Programs\Python\Python311\python.exe"
set "PYW=C:\Users\Admin\AppData\Local\Programs\Python\Python311\pythonw.exe"
set "EDGE=C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
if not exist "%PYW%" set "PYW=%PY%"
powershell -NoProfile -Command "$healthy=$false; try { $r=Invoke-WebRequest -UseBasicParsing -TimeoutSec 1 'http://127.0.0.1:8765/api/health'; if($r.StatusCode -eq 200){$healthy=$true} } catch {}; if (-not $healthy) { Start-Process -WindowStyle Hidden -FilePath '%PYW%' -ArgumentList 'run_server.py' -WorkingDirectory '%~dp0' }"
powershell -NoProfile -Command "$ok=$false; for($i=0;$i -lt 40;$i++){ try { $r=Invoke-WebRequest -UseBasicParsing -TimeoutSec 1 'http://127.0.0.1:8765/api/health'; if($r.StatusCode -eq 200){$ok=$true;break} } catch {}; Start-Sleep -Milliseconds 250 }; if(-not $ok){ exit 1 }"
if errorlevel 1 goto failed
if exist "%EDGE%" (
  start "" "%EDGE%" --app=http://127.0.0.1:8765 --start-maximized --window-position=0,0 --disable-features=Translate
) else (
  start "" http://127.0.0.1:8765
)
exit /b 0
:failed
echo 本地服务启动失败，请查看 data\logs\server.log
pause
exit /b 1