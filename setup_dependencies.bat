@echo off
setlocal
cd /d "%~dp0"
echo ==========================================
echo  YouTube Analyzer - one-time setup
echo ==========================================
where py >nul 2>nul
if errorlevel 1 (
  echo [PYTHON_NOT_FOUND] Install Python 3.11 or newer and enable the Python Launcher.
  pause
  exit /b 1
)
if not exist .venv\Scripts\python.exe py -3 -m venv .venv
if errorlevel 1 goto failed
if exist dependencies\wheelhouse (
  echo Installing from the separate offline dependency bundle...
  .venv\Scripts\python.exe -m pip install --no-index --find-links dependencies\wheelhouse -r requirements.txt
) else (
  echo Installing dependencies from PyPI. This is only needed once per folder.
  .venv\Scripts\python.exe -m pip install -r requirements.txt
)
if errorlevel 1 goto failed
echo.
echo Setup complete. Use run.bat to start the app.
pause
exit /b 0
:failed
echo [DEPENDENCY_INSTALL_FAILED] Review the error above. If using the wheelhouse, extract the dependency ZIP into this same folder.
pause
exit /b 1
