@echo off
cd /d "%~dp0"
title IHX bot - setup
echo Setting up the IHX bot. This takes about 5 to 10 minutes and needs internet.
echo.
echo [1 of 3] Python
call :findpython
if defined PYCMD goto havepython
echo   Not found. Installing Python 3.12. Say Yes if Windows asks...
winget install -e --id Python.Python.3.12 --scope user --accept-source-agreements --accept-package-agreements
call :findpython
if defined PYCMD goto havepython
echo.
echo   Python could not be installed automatically. The download page will open now.
echo   Download Python, tick "Add python.exe to PATH" on the first screen, click Install Now,
echo   then double-click this setup file again.
start "" https://www.python.org/downloads/
pause
exit /b 1
:havepython
echo   OK
echo.
echo [2 of 3] Bot libraries. Please wait...
if not exist ".venv\Scripts\python.exe" %PYCMD% -m venv .venv
if not exist ".venv\Scripts\python.exe" goto failed
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements.txt
if errorlevel 1 goto failed
echo   OK
echo.
echo [3 of 3] Google Chrome
call :findchrome
if defined CHROME goto havechrome
echo   Not found. Installing Google Chrome. Say Yes if Windows asks...
winget install -e --id Google.Chrome --accept-source-agreements --accept-package-agreements
call :findchrome
if defined CHROME goto havechrome
echo   Chrome could not be installed automatically. Install it from the page that opens now.
start "" https://www.google.com/chrome/
pause
exit /b 1
:havechrome
echo   OK
echo.
echo SETUP FINISHED. You do not need to run this file again on this computer.
echo Next: open START HERE.txt
echo.
pause
exit /b 0

:failed
echo.
echo SETUP DID NOT FINISH. Check the internet connection and run this file again.
echo If it fails again, take a photo of this window.
pause
exit /b 1

:findpython
set "PYCMD="
if not defined PYCMD if exist "%LocalAppData%\Programs\Python\Python312\python.exe" set PYCMD="%LocalAppData%\Programs\Python\Python312\python.exe"
if not defined PYCMD if exist "%LocalAppData%\Programs\Python\Python313\python.exe" set PYCMD="%LocalAppData%\Programs\Python\Python313\python.exe"
if not defined PYCMD if exist "%ProgramFiles%\Python312\python.exe" set PYCMD="%ProgramFiles%\Python312\python.exe"
if not defined PYCMD if exist "%ProgramFiles%\Python313\python.exe" set PYCMD="%ProgramFiles%\Python313\python.exe"
if defined PYCMD exit /b 0
python -c "import sys; sys.exit(0 if sys.version_info[:2] in ((3,10),(3,11),(3,12),(3,13),(3,14)) else 1)" >nul 2>&1
if not errorlevel 1 set "PYCMD=python"
if defined PYCMD exit /b 0
py -3 -c "import sys; sys.exit(0 if sys.version_info[:2] in ((3,10),(3,11),(3,12),(3,13),(3,14)) else 1)" >nul 2>&1
if not errorlevel 1 set "PYCMD=py -3"
exit /b 0

:findchrome
set "CHROME="
if exist "%ProgramFiles%\Google\Chrome\Application\chrome.exe" set "CHROME=1"
if exist "%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe" set "CHROME=1"
if exist "%LocalAppData%\Google\Chrome\Application\chrome.exe" set "CHROME=1"
exit /b 0
