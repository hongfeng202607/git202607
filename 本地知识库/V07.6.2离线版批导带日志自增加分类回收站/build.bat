@echo off
chcp 65001 >nul
title 运维知识库打包工具

echo ======================================
echo      运维知识库 V07.6.2 一键打包脚本
echo ======================================
echo.

:: 1. 清理旧的打包缓存（关键：解决图标不更新问题）
echo [1/4] 正在清理旧的打包文件...
if exist build rmdir /s /q build >nul
if exist dist rmdir /s /q dist >nul
if exist app.spec del /f /q app.spec >nul
echo 清理完成！
echo.

:: 2. 检查必要文件是否存在
echo [2/4] 正在检查必要文件...
if not exist app.py (
    echo 错误：未找到 app.py，请将脚本和 app.py 放在同一目录！
    pause
    exit /b 1
)
if not exist templates\ (
    echo 错误：未找到 templates 文件夹，请确保 index.html 放在 templates 目录下！
    pause
    exit /b 1
)
if not exist app.ico (
    echo 警告：未找到 app.ico，将使用默认图标打包！
    set ICO_PARAM=
) else (
    echo 找到 app.ico，将使用自定义图标打包！
    set ICO_PARAM=-i app.ico
)
echo 检查完成！
echo.

:: 3. 执行打包命令（带图标+模板文件+无黑框）
echo [3/4] 正在打包...
pyinstaller -w -F %ICO_PARAM% --add-data "templates;templates" app.py
if %errorlevel% neq 0 (
    echo 错误：打包失败，请检查 Python 和 PyInstaller 是否安装正确！
    pause
    exit /b 1
)
echo 打包完成！
echo.

:: 4. 提示结果
echo [4/4] 打包结果：
echo - 可执行文件路径：dist\app.exe
echo - 图标已成功应用（如果提供了 app.ico）
echo - 模板文件已正确打包
echo.
echo ======================================
echo 打包成功！按任意键退出...
echo ======================================
pause >nul