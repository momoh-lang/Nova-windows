@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
echo ================================
echo   NOVA - setup (Windows)
echo ================================

rem Pick a supported Python. The py launcher may have several versions installed (even unsupported ones).
set "PY="
for %%V in (3.12 3.11 3.10 3.13 3.14) do (
    if not defined PY (
        py -%%V --version >nul 2>&1 && set "PY=py -%%V"
    )
)
if not defined PY (
    python --version >nul 2>&1 && set "PY=python"
)
if not defined PY (
    echo [ERROR] Python was not found.
    echo         1. Install Python 3.12 - recommended - or 3.10 to 3.14 from https://www.python.org/downloads/
    echo         2. In the installer, tick "Add python.exe to PATH".
    echo         3. Run this file again.
    goto :fail
)

%PY% -c "import sys; sys.exit(0 if (3,10) <= sys.version_info[:2] <= (3,14) else 1)"
if errorlevel 1 (
    echo [ERROR] Unsupported Python version. NOVA needs Python 3.10 to 3.14.
    %PY% --version
    goto :fail
)

%PY% -c "import sys; sys.exit(1 if sys.version_info[:2] > (3,12) else 0)"
if errorlevel 1 (
    echo [NOTE] Python 3.13 or 3.14 is accepted but NOT verified by the maintainer.
    echo        Step 3 imports every required library to prove it works on your machine.
    echo        If it fails, install Python 3.12 next to it and delete the venv folder.
)

if not exist "venv\Scripts\python.exe" (
    echo [1/3] Creating virtual environment...
    %PY% -m venv "venv"
    if errorlevel 1 (
        echo [ERROR] Could not create the virtual environment.
        goto :fail
    )
) else (
    echo [1/3] Virtual environment already exists.
    "venv\Scripts\python.exe" -c "import sys; sys.exit(0 if (3,10) <= sys.version_info[:2] <= (3,14) else 1)"
    if errorlevel 1 (
        echo [ERROR] The existing venv folder uses an unsupported Python. Delete the venv folder and run this file again.
        goto :fail
    )
)

echo [2/3] Installing libraries - this can take a few minutes the first time...
"venv\Scripts\python.exe" -m pip install --upgrade pip --disable-pip-version-check
"venv\Scripts\python.exe" -m pip install --prefer-binary -r "requirements.txt" --disable-pip-version-check
if errorlevel 1 (
    echo [ERROR] Library installation failed. Check your internet connection and read the messages above.
    goto :fail
)

echo [3/3] Checking your setup...
"venv\Scripts\python.exe" check_setup.py --deps
if errorlevel 1 (
    echo [ERROR] A required library is installed but cannot be imported on this Python version.
    echo         The exact error is shown above. Install Python 3.12, delete the venv folder, and run this file again.
    goto :fail
)

echo.
echo Setup finished. Start NOVA with run_nova.bat
if /i not "%~1"=="/nopause" pause
exit /b 0

:fail
echo.
echo Setup did not finish. Fix the problem above and run setup_windows.bat again.
if /i not "%~1"=="/nopause" pause
exit /b 1
