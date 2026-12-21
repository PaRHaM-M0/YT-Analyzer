@echo off
setlocal
cd /d "%~dp0"

set "PY=python"
where python >nul 2>nul
if errorlevel 1 (
    where py >nul 2>nul
    if errorlevel 1 (
        echo [ERROR] Python 3.10+ was not found. Install Python and enable the launcher or PATH entry.
        pause
        exit /b 1
    )
    set "PY=py -3"
)

%PY% -c "import PySide6" >nul 2>nul
if errorlevel 1 (
    echo [ERROR] PySide6 Essentials is not installed.
    echo Run this once from this folder: %PY% -m pip install -r requirements-api.txt
    pause
    exit /b 1
)

%PY% src\yt_api_analyzer.py
if errorlevel 1 (
    echo.
    echo [ERROR] The app exited with an error. See the messages above.
    pause
)
endlocal
