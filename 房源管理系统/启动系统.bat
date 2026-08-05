@echo off
title 房源管理系统 一键启动
cd /d "%~dp0"

echo ============================================
echo    房源管理系统 - 一键启动
echo ============================================
echo.

rem ===== 自动定位 node =====
set "NODE_EXE="
if exist "C:\Users\Administrator\.workbuddy\binaries\node\versions\22.22.2\node.exe" (
    set "NODE_EXE=C:\Users\Administrator\.workbuddy\binaries\node\versions\22.22.2\node.exe"
) else if exist "%~dp0node.exe" (
    set "NODE_EXE=%~dp0node.exe"
) else (
    where node >nul 2>&1 && set "NODE_EXE=node"
)
if "%NODE_EXE%"=="" (
    echo [错误] 未找到 node 运行环境，请先安装 Node.js 或配置 PATH。
    pause
    exit /b 1
)
echo [定位] 使用 node: %NODE_EXE%
echo.

echo [1/3] 检测端口 3000 是否已被占用...
netstat -ano | findstr ":3000" | findstr "LISTENING" >nul 2>&1
if %errorlevel%==0 (
    echo       检测到旧服务正在运行，正在停止...
    for /f "tokens=5" %%a in ('netstat -ano ^| findstr ":3000" ^| findstr "LISTENING"') do (
        taskkill /F /PID %%a >nul 2>&1
    )
    timeout /t 1 /nobreak >nul
    echo       旧服务已停止。
) else (
    echo       当前无服务在运行，直接启动。
)

echo.
echo [2/3] 正在启动服务...
start "" /b cmd /c ""%NODE_EXE%" server.js"

echo [3/3] 正在打开浏览器...
timeout /t 1 /nobreak >nul
start "" http://localhost:3000

echo.
echo ============================================
echo   服务已启动！访问地址: http://localhost:3000
echo   关闭本窗口即可停止服务。
echo   如需重启，请先关闭本窗口再双击运行。
echo ============================================
echo.
pause
