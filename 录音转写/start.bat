@echo off
cd /d "%~dp0"
chcp 936 >nul
set PYTHONIOENCODING=utf-8

echo ========================================
echo   Meeting Recorder Service (Auto-restart)
echo ========================================
echo.
echo Log: %~dp0server.log
echo (Close this window to stop service)
echo.

:loop
for /f "tokens=5" %%a in ('netstat -ano ^| findstr ":8649" ^| findstr "LISTENING"') do (
    taskkill /F /PID %%a >nul 2>&1
)
echo [Watchdog] Starting service at http://localhost:8649
echo [%date% %time%] Starting...
"%~dp0venv\Scripts\python.exe" app.py >> "%~dp0server.log" 2>&1
echo [%date% %time%] Exited, restarting in 3s...
timeout /t 3 /nobreak >nul
goto loop
