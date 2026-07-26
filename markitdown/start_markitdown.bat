@echo off
cd /d "C:\Users\Administrator\Desktop\markitdown"
echo Starting markitdown service...
echo The web page will open automatically. If not, open: http://127.0.0.1:7860
".venv\Scripts\python.exe" app.py
pause
