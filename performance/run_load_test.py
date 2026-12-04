"""Lanzador headless de Locust parametrizado por variables de entorno."""

from __future__ import annotations
import argparse
import os
import signal
import subprocess
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from performance.data.provision import provision_pool  # noqa: E402
from performance.profiles.workloads import (  # noqa: E402
    get_active_profile,
    resolve_runtime_shape,
)
from performance.reporting.console_report import print_cancelled, print_opening_banner  # noqa: E402
from performance.sut_process import (  # noqa: E402
    SutHandle,
    ensure_sut,
    locust_target_host,
    signal_process_group,
    stop_sut,
)
from tests.config import TestSettings, get_test_settings  # noqa: E402

LOCUSTFILE = Path(__file__).resolve().parent / "locustfile.py"
_SIGINT_EXIT = 130
_STOP_GRACE_SEC = 5.0
_TERM_GRACE_SEC = 3.0
_POLL_SEC = 0.25
_active_proc: subprocess.Popen[Any] | None = None
_active_sut: SutHandle | None = None


def _reports_dir() -> Path:
    """Crea el directorio de reportes y lo retorna."""
    path = REPO_ROOT / "reports"
    path.mkdir(parents=True, exist_ok=True)
    return path


def build_command(settings: TestSettings) -> list[str]:
    """Arma el comando locust --headless sin pasar por el shell."""
    reports = _reports_dir()
    return [
        sys.executable,
        "-m",
        "locust",
        "-f",
        str(LOCUSTFILE),
        "--headless",
        "--only-summary",
        "--loglevel",
        "WARNING",
        "--host",
        settings.target_host,
        "-u",
        str(settings.locust_users),
        "-r",
        str(settings.locust_spawn_rate),
        "-t",
        settings.locust_run_time,
        "--html",
        str(reports / "locust-report.html"),
        "--csv",
        str(reports / "locust"),
    ]


def build_env(settings: TestSettings, *, profile_name: str) -> dict[str, str]:
    """Copia el entorno y fija las variables que consume la carga."""
    env = dict(os.environ)
    env["TARGET_HOST"] = settings.target_host
    env["LOCUST_USERS"] = str(settings.locust_users)
    env["LOCUST_SPAWN_RATE"] = str(settings.locust_spawn_rate)
    env["LOCUST_RUN_TIME"] = settings.locust_run_time
    env["DATABASE_PATH"] = settings.database_path
    env["LOAD_PROFILE"] = profile_name
    env["LOCUST_BANNER_PRINTED"] = "1"
    _prepend_repo_pythonpath(env)
    return env


def _prepend_repo_pythonpath(env: dict[str, str]) -> None:
    """Antepone la raíz del repo a PYTHONPATH para que Locust importe performance."""
    root = str(REPO_ROOT)
    current = [part for part in env.get("PYTHONPATH", "").split(os.pathsep) if part]
    if root not in current:
        env["PYTHONPATH"] = os.pathsep.join([root, *current])


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Flags equivalentes a LOCUST_* y LOAD_PROFILE. CMD no acepta VAR=valor comando."""
    parser = argparse.ArgumentParser(description="Prueba de carga Locust contra el SUT.")
    parser.add_argument("--users", type=int, default=None, help="LOCUST_USERS.")
    parser.add_argument("--spawn-rate", type=int, default=None, help="LOCUST_SPAWN_RATE.")
    parser.add_argument("--run-time", default=None, help="LOCUST_RUN_TIME, por ejemplo 15s.")
    parser.add_argument("--profile", default=None, help="LOAD_PROFILE.")
    return parser.parse_args(argv)


def apply_cli_overrides(argv: list[str] | None = None) -> None:
    """Copia los flags al entorno para que ganen igual que una variable explícita."""
    args = _parse_args(argv)
    if args.users is not None:
        os.environ["LOCUST_USERS"] = str(args.users)
    if args.spawn_rate is not None:
        os.environ["LOCUST_SPAWN_RATE"] = str(args.spawn_rate)
    if args.run_time is not None:
        os.environ["LOCUST_RUN_TIME"] = args.run_time
    if args.profile is not None:
        os.environ["LOAD_PROFILE"] = args.profile


def _effective_settings() -> tuple[TestSettings, str]:
    """Aplica overrides del perfil activo sin perder LOCUST_* explícitas."""
    base = get_test_settings()
    profile = get_active_profile()
    users, spawn_rate, run_time = resolve_runtime_shape(profile, base)
    settings = base.model_copy(
        update={
            "locust_users": users,
            "locust_spawn_rate": spawn_rate,
            "locust_run_time": run_time,
        }
    )
    return settings, profile.name


def _wait(proc: subprocess.Popen[Any], timeout: float) -> int | None:
    """Espera al hijo; None si sigue vivo tras el timeout."""
    try:
        return int(proc.wait(timeout=timeout))
    except subprocess.TimeoutExpired:
        return None


def _stop_locust(proc: subprocess.Popen[Any]) -> int:
    """Detiene Locust con SIGINT y escala a TERM/KILL si no responde."""
    if proc.poll() is not None:
        return int(proc.returncode or 0)

    signal_process_group(proc.pid, signal.SIGINT)
    code = _wait(proc, _STOP_GRACE_SEC)
    if code is not None:
        return code

    signal_process_group(proc.pid, signal.SIGTERM)
    code = _wait(proc, _TERM_GRACE_SEC)
    if code is not None:
        return code

    signal_process_group(proc.pid, signal.SIGKILL)
    return int(proc.wait())


def _cancel(proc: subprocess.Popen[Any]) -> int:
    """Cancela la corrida y muestra el mensaje limpio."""
    print("\nCancelando Locust...", flush=True)
    _stop_locust(proc)
    print_cancelled()
    return _SIGINT_EXIT


def _watch_until_exit(proc: subprocess.Popen[Any], stop_requested: list[bool]) -> int:
    """Espera a Locust y cancela la corrida si llega SIGINT o SIGTERM."""
    while True:
        if stop_requested[0]:
            return _cancel(proc)
        try:
            code = _wait(proc, _POLL_SEC)
        except KeyboardInterrupt:
            return _cancel(proc)
        if code is not None:
            return code


def _run_locust(settings: TestSettings, profile_name: str) -> int:
    """Lanza Locust en su propia sesión y propaga su código de salida."""
    global _active_proc
    proc = subprocess.Popen(  # noqa: S603
        build_command(settings),
        shell=False,
        cwd=REPO_ROOT,
        env=build_env(settings, profile_name=profile_name),
        start_new_session=True,
    )
    _active_proc = proc
    stop_requested = [False]

    def _on_signal(_signum: int, _frame: Any) -> None:
        stop_requested[0] = True

    previous_int = signal.getsignal(signal.SIGINT)
    previous_term = signal.getsignal(signal.SIGTERM)
    signal.signal(signal.SIGINT, _on_signal)
    signal.signal(signal.SIGTERM, _on_signal)
    try:
        return _watch_until_exit(proc, stop_requested)
    except KeyboardInterrupt:
        return _cancel(proc)
    finally:
        _active_proc = None
        signal.signal(signal.SIGINT, previous_int)
        signal.signal(signal.SIGTERM, previous_term)


def _open_run(settings: TestSettings) -> None:
    """Deja el SUT arriba y el pool creado antes de que Locust empiece a medir."""
    global _active_sut
    _active_sut = ensure_sut(settings.target_host, REPO_ROOT)
    provision_pool(settings.locust_users)


def main() -> int:
    """Asegura el SUT local, ejecuta Locust y apaga solo el proceso que arrancó."""
    global _active_sut
    apply_cli_overrides()
    settings, profile_name = _effective_settings()
    settings = settings.model_copy(
        update={"target_host": locust_target_host(settings.target_host)}
    )
    print_opening_banner(settings, profile=get_active_profile())
    try:
        _open_run(settings)
    except (RuntimeError, ValueError) as exc:
        print(f"[load] {exc}", flush=True)
        stop_sut(_active_sut)
        _active_sut = None
        return 1
    try:
        return _run_locust(settings, profile_name)
    finally:
        stop_sut(_active_sut)
        _active_sut = None


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        if _active_proc is not None:
            _stop_locust(_active_proc)
        stop_sut(_active_sut)
        print_cancelled()
        raise SystemExit(_SIGINT_EXIT) from None
