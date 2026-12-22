@echo off
rem Used by the other files: finds the Python that SETUP installed.
set "PY=python"
if exist "%~dp0.venv\Scripts\python.exe" set "PY=%~dp0.venv\Scripts\python.exe"
"%PY%" -c "import playwright, pandas, openpyxl, yaml" >nul 2>&1
if not errorlevel 1 exit /b 0
echo The bot is not set up on this computer yet.
echo Double-click "1 SETUP - first time only.bat" first.
echo.
pause
exit /b 1
