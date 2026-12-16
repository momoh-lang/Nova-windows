@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
echo ================================
echo   NOVA - Windows build
echo ================================
echo Builds dist\NOVA\NOVA.exe, release\NOVA-Portable.zip and, if Inno Setup 6 is installed, release\NOVA-Setup.exe.
echo.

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
    echo [ERROR] Python was not found. Install Python 3.12 from https://www.python.org/downloads/ and run again.
    goto :fail
)
%PY% -c "import sys; sys.exit(0 if (3,10) <= sys.version_info[:2] <= (3,14) else 1)"
if errorlevel 1 (
    echo [ERROR] Unsupported Python version. NOVA needs Python 3.10 to 3.14.
    goto :fail
)

if not exist ".build-venv\Scripts\python.exe" (
    echo [1/7] Creating build environment...
    %PY% -m venv ".build-venv"
    if errorlevel 1 goto :fail
)
set "BPY=.build-venv\Scripts\python.exe"

echo [2/7] Installing build requirements...
"%BPY%" -m pip install --upgrade pip --disable-pip-version-check
"%BPY%" -m pip install --prefer-binary -r requirements-build.txt --disable-pip-version-check
if errorlevel 1 goto :fail

echo [3/7] Checking the icon...
if not exist "assets\icons\nova.ico" "%BPY%" tools\make_icon.py
if errorlevel 1 goto :fail

if /i "%~1"=="/skiptests" goto :build
echo [4/7] Running the test suite...
"%BPY%" run_tests.py
if errorlevel 1 (
    echo [ERROR] Tests failed. Fix them or pass /skiptests to build anyway.
    goto :fail
)

:build
echo [5/7] Building NOVA.exe with PyInstaller...
"%BPY%" -m PyInstaller --noconfirm --clean --distpath dist --workpath build packaging\nova.spec
if errorlevel 1 goto :fail
if not exist "dist\NOVA\NOVA.exe" goto :fail

echo Self-test of the packaged app...
"dist\NOVA\NOVA.exe" --selftest
if errorlevel 1 (
    echo [ERROR] The packaged app failed its self-test. See the FAIL lines above.
    goto :fail
)

echo [6/7] Building the portable ZIP and the installer...
"%BPY%" tools\make_portable.py dist\NOVA release\NOVA-Portable.zip
if errorlevel 1 goto :fail

set "ISCC="
if exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if exist "%ProgramFiles%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if not defined ISCC (
    echo [WARNING] Inno Setup 6 was not found, so NOVA-Setup.exe was NOT built.
    echo           Install it from https://jrsoftware.org/isdl.php and run this file again.
    set "NOSETUP=1"
) else (
    "%ISCC%" packaging\NOVA.iss
    if errorlevel 1 goto :fail
)

echo [7/7] Checksums and verification...
"%BPY%" tools\release_checksums.py
if errorlevel 1 goto :fail
if defined NOSETUP (
    "%BPY%" tools\verify_release.py
) else (
    "%BPY%" tools\verify_release.py --require-installer
)
if errorlevel 1 goto :fail

echo.
echo Build finished. Outputs are in the release folder.
if /i not "%~1"=="/nopause" pause
exit /b 0

:fail
echo.
echo Build did not finish. Fix the problem above and run build_windows.bat again.
if /i not "%~1"=="/nopause" pause
exit /b 1
