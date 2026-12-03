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
if exist "%~dp0..\.venv\.node_dir" (
  for /f "usebackq delims=" %%N in ("%~dp0..\.venv\.node_dir") do set "NODE_DIR=%%N"
)
REM Esta linea va fuera de parentesis: el PATH de Windows trae "Program Files (x86)"
REM y ese ")" cortaria el bloque. Node se antepone despues de activate.bat porque,
REM si el venv ya estaba activo, activate restaura el PATH viejo y se lleva npm.
endlocal & set "NODE_DIR=%NODE_DIR%" & call "%ACTIVATE%" & call :prepend_node
if errorlevel 1 goto :npm_missing
echo [setup] OK venv activo
if defined NODE_DIR echo [setup] npm: %NODE_DIR%
exit /b 0

:npm_missing
echo [setup] X npm no quedo en PATH. Abre una terminal nueva y repite scripts\setup_venv.cmd
exit /b 1

:prepend_node
where npm >nul 2>&1
if not errorlevel 1 exit /b 0
if not defined NODE_DIR exit /b 1
set "PATH=%NODE_DIR%;%PATH%"
if defined _OLD_VIRTUAL_PATH set "_OLD_VIRTUAL_PATH=%NODE_DIR%;%_OLD_VIRTUAL_PATH%"
where npm >nul 2>&1
if errorlevel 1 exit /b 1
exit /b 0
