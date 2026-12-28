@echo off
chcp 65001 >nul
title LinkChat

@rem 先杀掉旧进程，确保端口释放
echo 正在停止旧服务...
taskkill /f /im node.exe >nul 2>&1
timeout /t 2 /nobreak >nul
echo 启动中...

cd /d "%~dp0backend"

set DB_PASSWORD=123456
node src/index.js

pause
