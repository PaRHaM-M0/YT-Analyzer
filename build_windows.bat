@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title Build YouTube Channel Analyzer for Windows

set "PY="
where python >nul 2>nul && set "PY=python"
if not defined PY where py >nul 2>nul && set "PY=py -3"
if not defined PY (
    echo [ERROR] Python 3.10+ was not found. Install Python and enable Add to PATH.
    pause
    exit /b 1
)

%PY% -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)"
if errorlevel 1 (
    echo [ERROR] Python 3.10 or newer is required.
    pause
    exit /b 1
)

if not exist ".venv-build\Scripts\python.exe" (
    echo [INFO] Creating an isolated build environment...
    %PY% -m venv .venv-build
    if errorlevel 1 goto :failed
)

call ".venv-build\Scripts\activate.bat"
if errorlevel 1 goto :failed

echo [INFO] Installing application and build dependencies...
python -m pip install --upgrade pip
if errorlevel 1 goto :failed
python -m pip install -r requirements.txt pyinstaller
if errorlevel 1 goto :failed

echo [INFO] Building the Windows application. This may take several minutes...
python -m PyInstaller --noconfirm --clean --windowed --onedir ^
  --name YouTubeChannelAnalyzer ^
  --collect-all PySide6 ^
  --collect-all yt_dlp ^
  --distpath dist --workpath build ^
  src\yt_analyzer.py
if errorlevel 1 goto :failed

if exist "dist\YouTubeChannelAnalyzer-windows.zip" del /q "dist\YouTubeChannelAnalyzer-windows.zip"
echo [INFO] Creating a ZIP of the complete application folder...
powershell -NoProfile -ExecutionPolicy Bypass -Command "Compress-Archive -Path 'dist\YouTubeChannelAnalyzer' -DestinationPath 'dist\YouTubeChannelAnalyzer-windows.zip' -Force"
if errorlevel 1 goto :failed

echo.
echo [SUCCESS] Windows app built:
echo   EXE: dist\YouTubeChannelAnalyzer\YouTubeChannelAnalyzer.exe
echo   ZIP: dist\YouTubeChannelAnalyzer-windows.zip
echo Copy or share the entire folder, or use the ZIP. The EXE needs its _internal folder beside it.
pause
exit /b 0

:failed
echo.
echo [ERROR] Build failed. Review the error above and verify Python, pip, and internet access.
pause
exit /b 1
