@echo off
cd /d "%~dp0"
title IHX bot - check patients
call "%~dp0_python.bat"
if errorlevel 1 exit /b 1
echo Checking every pending patient. IHX is not opened.
"%PY%" bot.py --check-only
echo.
pause
