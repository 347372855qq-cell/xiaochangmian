@echo off
chcp 65001 >nul
cd /d "%~dp0.."
echo === Mirror Interview regression suite ===
python tests\regression.py
if errorlevel 1 goto failed
echo.
echo === Mirror Interview end-to-end suite ===
python tests\e2e.py
if errorlevel 1 goto failed
echo.
echo 回归与端到端测试全部通过。
pause
exit /b 0
:failed
echo.
echo 测试失败，请查看上面的输出。
pause
exit /b 1
