@echo off
setlocal
cd /d "%~dp0"
if not exist .venv\Scripts\pythonw.exe (
  echo [DEPENDENCY_ENV_MISSING] Run setup_dependencies.bat once before launching the app.
  pause
  exit /b 1
)
.venv\Scripts\pythonw.exe src\yt_analyzer.py
if errorlevel 1 (
  echo [APPLICATION_START_FAILED] Launching with console output for diagnostics...
  .venv\Scripts\python.exe src\yt_analyzer.py
  pause
)
