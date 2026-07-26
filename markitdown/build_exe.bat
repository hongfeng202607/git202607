@echo off
REM Build app.py into a single-folder exe (ToMarkdown)
REM Output: dist\ToMarkdown\ToMarkdown.exe (no Python required on target)
REM Prerequisite: .venv exists with pyinstaller installed
setlocal
set "PY=%~dp0.venv\Scripts\python.exe"
if not exist "%PY%" (
    echo Missing %PY%. Please set up .venv and install pyinstaller.
    exit /b 1
)

"%PY%" -m PyInstaller -y --name ToMarkdown ^
  --workpath "%TEMP%\tmk_build" ^
  --distpath "%TEMP%\tmk_dist" ^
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

"%PY%" "%~dp0relocate_exe.py"
echo.
echo Done: dist\ToMarkdown\ToMarkdown.exe
