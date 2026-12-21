@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title YouTube Channel Analyzer - Data API Edition

set "PY="
where python >nul 2>nul && set "PY=python"
if not defined PY where py >nul 2>nul && set "PY=py -3"
if not defined PY (
    echo [ERROR] Python 3.10+ was not found. Install Python and enable Add to PATH.
    pause
    exit /b 1
)

%PY% -c "import PySide6" >nul 2>nul
if errorlevel 1 (
    echo [INFO] PySide6 Essentials is missing. Installing the GUI dependency...
    %PY% -m pip install "PySide6-Essentials>=6.7"
    if errorlevel 1 (
        echo [ERROR] PySide6 installation failed.
        pause
        exit /b 1
    )
)

%PY% src\yt_api_analyzer.py
if errorlevel 1 (
    echo.
    echo [ERROR] The API edition exited with an error. See the messages above.
    pause
)
endlocal
