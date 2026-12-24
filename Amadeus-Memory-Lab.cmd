@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" -B -X utf8 -m research.clients.web_memory_lab225
) else (
  python -B -X utf8 -m research.clients.web_memory_lab225
)
if errorlevel 1 pause
