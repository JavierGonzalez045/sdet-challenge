"""Arranque del SUT local como proceso hijo para la prueba de carga."""

from __future__ import annotations
import os
import signal
import subprocess
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any
from urllib.parse import urlparse
import httpx

_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
_HEALTH_ATTEMPTS = 120
_POLL_SECONDS = 0.25
_STOP_GRACE_SECONDS = 5.0
_TERM_GRACE_SECONDS = 3.0
_LOG_NAME = "sut-load.log"


@dataclass
class SutHandle:
    """Proceso hijo del SUT y el archivo donde escribe su log."""

    proc: subprocess.Popen[Any]
    log_file: IO[str]
    log_path: Path


def health_url(target_host: str) -> str:
    """URL de GET /health para el host de la carga."""
    return f"{target_host.rstrip('/')}/health"


def sut_is_healthy(target_host: str) -> bool:
    """True si el SUT responde 200 en /health."""
    try:
        response = httpx.get(health_url(target_host), timeout=0.5)
    except httpx.HTTPError:
        return False
    return response.status_code == 200


def _hostname(target_host: str) -> str:
    """Hostname del TARGET_HOST, en minúsculas."""
    return (urlparse(target_host).hostname or "").lower()


def _port(target_host: str) -> int:
    """Puerto del TARGET_HOST, u 8000 si la URL no lo trae."""
    return urlparse(target_host).port or 8000


def _bind_host(target_host: str) -> str:
    """Host de escucha local compatible con el TARGET_HOST."""
    if _hostname(target_host) == "::1":
        return "::1"
    return "127.0.0.1"


def _is_local(target_host: str) -> bool:
    """True si el host de la carga es esta máquina."""
    return _hostname(target_host) in _LOCAL_HOSTS


def _open_log(repo_root: Path) -> tuple[Path, IO[str]]:
    """Crea reports/sut-load.log y lo abre para el proceso hijo."""
    path = repo_root / "reports" / _LOG_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    return path, path.open("w", encoding="utf-8")


def _spawn(target_host: str, repo_root: Path) -> SutHandle:
    """Lanza python -m app --no-browser en el puerto del host local."""
    log_path, log_file = _open_log(repo_root)
    command = [
        sys.executable,
        "-m",
        "app",
        "--host",
        _bind_host(target_host),
        "--port",
        str(_port(target_host)),
        "--no-browser",
    ]
    proc = subprocess.Popen(  # noqa: S603
        command,
        shell=False,
        cwd=repo_root,
        env=os.environ.copy(),
        stdout=log_file,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    return SutHandle(proc=proc, log_file=log_file, log_path=log_path)


def _wait_healthy(target_host: str, handle: SutHandle) -> bool:
    """Espera a /health o a que el proceso hijo termine."""
    pause = threading.Event()
    for _ in range(_HEALTH_ATTEMPTS):
        if handle.proc.poll() is not None:
            return False
        if sut_is_healthy(target_host):
            return True
        pause.wait(_POLL_SECONDS)
    return sut_is_healthy(target_host)


def _taskkill_argv(pid: int) -> list[str]:
    """Argumentos de taskkill para cerrar el proceso y su árbol."""
    return ["taskkill", "/PID", str(pid), "/T", "/F"]


def _taskkill_tree(pid: int) -> None:
    """Mata el proceso y su árbol en Windows (`os.killpg` no existe ahí)."""
    subprocess.run(  # noqa: S603
        _taskkill_argv(pid),
        shell=False,
        capture_output=True,
        check=False,
    )


def locust_target_host(target_host: str) -> str:
    """En Windows, `localhost` pasa a 127.0.0.1. Ahí escucha el SUT, sin el intento IPv6."""
    if sys.platform != "win32":
        return target_host
    parsed = urlparse(target_host)
    if (parsed.hostname or "").lower() != "localhost":
        return target_host
    port = parsed.port or 8000
    scheme = parsed.scheme or "http"
    return f"{scheme}://127.0.0.1:{port}"


def signal_process_group(pid: int, sig: signal.Signals) -> None:
    """Señal al process group. En Windows, taskkill del árbol: CTRL_BREAK llega al CMD."""
    if sys.platform == "win32":
        _taskkill_tree(pid)
        return
    try:
        os.killpg(pid, sig)
    except ProcessLookupError:
        return


def _wait_exit(proc: subprocess.Popen[Any], timeout: float) -> bool:
    """True si el proceso terminó dentro del plazo."""
    try:
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        return False
    return True


def stop_sut(handle: SutHandle | None) -> None:
    """Detiene el SUT hijo si sigue vivo y cierra su log."""
    if handle is None:
        return
    proc = handle.proc
    if proc.poll() is None:
        signal_process_group(proc.pid, signal.SIGINT)
        if not _wait_exit(proc, _STOP_GRACE_SECONDS):
            signal_process_group(proc.pid, signal.SIGTERM)
        if proc.poll() is None and not _wait_exit(proc, _TERM_GRACE_SECONDS):
            signal_process_group(proc.pid, signal.SIGKILL)
            proc.wait()
    if not handle.log_file.closed:
        handle.log_file.close()


def _failure_detail(handle: SutHandle) -> str:
    """Arma el mensaje de fallo con el final del log del SUT."""
    text = handle.log_path.read_text(encoding="utf-8", errors="replace").strip()
    tail = "\n".join(text.splitlines()[-15:])
    if not tail:
        return "el SUT no llegó a /health y no dejó log"
    return f"el SUT no llegó a /health. Log ({handle.log_path}):\n{tail}"


def ensure_sut(
    target_host: str,
    repo_root: Path,
    *,
    stop_after: bool = True,
) -> SutHandle | None:
    """Reutiliza el SUT si /health responde; si no, lo arranca en local."""
    if sut_is_healthy(target_host):
        print(f"[load] SUT ya responde en {target_host}", flush=True)
        return None
    if not _is_local(target_host):
        raise RuntimeError(f"el SUT no responde en {target_host}")
    print(f"[load] Levantando SUT en {target_host}", flush=True)
    handle = _spawn(target_host, repo_root)
    if not _wait_healthy(target_host, handle):
        stop_sut(handle)
        raise RuntimeError(_failure_detail(handle))
    if stop_after:
        print("[load] SUT listo; se apaga al terminar la carga", flush=True)
    else:
        print("[load] SUT listo; queda corriendo", flush=True)
    return handle
