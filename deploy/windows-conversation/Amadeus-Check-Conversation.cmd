@echo off
setlocal
cd /d "%~dp0" || exit /b 1
python -I -B -X utf8 "%~dp0Amadeus-Check-Conversation.pyz"
set "result=%errorlevel%"
if /i not "%~1"=="--no-pause" pause
exit /b %result%
