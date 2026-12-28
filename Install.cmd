@echo off
setlocal
title Control Hub setup
cd /d "%~dp0"
echo.
echo  Setting up Control Hub in this folder:
echo  %~dp0
echo  Keep the folder here afterwards. To move it, move it first and run this file again.
echo.

set "PY="
for %%V in (3.13 3.12 3.11 3.10) do if not defined PY py -%%V -c "" >nul 2>nul && set "PY=py -%%V"
if not defined PY python -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>nul && set "PY=python"
if not defined PY (
  echo  Control Hub needs Python 3.10 or newer, and it is not on this computer.
  echo  Get it from https://www.python.org/downloads/ and run this file again.
  goto :failed
)

if not exist ".venv\Scripts\python.exe" %PY% -m venv .venv || goto :failed
echo  Getting what it needs. This can take a minute.
".venv\Scripts\python.exe" -m pip install --quiet --disable-pip-version-check -r requirements.txt || goto :failed

if /i "%~1"=="try" (
  echo  Trying it without installing. Open http://127.0.0.1:8850 and close this window to stop it.
  ".venv\Scripts\python.exe" -X utf8 -m hub
  exit /b
)

".venv\Scripts\python.exe" -X utf8 launchers\install.py || goto :failed
echo.
echo  Done. The hub opens now and helps you to choose your apps.
call "launchers\Open Control Hub.cmd"
pause
exit /b 0

:failed
echo.
echo  The setup stopped. The lines above say why. You can run it again.
pause
exit /b 1
