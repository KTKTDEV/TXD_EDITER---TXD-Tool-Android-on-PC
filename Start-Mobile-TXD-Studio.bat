@echo off
setlocal
cd /d "%~dp0"
where uv >nul 2>nul
if errorlevel 1 (
    echo uv was not found. Install uv or run the packaged executable.
    pause
    exit /b 1
)
if not exist ".venv\Scripts\python.exe" (
    uv sync
    if errorlevel 1 (
        pause
        exit /b 1
    )
)
uv run mobile-txd-studio

