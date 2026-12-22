@echo off
setlocal
cd /d "%~dp0"
set "PYTHONDONTWRITEBYTECODE=1"
set "PYTHONNOUSERSITE=1"
if /i "%~1"=="/check" goto :check
if not "%~1"=="" exit /b 2
python -B -X utf8 -m amadeus.daily99 --preview
if errorlevel 1 pause
exit /b
:check
python -B -X utf8 -m amadeus.daily99 --self-check
exit /b %errorlevel%
