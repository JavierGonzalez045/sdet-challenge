"""Libera el puerto del SUT antes de volver a escucharlo.

Así un Uvicorn viejo en 127.0.0.1 no sigue respondiendo cuando el nuevo
proceso se ata a 0.0.0.0 en el mismo puerto.
"""

from __future__ import annotations
import os
import signal
import subprocess
import sys
import threading
from collections.abc import Callable

_WAIT_ATTEMPTS = 20
_WAIT_SECONDS = 0.25
LogFn = Callable[[str], None]


def free_tcp_port(port: int, log: LogFn) -> None:
    """Detiene listeners Python/Uvicorn del puerto y espera a que quede libre."""
    listeners = _listener_pids(port)
    if not listeners:
        return
    app_pids = {pid for pid in listeners if _is_app_process(pid)}
    foreign = listeners - app_pids
    if foreign:
        holder = min(foreign)
        log(f"[sut] El puerto {port} lo usa el pid {holder} y no es el SUT. No lo detengo.")
        raise SystemExit(1)
    roots = {_python_root(pid) for pid in app_pids}
    for pid in sorted(roots):
        log(f"[sut] Puerto {port} ocupado por el pid {pid}. Lo detengo.")
        _terminate(pid)
    if _wait_until_free(port):
        return
    log(f"[sut] El puerto {port} sigue ocupado.")
    raise SystemExit(1)


def pids_from_lsof(stdout: str, own_pid: int) -> set[int]:
    """Extrae PIDs numéricos de la salida `-t` de lsof."""
    pids = {int(line) for line in stdout.splitlines() if line.strip().isdigit()}
    pids.discard(own_pid)
    return pids


_LISTENING_STATES = frozenset({"LISTENING", "ESCUCHANDO"})


def pids_from_netstat(stdout: str, port: int, own_pid: int) -> set[int]:
    """Extrae PIDs en escucha cuyo extremo local termina en el puerto."""
    suffix = f":{port}"
    pids: set[int] = set()
    for line in stdout.splitlines():
        parts = line.split()
        if len(parts) < 5 or parts[3].upper() not in _LISTENING_STATES:
            continue
        if parts[1].endswith(suffix) and parts[4].isdigit():
            pids.add(int(parts[4]))
    pids.discard(own_pid)
    return pids


def _listener_pids(port: int) -> set[int]:
    """PIDs que escuchan el puerto TCP, en cualquier interfaz."""
    if sys.platform == "win32":
        proc = _run(["netstat", "-ano", "-p", "tcp"])
        return pids_from_netstat(_output(proc), port, os.getpid())
    proc = _run(["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-t"])
    return pids_from_lsof(_output(proc), os.getpid())


def _capture_encoding() -> str:
    """OEM en Windows: netstat escribe la página de la consola, no UTF-8."""
    if sys.platform == "win32":
        return "oem"
    return "utf-8"


def _run(argv: list[str]) -> subprocess.CompletedProcess[str]:
    """Ejecuta un comando del sistema sin shell."""
    return subprocess.run(  # noqa: S603
        argv,
        shell=False,
        capture_output=True,
        text=True,
        encoding=_capture_encoding(),
        errors="replace",
        check=False,
    )


def _output(proc: subprocess.CompletedProcess[str]) -> str:
    """Texto de stdout, vacío si el comando no devolvió nada."""
    return proc.stdout or ""


def _command(pid: int) -> str:
    """Línea de comando del proceso, en minúsculas."""
    if sys.platform == "win32":
        proc = _run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"])
        return _output(proc).lower()
    proc = _run(["ps", "-o", "command=", "-p", str(pid)])
    return _output(proc).lower()


def _is_app_process(pid: int) -> bool:
    """True si el proceso es Python o Uvicorn de este proyecto."""
    command = _command(pid)
    return "python" in command or "uvicorn" in command


def _python_root(pid: int) -> int:
    """Sube al padre Python/Uvicorn para que --reload no reviva al hijo."""
    root = pid
    current = pid
    for _ in range(5):
        parent = _ppid(current)
        if parent is None or parent <= 1 or not _is_app_process(parent):
            break
        root = parent
        current = parent
    return root


def _ppid(pid: int) -> int | None:
    """PID del padre, o None si no se puede leer."""
    if sys.platform == "win32":
        return None
    proc = _run(["ps", "-o", "ppid=", "-p", str(pid)])
    text = _output(proc).strip()
    return int(text) if text.isdigit() else None


def _terminate(pid: int) -> None:
    """Pide al proceso que termine, con su árbol en Windows."""
    if sys.platform == "win32":
        _run(["taskkill", "/PID", str(pid), "/T", "/F"])
        return
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        return


def _kill_hard(pid: int) -> None:
    """Fuerza el cierre si el proceso ignoró la primera señal."""
    if sys.platform == "win32":
        _terminate(pid)
        return
    try:
        os.kill(pid, signal.SIGKILL)
    except ProcessLookupError:
        return


def _wait_until_free(port: int) -> bool:
    """Espera a que nadie escuche y, si hace falta, fuerza el cierre."""
    pause = threading.Event()
    for _ in range(_WAIT_ATTEMPTS):
        if not _listener_pids(port):
            return True
        pause.wait(_WAIT_SECONDS)
    for pid in _listener_pids(port):
        _kill_hard(_python_root(pid) if _is_app_process(pid) else pid)
    pause.wait(_WAIT_SECONDS)
    return not _listener_pids(port)
