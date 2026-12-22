@echo off
cd /d "%~dp0"
title IHX bot - advanced
call "%~dp0_python.bat"
if errorlevel 1 exit /b 1
"%PY%" bot.py %*
echo.
pause
