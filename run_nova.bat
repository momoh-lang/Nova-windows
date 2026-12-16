@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"

if not exist "venv\Scripts\python.exe" (
    echo First run: setting NOVA up...
    call "%~dp0setup_windows.bat" /nopause
    if errorlevel 1 (
        pause
        exit /b 1
    )
)

"venv\Scripts\python.exe" -m app.main
if errorlevel 1 (
    echo.
    echo NOVA stopped with an error. Details are in: logs\nova.log
    echo To check your setup run: check_setup.bat
)
pause
