@echo off
setlocal
cd /d "%~dp0"

where python >nul 2>&1
if errorlevel 1 (
    echo Python is not installed or not in PATH.
    exit /b 1
)

if not exist ".venv" (
    python -m venv .venv
)

call ".venv\Scripts\activate.bat"
python -m pip install --upgrade pip
pip install -r requirements.txt
pip install --no-deps --no-build-isolation -e .

echo.
echo Installed hackvshack-mcp successfully.
echo Run with: "%~dp0.venv\Scripts\python.exe" -m hackvshack_mcp.server
endlocal
