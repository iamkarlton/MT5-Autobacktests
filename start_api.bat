@echo off
setlocal
cd /d "%~dp0"
call .venv\Scripts\activate.bat
set PYTHONPATH=%CD%\src;%CD%
python -m uvicorn autobacktests_api.main:app --host 127.0.0.1 --port 8804 --reload
endlocal
