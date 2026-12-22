@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" -B -X utf8 -m research.clients.web_studio_launcher
) else (
  python -B -X utf8 -m research.clients.web_studio_launcher
)
if errorlevel 1 pause
