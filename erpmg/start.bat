@echo off
title ERP U8 Monitor
set PORT=5805

echo ========================================
echo   ERP U8 Monitor - Starting...
echo ========================================
echo.

rem ===== Kill old server on port =====
echo Checking for existing server on port %PORT%...
for /f "tokens=5" %%a in ('netstat -ano ^| findstr ":%PORT% " ^| findstr LISTENING') do (
  echo Killing old process PID %%a...
  taskkill /F /PID %%a >nul 2>&1
)
timeout /t 2 /nobreak >nul

rem ===== Find a working Python (must have flask) =====
set PY_CMD=
for %%P in (
  "C:\Users\hongfeng.ji\AppData\Local\Programs\Python\Python312\python.exe"
  "python"
  "C:\Users\hongfeng.ji\.workbuddy\binaries\python\versions\3.13.12\python.exe"
) do (
  if "%PY_CMD%"=="" (
    %%~P -c "import flask" >nul 2>&1
    if not errorlevel 1 set PY_CMD=%%~P
  )
)

if "%PY_CMD%"=="" (
  echo [ERROR] No Python with Flask found.
  echo Please install Flask:  python -m pip install flask
  pause
  exit /b
)

echo Using Python: %PY_CMD%
%PY_CMD% --version
echo.

rem ===== Check pyodbc =====
%PY_CMD% -c "import pyodbc" 2>nul
if errorlevel 1 (
  echo pyodbc not found. Installing...
  %PY_CMD% -m pip install pyodbc -q
  if errorlevel 1 (
    echo [ERROR] Failed to install pyodbc.
    pause
    exit /b
  )
)

rem ===== Check openpyxl (Excel export) =====
%PY_CMD% -c "import openpyxl" 2>nul
if errorlevel 1 (
  echo openpyxl not found. Installing...
  %PY_CMD% -m pip install openpyxl -q
  if errorlevel 1 (
    echo [WARN] openpyxl missing, Excel export disabled.
  )
)

rem ===== Start server =====
echo Starting proxy server on port %PORT%...
echo Server:  http://localhost:%PORT%
echo Login:   admin / admin123
echo (Close this window to stop the server)
echo.
%PY_CMD% "%~dp0proxy_server.py"
if errorlevel 1 (
  echo [ERROR] Server exited with an error. See messages above.
  pause
  exit /b
)
pause
