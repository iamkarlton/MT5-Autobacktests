@echo off
setlocal
cd /d "%~dp0"

if not exist .venv\Scripts\python.exe (
    echo Creating virtual environment...
    python -m venv .venv
)

call .venv\Scripts\activate.bat
pip install -r requirements.txt -q
python -m pytest tests/ -q
if errorlevel 1 (
    echo Tests failed.
    exit /b 1
)
echo Install OK.
endlocal
