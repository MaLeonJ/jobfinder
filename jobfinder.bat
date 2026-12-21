@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Creando entorno virtual e instalando dependencias de JobFinder...
    python -m venv .venv
    if errorlevel 1 (
        echo Error: asegurate de tener Python 3.11+ instalado y marcado "Add Python to PATH".
        pause
        exit /b 1
    )
    ".venv\Scripts\pip.exe" install -r requirements.txt
)

".venv\Scripts\python.exe" run.py %*
