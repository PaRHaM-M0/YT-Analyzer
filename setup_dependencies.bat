@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title Setup Dependencies - YouTube Channel Analyzer

rem Install only modules that are actually absent. Existing packages are not
rem reinstalled. The local wheelhouse is optional; otherwise PyPI is used.
set "PY="
where python >nul 2>nul && set "PY=python"
if not defined PY where py >nul 2>nul && set "PY=py -3"
if not defined PY (
    echo [ERROR] Python was not found. Install Python 3.10+ and enable Add to PATH.
    pause
    exit /b 1
)

%PY% -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)"
if errorlevel 1 (
    echo [ERROR] Python 3.10 or newer is required.
    pause
    exit /b 1
)

set "MISSING="
%PY% -c "import PySide6" >nul 2>nul
if errorlevel 1 set "MISSING=%MISSING% PySide6-Essentials"
%PY% -c "import yt_dlp" >nul 2>nul
if errorlevel 1 set "MISSING=%MISSING% yt-dlp"

if not defined MISSING (
    echo [OK] PySide6 and yt-dlp are already installed. Nothing to install.
    %PY% -c "import PySide6, yt_dlp; print('     PySide6 %s; yt-dlp %s' % (PySide6.__version__, yt_dlp.version.__version__))"
    goto :nodecheck
)

echo [INFO] Missing dependencies:%MISSING%
if exist "wheelhouse\*.whl" (
    echo [INFO] Installing only missing packages from local wheelhouse...
    %PY% -m pip install --no-index --find-links wheelhouse%MISSING%
) else (
    echo [INFO] Installing only missing packages from PyPI...
    %PY% -m pip install%MISSING%
)
if errorlevel 1 (
    echo [ERROR] Dependency installation failed. Check internet access or wheelhouse contents.
    pause
    exit /b 1
)

echo [OK] Missing dependencies installed.

:nodecheck
echo Checking supported JavaScript runtimes...
%PY% -c "import sys; sys.path.insert(0, 'src'); import analyzer_core as c; r=c.detect_js_runtimes(); print('     Supported runtimes: ' + ', '.join(r) if r else '     No supported runtime found'); raise SystemExit(0 if r else 1)"
if errorlevel 1 (
    echo [WARNING] Install a supported Node.js, Deno, Bun, or QuickJS runtime if YouTube extraction fails.
)
endlocal
