@echo off
REM Build a single-file (onefile) exe of app.py
REM Output: dist\onefile\ToMarkdown.exe (self-contained, copy anywhere, no Python needed)
setlocal
cd /d "%~dp0"
set "PY=%~dp0.venv\Scripts\python.exe"
if not exist "%PY%" (
    echo Missing %PY%. Please set up .venv and install pyinstaller.
    exit /b 1
)

"%PY%" -m PyInstaller -y --onefile --name ToMarkdown ^
  --workpath "%TEMP%\tmk_build_one" ^
  --distpath "dist\onefile" ^
  --add-data "logo.ico;." ^
  --icon "logo.ico" ^
  --collect-all gradio --collect-all gradio_client --collect-all markitdown ^
  --collect-all safehttpx --collect-all groovy --collect-all magika ^
  --hidden-import websockets --hidden-import orjson --hidden-import aiofiles ^
  --hidden-import uvicorn --hidden-import fastapi --hidden-import starlette ^
  --hidden-import python_multipart --hidden-import markdown --hidden-import markupsafe ^
  --hidden-import jinja2 --hidden-import anyio --hidden-import httpx ^
  --hidden-import PIL --hidden-import numpy ^
  "%~dp0app.py"
if errorlevel 1 (
    echo PyInstaller build failed.
    exit /b 1
)

echo.
echo Done: dist\onefile\ToMarkdown.exe
