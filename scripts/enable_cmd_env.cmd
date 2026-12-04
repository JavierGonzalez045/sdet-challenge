@echo off
REM Enseña a esta ventana de CMD el prefijo VAR=valor de bash para Locust.
setlocal EnableExtensions
set "PY=%~dp0..\.venv\Scripts\python.exe"
set "LAUNCH=%~dp0cmd_env_launch.py"
if not exist "%PY%" set "PY=python"
endlocal & call :install "%PY%" "%LAUNCH%"
exit /b 0

:install
for %%K in (LOCUST_USERS LOCUST_SPAWN_RATE LOCUST_RUN_TIME LOAD_PROFILE TARGET_HOST LOAD_TRANSFER_AMOUNT LOAD_CURRENCY DATABASE_PATH LOAD_WAIT_MIN_SECONDS LOAD_WAIT_MAX_SECONDS LOAD_REQUEST_TIMEOUT_SECONDS) do doskey %%K="%~1" "%~2" --env %%K $*
doskey locust="%~1" "%~2" --run locust $*
exit /b 0
