@echo off
cd /d "%~dp0"
echo.
echo  This stops Control Hub and removes it from the Windows startup.
echo  Your apps and this folder stay as they are.
echo.
choice /m " Remove it"
if errorlevel 2 exit /b 0
".venv\Scripts\python.exe" -X utf8 launchers\install.py remove
pause
