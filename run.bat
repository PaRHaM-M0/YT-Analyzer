@echo off
setlocal
cd /d "%~dp0"
py -3 -c "import PySide6.QtWidgets; import yt_dlp" >nul 2>nul
if errorlevel 1 (
  echo One or more required modules are missing. Checking dependencies now...
  call setup_dependencies.bat
  if errorlevel 1 exit /b 1
)
py -3 -c "import PySide6.QtWidgets; import yt_dlp" >nul 2>nul
if errorlevel 1 (
  echo [DEPENDENCY_CHECK_FAILED] Required modules are still unavailable to the Python launcher.
  echo Check which Python installation has PySide6, then launch with that interpreter.
  pause
  exit /b 1
)
py -3 src\yt_analyzer.py
if errorlevel 1 (
  echo [APPLICATION_EXITED_WITH_ERROR] See the traceback above.
  pause
)
