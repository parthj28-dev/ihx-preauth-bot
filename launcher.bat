@echo off
cd /d "%~dp0"
call "%~dp0_python.bat"
if errorlevel 1 exit /b 1
set "PYW=pythonw"
if exist "%~dp0.venv\Scripts\pythonw.exe" set "PYW=%~dp0.venv\Scripts\pythonw.exe"
start "" "%PYW%" launcher.py %*
