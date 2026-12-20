@echo off
setlocal
cd /d "%~dp0" || exit /b 2
set "PYTHON=python"
if exist ".venv\Scripts\python.exe" set "PYTHON=.venv\Scripts\python.exe"
"%PYTHON%" -B -X utf8 -m tools.first_story_gate %*
exit /b %ERRORLEVEL%
