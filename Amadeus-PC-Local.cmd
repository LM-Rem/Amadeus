@echo off
setlocal
cd /d "%~dp0"
set "PYTHONDONTWRITEBYTECODE=1"
set "PYTHONNOUSERSITE=1"
set "PY_EXE=python"
if exist ".venv\Scripts\python.exe" set "PY_EXE=.venv\Scripts\python.exe"
if "%~1"=="" (
  "%PY_EXE%" -B -X utf8 -m amadeus.web_live_replication --help
  echo.
  echo See doc/PC-local-entry.md for setup and usage.
  pause
  exit /b 0
)
"%PY_EXE%" -B -X utf8 -m amadeus.web_live_replication %*
set "RC=%errorlevel%"
endlocal & exit /b %RC%
