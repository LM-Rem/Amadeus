@echo off
setlocal
cd /d "%~dp0" || exit /b 1
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -X utf8 -m amadeus.desktop --local --model Qwen3.6-35B-M:latest
) else (
    python -X utf8 -m amadeus.desktop --local --model Qwen3.6-35B-M:latest
)
if errorlevel 1 pause
endlocal
