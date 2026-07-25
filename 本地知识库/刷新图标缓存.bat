@echo off
taskkill /f /im explorer.exe
attrib -h -s -r "%localappdata%\IconCache.db"
del /f "%localappdata%\IconCache.db"
start explorer.exe
echo 图标缓存已刷新！
pause