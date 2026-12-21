@echo off
cd /d "%~dp0"
title IHX bot - check patients only
echo Checks every pending patient (data, documents, Aadhaar card). IHX is not opened.
echo.
python bot.py --check-only
echo.
pause
