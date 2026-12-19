@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "ADB=D:\Code\AndroidSDK\platform-tools\adb.exe"
if defined ANDROID_HOME set "ADB=%ANDROID_HOME%\platform-tools\adb.exe"
if not exist "%ADB%" set "ADB=adb.exe"
echo Amadeus USB - Connect one trusted Android phone with USB debugging enabled.
"%ADB%" -d reverse --no-rebind tcp:38194 tcp:38194
if errorlevel 1 (
    echo USB connection unavailable or port already in use. See doc/Android USB instructions.
    pause
    exit /b 1
)
set "PYTHON=python"
if exist ".venv\Scripts\python.exe" set "PYTHON=.venv\Scripts\python.exe"
"%PYTHON%" -X utf8 -m amadeus.desktop --phone --local --model gemma4:12b-it-q4_K_M
set "RESULT=%ERRORLEVEL%"
"%ADB%" -d reverse --remove tcp:38194
if not "%RESULT%"=="0" pause
exit /b %RESULT%
