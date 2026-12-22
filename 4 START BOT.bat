@echo off
cd /d "%~dp0"
title IHX bot - real run
call "%~dp0_python.bat"
if errorlevel 1 exit /b 1
"%PY%" bot.py --pick --step
echo.
pause
