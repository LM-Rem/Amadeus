@echo off
setlocal
cd /d "%~dp0"
if "%~1"=="" goto bare
if /i "%~1"=="/kurisu" goto kurisu
echo Usage: Amadeus-Web-Avatar-Lab.cmd [/kurisu]
exit /b 2
:bare
python -B -X utf8 -m research.clients.web_avatar_lab_launcher --choose-project-model
goto end
:kurisu
python -B -X utf8 -m research.clients.web_avatar_lab_launcher --model-dir "%~dp0assets\live2d\kurisu-new" --runtime-dir "%~dp0assets\live2d\runtime"
:end
pause
