@echo off
cd /d "%~dp0.."
set "ROOT=%CD%"
if not defined API_PORT set API_PORT=8804
set PYTHONPATH=%ROOT%\src;%ROOT%

REM Stop stale API processes still bound to the port (old in-memory code).
for /f "tokens=5" %%a in ('netstat -ano ^| findstr ":%API_PORT% " ^| findstr LISTENING') do (
  taskkill /F /PID %%a >nul 2>&1
)

"%ROOT%\.venv\Scripts\python.exe" -m uvicorn autobacktests_api.main:app --host 127.0.0.1 --port %API_PORT%
