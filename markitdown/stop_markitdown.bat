@echo off
echo Stopping markitdown service on port 7860...
powershell -NoProfile -Command "$id=(Get-NetTCPConnection -LocalPort 7860 -ErrorAction SilentlyContinue).OwningProcess; if($id){Stop-Process -Id $id -Force; Write-Host ('Stopped PID '+[string]$id)} else {Write-Host 'Port 7860 is free, nothing to stop'}"
echo Done.
pause
