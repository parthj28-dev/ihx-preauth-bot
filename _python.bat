@echo off
rem Used by the other files: finds the Python that SETUP installed.
set "PY=%~dp0.venv\Scripts\python.exe"
if not exist "%PY%" goto notready
"%PY%" -c "import playwright, pandas, openpyxl, yaml" >nul 2>&1
if not errorlevel 1 exit /b 0
:notready
echo The bot is not set up in this folder yet.
echo Double-click "1 SETUP - first time only.bat" first.
echo.
pause
exit /b 1
