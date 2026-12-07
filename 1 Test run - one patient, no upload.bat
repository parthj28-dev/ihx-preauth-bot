@echo off
cd /d "%~dp0"
title IHX bot - test run
set "URN="
set /p URN=Type the patient's URN and press Enter: 
if not defined URN (
  echo No URN typed. Close this window and try again.
  pause
  exit /b
)
set "URN=%URN: =%"
python bot.py --slow --no-upload --only %URN%
echo.
pause
