@echo off
cd /d "%~dp0"
title IHX bot - practice run
call "%~dp0_python.bat"
if errorlevel 1 exit /b 1
echo PRACTICE: fills the form slowly and uploads no documents. Do not click Submit.
"%PY%" bot.py --pick --slow --no-upload
echo.
pause
