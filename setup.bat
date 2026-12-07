@echo off
cd /d "%~dp0"
pip install -r requirements.txt
python -m playwright install chrome
pause
