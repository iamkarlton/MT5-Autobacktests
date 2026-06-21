@echo off
setlocal EnableDelayedExpansion
cd /d "%~dp0"
set "ROOT=%CD%"

call .venv\Scripts\activate.bat
set PYTHONPATH=%ROOT%\src;%ROOT%

REM Port 8804 avoids conflict with legacy Streamlit dashboard on 8803 (MT5 BACKTESTS 3)
set API_PORT=8804
set "LAUNCH_API=%ROOT%\scripts\launch_api.bat"
set "LAUNCH_UI=%ROOT%\scripts\launch_ui.bat"

echo Starting API on http://localhost:%API_PORT%
start "autobacktests-api" cmd /k call "%LAUNCH_API%"

call :wait_for_api
if errorlevel 1 goto api_failed

call :start_frontend
if errorlevel 1 goto frontend_failed
goto done

:api_failed
echo.
echo [ERREUR] API non demarree sur le port %API_PORT% apres 30 secondes.
echo   - Verifiez la fenetre "autobacktests-api" pour une erreur Python
echo   - Ou lancez start_api.bat puis start_frontend.bat
echo.
exit /b 1

:frontend_failed
echo.
echo [ERREUR] Echec npm install ou demarrage frontend.
echo   - Lancez start_frontend.bat pour voir l'erreur dans la fenetre UI
echo.
exit /b 1

:done
echo.
echo Dashboard : http://localhost:5173
echo API       : http://localhost:%API_PORT%/api/health
echo.
endlocal
exit /b 0

:wait_for_api
echo Waiting for API on port %API_PORT%...
set /a tries=0
:wait_loop
python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:%API_PORT%/api/health', timeout=2)" 2>nul
if not errorlevel 1 (
  echo API ready.
  exit /b 0
)
set /a tries+=1
if !tries! geq 30 exit /b 1
timeout /t 1 /nobreak >nul
goto wait_loop

:start_frontend
echo Starting frontend on http://localhost:5173
echo (Si scan EA echoue : fermez Streamlit sur 8803, API = port %API_PORT%)

if not exist "%ROOT%\frontend\node_modules" (
  echo Installing frontend dependencies...
  pushd "%ROOT%\frontend"
  call npm install
  if errorlevel 1 (
    popd
    exit /b 1
  )
  popd
)

start "autobacktests-ui" cmd /k call "%LAUNCH_UI%"
exit /b 0
