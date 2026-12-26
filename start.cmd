@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo See README.md to prepare Python and the three models.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -B -X utf8 check_setup.py
if errorlevel 1 (
  pause
  exit /b 1
)
start "" ".venv\Scripts\pythonw.exe" -B -X utf8 app.py
