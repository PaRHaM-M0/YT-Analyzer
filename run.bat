@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title YouTube Channel Analyzer

rem A PyInstaller onedir build may be placed here by the Windows build workflow.
if exist "app\YouTubeChannelAnalyzer\YouTubeChannelAnalyzer.exe" (
    start "" "app\YouTubeChannelAnalyzer\YouTubeChannelAnalyzer.exe"
    exit /b 0
)

set "PY="
where python >nul 2>nul && set "PY=python"
if not defined PY where py >nul 2>nul && set "PY=py -3"
if not defined PY (
    echo [ERROR] Python 3.10+ was not found. Install Python and enable Add to PATH.
    pause
    exit /b 1
)

%PY% -c "import PySide6, yt_dlp" >nul 2>nul
if errorlevel 1 (
    echo [INFO] Required dependencies are missing; starting setup...
    call setup_dependencies.bat
    if errorlevel 1 (
        echo [ERROR] Dependency setup failed.
        pause
        exit /b 1
    )
)

%PY% src\yt_analyzer.py
if errorlevel 1 (
    echo.
    echo [ERROR] The application exited with an error. See the messages above.
    pause
)
endlocal
