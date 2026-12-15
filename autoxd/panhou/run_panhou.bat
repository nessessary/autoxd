@echo off
setlocal
set REDIS_HOME=G:\redis64-latest
set REDIS_PORT=6379
rem keep: leave redis running for rerunning test_four_avg.py
set KEEP=0
if /i "%~1"=="keep" set KEEP=1

rem start redis if not running
call :redis_ping
if "%PING%"=="PONG" goto redis_ready

rem use a dedicated rdb name, do not load the old dump.rdb (save is off)
start "" /b /d "%REDIS_HOME%" redis-server.exe redis.conf --dbfilename autoxd_run.rdb

set /a tries=0
:wait_redis
call :redis_ping
if "%PING%"=="PONG" goto redis_ready
set /a tries+=1
if %tries% geq 120 goto redis_fail
rem wait 1s for the server to finish loading
ping -n 2 127.0.0.1 >nul
goto wait_redis

:redis_fail
echo redis start failed: %REDIS_HOME%
exit /b 1

:redis_ready
if exist html\*.* del /q html\*.*
python bankuai_zhishu.py -noguba
set RC=%ERRORLEVEL%
if %RC%==0 python test_four_avg.py
if %RC%==0 set RC=%ERRORLEVEL%

rem stop redis without saving unless keep
if "%KEEP%"=="0" "%REDIS_HOME%\redis-cli.exe" -h 127.0.0.1 -p %REDIS_PORT% shutdown nosave >nul 2>&1
if "%KEEP%"=="1" echo redis kept running: stop with %REDIS_HOME%\redis-cli.exe -h 127.0.0.1 -p %REDIS_PORT% shutdown nosave
exit /b %RC%

:redis_ping
set PING=
for /f "usebackq delims=" %%i in (`"%REDIS_HOME%\redis-cli.exe" -h 127.0.0.1 -p %REDIS_PORT% ping 2^>nul`) do set PING=%%i
goto :eof
