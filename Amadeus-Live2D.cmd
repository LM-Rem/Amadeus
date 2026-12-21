@echo off
setlocal
cd /d "%~dp0" || exit /b 1
if /i "%~1"=="/legacy" goto legacy
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -X utf8 -m amadeus.desktop --local --model gemma4:12b-it-q4_K_M --live2d --voice F1 --avatar-model auto
) else (
    python -X utf8 -m amadeus.desktop --local --model gemma4:12b-it-q4_K_M --live2d --voice F1 --avatar-model auto
)
goto done
:legacy
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -X utf8 -m amadeus.desktop --local --model gemma4:12b-it-q4_K_M --live2d --voice F1 --avatar-model legacy
) else (
    python -X utf8 -m amadeus.desktop --local --model gemma4:12b-it-q4_K_M --live2d --voice F1 --avatar-model legacy
)
:done
if errorlevel 1 pause
endlocal
