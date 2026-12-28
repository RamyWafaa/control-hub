@echo off
rem Lets Control Hub start with this computer, before anybody signs in. Windows asks for permission once.
net session >nul 2>&1
if errorlevel 1 (
  powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
  exit /b
)
cd /d "%~dp0.."
".venv\Scripts\python.exe" launchers\install.py boot
echo.
pause
