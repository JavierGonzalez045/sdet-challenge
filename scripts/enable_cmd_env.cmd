@echo off
setlocal EnableExtensions
REM CMD parte LOCUST_USERS=5 en el programa LOCUST_USERS. Esos .cmd viven en el PATH.
for %%I in ("%~dp0..\.venv\Scripts\python.exe") do set "PY=%%~fI"
for %%I in ("%~dp0..\.venv\Scripts\cmd_shims") do set "SHIMS=%%~fI"
if not exist "%PY%" set "PY=python"
"%PY%" "%~dp0cmd_env_launch.py" --install-shims "%SHIMS%"
if errorlevel 1 (
  endlocal
  exit /b 0
)
REM Quita los alias doskey viejos: no ven el "=" y tapaban a locust.cmd.
for %%K in (LOCUST_USERS LOCUST_SPAWN_RATE LOCUST_RUN_TIME LOAD_PROFILE TARGET_HOST LOAD_TRANSFER_AMOUNT LOAD_CURRENCY DATABASE_PATH LOAD_WAIT_MIN_SECONDS LOAD_WAIT_MAX_SECONDS LOAD_REQUEST_TIMEOUT_SECONDS locust) do doskey %%K= >nul 2>&1
endlocal & set "PATH=%SHIMS%;%PATH%"
exit /b 0
