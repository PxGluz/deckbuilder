@echo off
rem One-time setup: finds Python, makes a private .venv next to this file and
rem installs the packages into it. Safe to run again (it repairs / updates).
setlocal
title Proxy Deck Builder - setup
cd /d "%~dp0"
set "CHECK=import sys; sys.exit(sys.version_info[:2] < (3, 10))"

echo.
echo [1/4] Looking for Python 3.10 or newer...
call :findpython
if defined PY goto havepython
echo   Not found.
set "ANS="
set /p "ANS=  Install Python 3.12 now with winget? [y/N] "
if /i not "%ANS%"=="y" goto nopython
winget install --id Python.Python.3.12 -e --scope user
call :findpython
if not defined PY goto nopython

:havepython
%PY% -c "import sys; print('  Using Python', sys.version.split()[0], 'at', sys.executable)"

echo.
echo [2/4] Preparing the .venv folder...
set "VPY=.venv\Scripts\python.exe"
if not exist "%VPY%" goto makevenv
"%VPY%" -c "%CHECK%" >nul 2>nul
if not errorlevel 1 goto havevenv
echo   The existing .venv doesn't work any more, rebuilding it.
:makevenv
%PY% -m venv --clear .venv
if errorlevel 1 goto failed
:havevenv
echo   Ready.

echo.
echo [3/4] Installing packages (a few minutes the first time)...
"%VPY%" -m pip install --disable-pip-version-check --prefer-binary -r requirements.txt
if errorlevel 1 goto failed
"%VPY%" -m pip install --disable-pip-version-check --prefer-binary psd-tools aggdraw
if errorlevel 1 echo   NOTE: the Card Maker packages failed to install. Everything else works.
"%VPY%" -c "import cv2, numpy, pymupdf, PIL"
if errorlevel 1 goto failed

echo.
echo [4/4] Online play (optional)...
where cloudflared >nul 2>nul
if not errorlevel 1 goto havecf
if exist "%ProgramFiles(x86)%\cloudflared\cloudflared.exe" goto havecf
if exist "%ProgramFiles%\cloudflared\cloudflared.exe" goto havecf
echo   Hosting a table for a friend over the internet needs Cloudflare's free
echo   "cloudflared" program. Everything else works without it.
set "ANS="
set /p "ANS=  Install cloudflared now with winget? [y/N] "
if /i not "%ANS%"=="y" goto skipcf
winget install --id Cloudflare.cloudflared -e
if errorlevel 1 echo   NOTE: that didn't work. Run setup.bat again to retry.
goto done
:skipcf
echo   Skipped. Run setup.bat again if you want it later.
goto done
:havecf
echo   cloudflared is already installed.

:done
echo.
echo Setup finished. Double-click run.bat to start the app.
echo For a game with no cards yet, press "Refresh libraries" in the app.
echo.
pause
exit /b 0

:nopython
echo.
echo Python 3.10 or newer is needed. Get it from https://www.python.org/downloads/
echo then run setup.bat again.
echo.
pause
exit /b 1

:failed
echo.
echo Setup did NOT finish: see the error above, then run setup.bat again.
echo.
pause
exit /b 1

rem Sets PY to a working Python. Each one is run, not just looked up, because
rem Windows ships a "python" that only opens the Microsoft Store.
:findpython
set "PY="
py -3 -c "%CHECK%" >nul 2>nul
if not errorlevel 1 set "PY=py -3" & exit /b
python -c "%CHECK%" >nul 2>nul
if not errorlevel 1 set "PY=python" & exit /b
rem just installed: not on this window's PATH yet
set "NEWPY=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if exist "%NEWPY%" set PY="%NEWPY%"
exit /b
