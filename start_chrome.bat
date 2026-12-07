@echo off
rem Opens the bot's own Chrome window. Log in to IHX here once, then leave it open.
cd /d "%~dp0"
start "" chrome --remote-debugging-port=9222 --user-data-dir="%~dp0browser_profile" --no-first-run "https://provider.ihx.in/claims/in-patient"
