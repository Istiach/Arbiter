@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo [ArbAI] Chyba: virtualne prostredie .venv neexistuje.
    pause
    exit /b 1
)
set PYTHONPATH=%~dp0src
".venv\Scripts\python.exe" scripts\inspect_arbvantage.py
pause
