@echo off
cd /d "%~dp0\.."

if not exist ".venv\Scripts\python.exe" (
    echo Virtual environment not found. Run run.bat first.
    exit /b 1
)

".venv\Scripts\python.exe" -m PyInstaller --version >nul 2>&1
if errorlevel 1 (
    echo PyInstaller is not installed in .venv.
    echo Install it with: .venv\Scripts\python.exe -m pip install pyinstaller
    exit /b 1
)

".venv\Scripts\python.exe" -m PyInstaller --noconfirm packaging\rorishper.spec
if errorlevel 1 (
    echo Windows build failed.
    exit /b 1
)

echo Build complete: dist\Rorishper\Rorishper.exe
