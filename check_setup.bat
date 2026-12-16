@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
if not exist "venv\Scripts\python.exe" (
    echo NOVA is not set up yet. Run setup_windows.bat first.
    pause
    exit /b 1
)
"venv\Scripts\python.exe" check_setup.py
pause
