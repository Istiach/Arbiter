@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo [ArbAI] Chyba: virtualne prostredie .venv neexistuje.
    pause
    exit /b 1
)
powershell -NoProfile -Command "Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue | ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }"
set PYTHONPATH=%~dp0src
start "" cmd /c "timeout /t 2 /nobreak >nul & start http://127.0.0.1:8765"
".venv\Scripts\python.exe" -m arbai.server
pause
