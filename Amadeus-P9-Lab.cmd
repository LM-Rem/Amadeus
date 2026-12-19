@echo off
setlocal
cd /d "%~dp0" || exit /b 2
set "PYTHON=python"
if exist ".venv\Scripts\python.exe" set "PYTHON=.venv\Scripts\python.exe"
if /i "%~1"=="--no-pause" goto nopause
"%PYTHON%" -B -X utf8 -m amadeus.p9_lab %*
set "RESULT=%ERRORLEVEL%"
if "%~1"=="" pause
exit /b %RESULT%
:nopause
"%PYTHON%" -B -X utf8 -m amadeus.p9_lab
exit /b %ERRORLEVEL%

