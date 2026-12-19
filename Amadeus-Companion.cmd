@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "PYTHON=python"
if exist ".venv\Scripts\python.exe" set "PYTHON=.venv\Scripts\python.exe"
if not exist "build\amadeus_motion.dll" (
    "%PYTHON%" tools\build_motion.py
    if errorlevel 1 exit /b 1
)
"%PYTHON%" -X utf8 -m amadeus.desktop --companion --local --model gemma4:12b-it-q4_K_M
if errorlevel 1 pause
