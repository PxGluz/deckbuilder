@echo off
rem Starts the app and opens it in the browser. Options are passed on,
rem e.g.  run.bat --port 9000
setlocal
title Proxy Deck Builder
cd /d "%~dp0"
set "VPY=.venv\Scripts\python.exe"
if exist "%VPY%" goto ready
echo The app isn't set up yet, starting setup first.
call "%~dp0setup.bat"
if errorlevel 1 exit /b 1

:ready
if not "%~1"=="" goto start
rem already running? then just open it
"%VPY%" -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8765/api/games', timeout=2)" >nul 2>nul
if errorlevel 1 goto start
echo The app is already running, opening it in your browser.
start "" http://127.0.0.1:8765/
exit /b 0

:start
echo Starting... close this window (or press Ctrl+C) to stop the app.
echo.
"%VPY%" deckbuilder.py %*
if not errorlevel 1 exit /b 0
echo.
echo The app stopped with an error (see above). If a package is missing, run setup.bat.
pause
exit /b 1
