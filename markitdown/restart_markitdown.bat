@echo off
echo Stopping old service...
powershell -NoProfile -Command "$id=(Get-NetTCPConnection -LocalPort 7860 -ErrorAction SilentlyContinue).OwningProcess; if($id){Stop-Process -Id $id -Force; Write-Host ('Stopped PID '+[string]$id)} else {Write-Host 'Port free'}"
timeout /t 2 >nul
echo Starting new service...
cd /d "C:\Users\Administrator\Desktop\markitdown"
echo The web page will open automatically. If not, open: http://127.0.0.1:7860
".venv\Scripts\python.exe" app.py
pause
