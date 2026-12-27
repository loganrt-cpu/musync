@echo off
cd /d "%~dp0"

rem .venv only works on the PC that made it. If it is missing, or came along
rem when someone copied this folder, make a new one.
.venv\Scripts\python.exe -c "import sys" >nul 2>&1 && goto :check_packages
echo Setting up for this PC, this can take a minute...
if exist .venv rmdir /s /q .venv
py -3 -m venv .venv >nul 2>&1
if not exist .venv\Scripts\python.exe python -m venv .venv >nul 2>&1
if not exist .venv\Scripts\python.exe goto :no_python

:check_packages
rem Install again whenever requirements.txt has changed since last time.
fc /b requirements.txt .venv\installed.txt >nul 2>&1 && goto :launch
echo Installing what the app needs...
rem The versions it's tested with, or else what there is for this version of Python.
set install=.venv\Scripts\python.exe -m pip install --disable-pip-version-check -r requirements.txt
%install% -c packaging\constraints.txt 2>nul || %install% || goto :failed
copy /y requirements.txt .venv\installed.txt >nul

:launch
start "" .venv\Scripts\pythonw.exe -m musync
exit /b 0

:no_python
echo.
echo Python isn't installed. Get it from https://www.python.org/downloads/
echo then run this file again.
pause
exit /b 1

:failed
echo.
echo Installing failed. Check your internet connection, and that you have
echo Python 3.10 or newer, then run this file again.
pause
exit /b 1
