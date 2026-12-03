@echo off
setlocal enabledelayedexpansion
cd /d "%~dp0"

set "PY="
if exist ".venv\Scripts\python.exe" (
    set "PY=.venv\Scripts\python.exe"
) else (
    python -c "import fastapi" >nul 2>&1
    if !errorlevel! equ 0 (
        set "PY=python"
    ) else (
        echo Creating virtual environment in .venv...
        python -m venv .venv
        if !errorlevel! neq 0 (
            echo Failed to create .venv. Please ensure Python 3.10+ is installed.
            exit /b 1
        )
        set "PY=.venv\Scripts\python.exe"
    )
)

"%PY%" -c "import fastapi" >nul 2>&1
if %errorlevel% neq 0 (
    echo Installing KoriLoop dependencies from requirements.txt...
    "%PY%" -m pip install -r requirements.txt
    if %errorlevel% neq 0 (
        echo Failed to install dependencies.
        exit /b 1
    )
)

if not exist ".env" (
    if exist ".env.example" (
        copy ".env.example" ".env" >nul
        echo Created .env from .env.example. Remember to set DEEPSEEK_API_KEY in .env or Settings UI.
    )
)

"%PY%" -X utf8 run.py %*
