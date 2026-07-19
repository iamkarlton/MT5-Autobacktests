@echo off
setlocal EnableDelayedExpansion
cd /d "%~dp0"

set API_PORT=8804
set UI_PORT=5173

echo Arret MT5 Autobacktests...
echo.

call :kill_port %API_PORT% API
call :kill_port %UI_PORT% Frontend

REM Fenetres lancees par start.bat (cmd /k)
taskkill /FI "WINDOWTITLE eq autobacktests-api*" /T /F >nul 2>&1
taskkill /FI "WINDOWTITLE eq autobacktests-ui*" /T /F >nul 2>&1

echo.
echo Termine. Ports %API_PORT% (API) et %UI_PORT% (UI) liberes si utilises.
echo.
endlocal
exit /b 0

:kill_port
set "PORT=%~1"
set "LABEL=%~2"
set /a KILLED=0
for /f "tokens=5" %%a in ('netstat -ano ^| findstr ":%PORT% " ^| findstr LISTENING') do (
  taskkill /F /PID %%a >nul 2>&1
  if not errorlevel 1 (
    set /a KILLED+=1
    echo [%LABEL%] processus %%a arrete (port %PORT%)
  )
)
if !KILLED! equ 0 echo [%LABEL%] rien sur le port %PORT%
exit /b 0
