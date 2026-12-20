@echo off
setlocal
cd /d "%~dp0" || exit /b 1
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -B -X utf8 -m amadeus.p9_pilot_desktop %*
) else (
    python -B -X utf8 -m amadeus.p9_pilot_desktop %*
)
exit /b %errorlevel%
