@echo off
setlocal EnableExtensions
REM Entrypoint Windows (CMD / PowerShell): busca py/python/python3, instala si falta
REM y delega en setup_venv.py. No necesitas elegir el binario a mano.

set "ROOT=%~dp0.."
set "ENGINE=%~dp0setup_venv.py"

if not exist "%ENGINE%" (
  echo [setup_venv] ERROR: No se encontro %ENGINE%
  exit /b 1
)

where py >nul 2>&1
if %ERRORLEVEL%==0 (
  echo [setup_venv] Arrancando engine con: py -3 "%ENGINE%"
  py -3 "%ENGINE%"
  exit /b %ERRORLEVEL%
)

where python >nul 2>&1
if %ERRORLEVEL%==0 (
  echo [setup_venv] Arrancando engine con: python "%ENGINE%"
  python "%ENGINE%"
  exit /b %ERRORLEVEL%
)

where python3 >nul 2>&1
if %ERRORLEVEL%==0 (
  echo [setup_venv] Arrancando engine con: python3 "%ENGINE%"
  python3 "%ENGINE%"
  exit /b %ERRORLEVEL%
)

echo [setup_venv] No hay Python en PATH. Intentando instalar con winget...
where winget >nul 2>&1
if not %ERRORLEVEL%==0 (
  echo [setup_venv] ERROR: No hay winget. Instala Python 3.12+ desde https://www.python.org/downloads/
  exit /b 1
)

winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements
if not %ERRORLEVEL%==0 (
  echo [setup_venv] ERROR: Fallo la instalacion de Python con winget.
  exit /b 1
)

echo [setup_venv] Reintentando con el launcher de Windows...
where py >nul 2>&1
if %ERRORLEVEL%==0 (
  py -3 "%ENGINE%"
  exit /b %ERRORLEVEL%
)

where python >nul 2>&1
if %ERRORLEVEL%==0 (
  python "%ENGINE%"
  exit /b %ERRORLEVEL%
)

echo [setup_venv] ERROR: Python se instalo, pero no esta visible en PATH.
echo [setup_venv] Cierra y abre la terminal, luego vuelve a ejecutar: scripts\setup_venv.cmd
exit /b 1
