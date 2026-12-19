@echo off
setlocal
cd /d "%~dp0" || exit /b 2
set "PYTHON="
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -I -S -B -c "import sys" >nul 2>nul
    if errorlevel 1 (
        echo The project's .venv Python cannot start. Repair this environment with a working local Python 3.13+ before using the original launcher. 1>&2
        if "%~1"=="" pause
        exit /b 2
    )
    set "PYTHON=.venv\Scripts\python.exe"
)
if not defined PYTHON for /f "delims=" %%P in ('where python.exe 2^>nul') do (
    if /i not "%%~dpP"=="%LOCALAPPDATA%\Microsoft\WindowsApps\" if not defined PYTHON set "PYTHON=%%P"
)
if not defined PYTHON (
    echo No local Python interpreter found. Install Python 3.13+ with Tcl/Tk, verify python.exe is on PATH, then retry. 1>&2
    if "%~1"=="" pause
    exit /b 2
)
"%PYTHON%" -B -X utf8 -m amadeus.startup_check %*
set "RESULT=%ERRORLEVEL%"
if "%~1"=="" pause
exit /b %RESULT%

