@echo off
setlocal
cd /d "%~dp0"
echo ==========================================
echo  YouTube Channel Analyzer - Windows build
echo ==========================================
where py >nul 2>nul
if errorlevel 1 (
  echo Python 3.11 or newer was not found. Install Python from python.org and enable Add Python to PATH.
  pause
  exit /b 1
)
if not exist .venv\Scripts\python.exe py -3 -m venv .venv
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
if errorlevel 1 goto failed
python -m pip install -r requirements-dev.txt
if errorlevel 1 goto failed
python -m PyInstaller --noconfirm --clean --windowed --name YouTubeChannelAnalyzer --onefile --collect-all yt_dlp --collect-all PySide6 src\yt_analyzer.py
if errorlevel 1 goto failed
echo.
echo Build complete: dist\YouTubeChannelAnalyzer.exe
echo Copy this EXE and your .md channel list to the computer where you will use it.
pause
exit /b 0
:failed
echo Build failed. Review the error above.
pause
exit /b 1
