@echo off
setlocal
cd /d "%~dp0" || exit /b 2
set "PYTHON=python"
if exist ".venv\Scripts\python.exe" set "PYTHON=.venv\Scripts\python.exe"
if "%~1"=="" (
    "%PYTHON%" -B -X utf8 -m amadeus.windows_release status
    echo See doc\Windows-preview-release.md for verify, install, activate and launch.
    pause
    exit /b 0
)
"%PYTHON%" -B -X utf8 -m amadeus.windows_release %*
exit /b %ERRORLEVEL%
