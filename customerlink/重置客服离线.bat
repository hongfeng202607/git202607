@echo off
cd /d "%~dp0backend"
node scripts/reset_offline.js
pause
