@echo off
cd /d "%~dp0"
chcp 936 >nul
set PYTHONIOENCODING=utf-8

for /f "tokens=5" %%a in ('netstat -ano ^| findstr ":8649" ^| findstr "LISTENING"') do (
    taskkill /F /PID %%a >nul 2>&1
    timeout /t 1 /nobreak >nul
)
echo Starting service (debug mode)...
"%~dp0venv\Scripts\python.exe" app.py
echo Service exited. Press any key to close...
pause
