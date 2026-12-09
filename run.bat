@echo off
cd /d "%~dp0"

REM Fast silent launch if virtual environment and PySide6 are already installed.
if exist ".venv\Scripts\pythonw.exe" (
    ".venv\Scripts\python.exe" -c "import PySide6.QtWidgets, faster_whisper" >nul 2>&1
    if not errorlevel 1 (
        if exist "launch.vbs" (
            start "" wscript.exe //nologo "%~dp0launch.vbs"
        ) else (
            start "" ".venv\Scripts\pythonw.exe" app.py
        )
        exit /b 0
    )
    echo Updating Rorishper dependencies...
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
    if errorlevel 1 (
        echo Dependency update failed. Check your internet connection and try again.
        pause
        exit /b 1
    )
    if exist "launch.vbs" (
        start "" wscript.exe //nologo "%~dp0launch.vbs"
    ) else (
        start "" ".venv\Scripts\pythonw.exe" app.py
    )
    exit /b 0
)

REM First-time setup: create virtual environment and install dependencies
py -3 -m venv .venv
if errorlevel 1 (
    echo Could not create the Python environment. Make sure Python 3 is installed.
    pause
    exit /b 1
)

".venv\Scripts\python.exe" -m pip install --upgrade pip
if errorlevel 1 (
    echo Could not update pip in the app environment.
    pause
    exit /b 1
)

".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
    echo Dependency installation failed. Check your internet connection and try again.
    pause
    exit /b 1
)

if exist "launch.vbs" (
    start "" wscript.exe //nologo "%~dp0launch.vbs"
) else (
    start "" ".venv\Scripts\pythonw.exe" app.py
)
