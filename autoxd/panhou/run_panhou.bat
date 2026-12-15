@echo off
setlocal
if exist html\*.* del /q html\*.*
python bankuai_zhishu.py -noguba
set RC=%ERRORLEVEL%
if %RC%==0 python test_four_avg.py
if %RC%==0 set RC=%ERRORLEVEL%
exit /b %RC%
