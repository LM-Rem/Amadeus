@echo off
setlocal
cd /d "%~dp0" || exit /b 1
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -X utf8 -m amadeus.desktop --local --model gemma4:12b-it-q4_K_M --persona kurisu-v5
) else (
    python -X utf8 -m amadeus.desktop --local --model gemma4:12b-it-q4_K_M --persona kurisu-v5
)
if errorlevel 1 pause
endlocal
