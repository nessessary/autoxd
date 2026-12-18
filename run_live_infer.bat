@echo off
setlocal
cd /d "%~dp0"
set "PYTHONIOENCODING=utf-8"
set "CODE=%~1"
if "%CODE%"=="" set "CODE=002436"
"I:\conda_envs\live_infer\python.exe" -m autoxd.live_infer --code %CODE%
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" pause
exit /b %RC%
