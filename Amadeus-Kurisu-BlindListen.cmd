@echo off
setlocal
cd /d "%~dp0" || exit /b 1
if not exist "build\kurisu-pilot\listen\index.html" (
    echo The local 0.6B audition has not been built on this computer.
    echo See doc\handoff\2026-12-19-11-kurisu-pilot.md.
    pause
    exit /b 1
)
if /i "%~1"=="--check" exit /b 0
start "" "%CD%\build\kurisu-pilot\listen\index.html"
endlocal
