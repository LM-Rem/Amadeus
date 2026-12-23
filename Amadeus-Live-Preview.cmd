@echo off
setlocal
cd /d "%~dp0"
set "PYTHONDONTWRITEBYTECODE=1"
set "PYTHONNOUSERSITE=1"
set "PREVIEW_DIR=%LOCALAPPDATA%\Amadeus-Live-Preview-v122"
if not exist "%PREVIEW_DIR%" mkdir "%PREVIEW_DIR%"
set "PY_EXE=python"
if exist ".venv\Scripts\python.exe" set "PY_EXE=.venv\Scripts\python.exe"
"%PY_EXE%" -B -X utf8 -m amadeus.web_live_preview --interactive --db-dir "%PREVIEW_DIR%" --port 8779 %*
set "RC=%errorlevel%"
if not "%RC%"=="0" pause
endlocal & exit /b %RC%
