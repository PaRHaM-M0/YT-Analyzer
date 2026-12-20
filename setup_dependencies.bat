@echo off
setlocal
cd /d "%~dp0"
echo ==========================================
echo  YouTube Analyzer - dependency check
echo ==========================================
where py >nul 2>nul
if errorlevel 1 (
  echo [PYTHON_NOT_FOUND] Install Python 3.11 or newer and enable the Python Launcher.
  pause
  exit /b 1
)
set NEED_QT=0
set NEED_YTDLP=0
py -3 -c "import PySide6.QtWidgets" >nul 2>nul
if errorlevel 1 set NEED_QT=1
py -3 -c "import yt_dlp" >nul 2>nul
if errorlevel 1 set NEED_YTDLP=1
if "%NEED_QT%%NEED_YTDLP%"=="00" (
  echo [OK] PySide6 and yt-dlp are already installed. Nothing to download.
  exit /b 0
)
if exist dependencies\wheelhouse (
  echo Installing only missing packages from the local dependency bundle...
) else (
  echo Installing only missing packages from PyPI...
)
if "%NEED_QT%"=="1" (
  echo [MISSING] PySide6.QtWidgets
  if exist dependencies\wheelhouse (
    py -3 -m pip install --user --no-index --find-links dependencies\wheelhouse "PySide6-Essentials>=6.10,<7"
  ) else (
    py -3 -m pip install --user "PySide6-Essentials>=6.10,<7"
  )
  if errorlevel 1 goto failed
)
if "%NEED_YTDLP%"=="1" (
  echo [MISSING] yt-dlp
  if exist dependencies\wheelhouse (
    py -3 -m pip install --user --no-index --find-links dependencies\wheelhouse yt-dlp
  ) else (
    py -3 -m pip install --user yt-dlp
  )
  if errorlevel 1 goto failed
)
echo.
echo Dependency check complete. Existing packages were left alone.
exit /b 0
:failed
echo [DEPENDENCY_INSTALL_FAILED] Could not install the missing package. Review the error above.
pause
exit /b 1
