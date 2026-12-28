@echo off
title Git 快照工具

:: 切换 UTF-8（失败不影响）
chcp 65001 >nul 2>&1

echo ============================================
echo   LinkChat — Git 版本快照工具
echo ============================================
echo.

:: 检查 git 是否可用
where git >nul 2>&1
if %ERRORLEVEL% NEQ 0 (
    echo [错误] 找不到 git 命令
    echo 请确认 Git 已安装：F:\Git\bin\
    pause
    exit /b 1
)

:: 切换到脚本所在目录
cd /d "%~dp0"

:: 检查 git 仓库
git rev-parse --git-dir >nul 2>&1
if %ERRORLEVEL% NEQ 0 (
    echo [错误] 当前目录不是 Git 仓库
    pause
    exit /b 1
)

:: 显示当前改动
echo.
echo 当前改动：
git status --short
echo.

:: 检查是否有未提交改动
git status --porcelain | findstr . >nul 2>&1
if %ERRORLEVEL% NEQ 0 (
    echo [提示] 工作区干净，无需保存
    pause
    exit /b 0
)

:: 输入版本名称
set /p VERSION=版本名称（如 v1.0、v1.1，留空自动生成）: 

echo.
echo [1/3] 暂存所有改动...
git add -A
git add -f frontend\dist\test-cleanup.html 2>nul

echo [2/3] 创建提交...
if "%VERSION%"=="" (
    for /f %%i in ('powershell -Command "Get-Date -Format 'yyyy-MMdd-HHmmss'"') do set TIMESTAMP=%%i
    git commit -m "snapshot: %TIMESTAMP%"
) else (
    git commit -m "%VERSION%"
)
if %ERRORLEVEL% NEQ 0 ( echo [错误] 提交失败 & pause & exit /b 1 )

:: 打标签
if not "%VERSION%"=="" (
    echo [3/3] 创建标签 %VERSION%...
    git tag -f "%VERSION%"
)

echo.
echo ============================================
echo   ✓ 快照保存成功！
echo ============================================
echo 恢复：git checkout %VERSION%
pause
