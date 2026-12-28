@echo off
rem Makes sure the hub is on, then opens its page.
schtasks /run /tn ControlHub >nul 2>&1
timeout /t 2 /nobreak >nul
start "" http://127.0.0.1:8850/
