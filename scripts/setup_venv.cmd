@echo off
setlocal EnableExtensions
REM Launcher Windows CMD (activa .venv al terminar en esta sesion).
REM Uso:  scripts\setup_venv.cmd

set "ENGINE=%~dp0setup_venv.py"
set "ACTIVATE=%~dp0..\.venv\Scripts\activate.bat"
set "SETUP_ACTIVATE=1"

if not exist "%ENGINE%" (
  echo [setup] X No se encontro %ENGINE%
  exit /b 1
)

where py >nul 2>&1
if %ERRORLEVEL%==0 (
  echo [setup] - Arrancando engine con py -3
  py -3 "%ENGINE%"
  if errorlevel 1 exit /b %ERRORLEVEL%
  goto :activate
)

where python >nul 2>&1
if %ERRORLEVEL%==0 (
  echo [setup] - Arrancando engine con python
  python "%ENGINE%"
  if errorlevel 1 exit /b %ERRORLEVEL%
  goto :activate
)

where python3 >nul 2>&1
if %ERRORLEVEL%==0 (
  echo [setup] - Arrancando engine con python3
  python3 "%ENGINE%"
  if errorlevel 1 exit /b %ERRORLEVEL%
  goto :activate
)

echo [setup] - No hay Python en PATH. Intentando winget...
where winget >nul 2>&1
if not %ERRORLEVEL%==0 (
  echo [setup] X No hay winget. Instala Python 3.12+ desde https://www.python.org/downloads/
  exit /b 1
)

winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements
if errorlevel 1 (
  echo [setup] X Fallo la instalacion de Python con winget.
  exit /b 1
)

where py >nul 2>&1
if %ERRORLEVEL%==0 (
  py -3 "%ENGINE%"
  if errorlevel 1 exit /b %ERRORLEVEL%
  goto :activate
)

where python >nul 2>&1
if %ERRORLEVEL%==0 (
  python "%ENGINE%"
  if errorlevel 1 exit /b %ERRORLEVEL%
  goto :activate
)

echo [setup] X Python instalado, pero no visible en PATH. Reabre la terminal.
exit /b 1

:activate
if not exist "%ACTIVATE%" (
  echo [setup] X No se encontro %ACTIVATE%
  exit /b 1
)
set "NODE_DIR="
if exist "%~dp0..\.venv\.node_dir" set /p NODE_DIR=<"%~dp0..\.venv\.node_dir"
REM endlocal antes de activate para que PATH del venv y de Node sobrevivan en CMD.
if defined NODE_DIR (
  endlocal & set "PATH=%NODE_DIR%;%PATH%" & call "%~dp0..\.venv\Scripts\activate.bat" & echo [setup] OK venv activo & exit /b 0
)
endlocal & call "%~dp0..\.venv\Scripts\activate.bat" & echo [setup] OK venv activo & exit /b 0
