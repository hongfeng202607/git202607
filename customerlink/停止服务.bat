@echo off
title LinkChat - Stop Service

echo Stopping LinkChat service...
taskkill /f /im node.exe >nul 2>&1

if %errorlevel% equ 0 (
  echo Service stopped.
) else (
  echo No running service found.
)

pause
