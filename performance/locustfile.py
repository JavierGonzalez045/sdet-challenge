"""Punto de entrada de Locust que ensambla el perfil activo, usuarios y SLO gate."""

from __future__ import annotations
import logging
import os
import signal
from pathlib import Path
from typing import Any
from locust import HttpUser, between, events
from locust.env import Environment
from locust.runners import WorkerRunner
from performance.data.provision import provision_pool, write_opening_snapshot
from performance.profiles.workloads import get_active_profile
from performance.reporting.console_report import (
    print_final_report,
    print_opening_banner,
    start_live_reporter,
    stop_live_reporter,
)
from performance.reporting.csv_guard import install_csv_shutdown_guard
from performance.reporting.slo_gate import build_summary
from performance.sut_process import SutHandle, ensure_sut, locust_target_host, sut_is_healthy
from performance.tasks.banking_tasks import (
    STATE,
    ReplayRecord,
    build_weighted_tasks,
    take_identity,
)
from tests.config import get_test_settings

logger = logging.getLogger(__name__)
install_csv_shutdown_guard()
ACTIVE_PROFILE = get_active_profile()
REPO_ROOT = Path(__file__).resolve().parents[1]
_started_sut: SutHandle | None = None


class BankingUser(HttpUser):
    """Usuario virtual del portal configurado dinámicamente por el perfil activo."""

    host = get_test_settings().target_host
    wait_time = between(
        get_test_settings().load_wait_min_seconds,
        get_test_settings().load_wait_max_seconds,
    )
    tasks = build_weighted_tasks(ACTIVE_PROFILE)

    def on_start(self) -> None:
        """Asigna cuentas exclusivas e historial de reintentos al usuario."""
        self.identity = take_identity()
        self.replays: list[ReplayRecord] = []


def _is_worker(environment: Environment) -> bool:
    """Determina si el nodo actual es un worker distribuido."""
    return isinstance(environment.runner, WorkerRunner)


def _install_interrupt_cleanup() -> None:
    """Al recibir SIGINT/SIGTERM, apaga el live reporter antes del shutdown de Locust."""
    previous_int = signal.getsignal(signal.SIGINT)
    previous_term = signal.getsignal(signal.SIGTERM)

    def _wrap(previous: signal.Handlers, signum: int, frame: Any) -> None:
        stop_live_reporter()
        if callable(previous):
            previous(signum, frame)

    signal.signal(
        signal.SIGINT,
        lambda signum, frame: _wrap(previous_int, signum, frame),
    )
    signal.signal(
        signal.SIGTERM,
        lambda signum, frame: _wrap(previous_term, signum, frame),
    )


def _prepare_target(environment: Environment) -> str:
    """En Windows apunta a 127.0.0.1 y levanta el SUT local si /health no responde."""
    global _started_sut
    settings = get_test_settings()
    pinned = locust_target_host(environment.host or settings.target_host)
    environment.host = pinned
    if not sut_is_healthy(pinned):
        _started_sut = ensure_sut(pinned, REPO_ROOT, stop_after=False)
    return pinned


@events.test_start.add_listener
def _on_test_start(environment: Environment, **_kwargs: object) -> None:
    """Aprovisiona identidades de carga y captura saldos iniciales antes del tráfico."""
    if _is_worker(environment):
        return
    pinned = _prepare_target(environment)
    settings = get_test_settings()
    if os.environ.get("LOCUST_BANNER_PRINTED") != "1":
        print_opening_banner(settings, profile=ACTIVE_PROFILE, host=pinned)
    runner = environment.runner
    pool_size = int(runner.target_user_count) if runner is not None else 0
    if pool_size < 1:
        pool_size = settings.locust_users
    try:
        identities, captured_at, balances = provision_pool(pool_size)
        write_opening_snapshot(captured_at, balances)
    except Exception as exc:
        STATE.pool = []
        STATE.start_error = f"{type(exc).__name__}: {exc}"
        logger.exception("no se pudo aprovisionar el pool de carga")
        return
    STATE.pool = identities
    STATE.cursor = 0
    STATE.start_error = None
    STATE.client_errors = 0
    _install_interrupt_cleanup()
    start_live_reporter(environment)


@events.quitting.add_listener
def _on_quitting(environment: Environment, **_kwargs: object) -> None:
    """Valida SLOs e integridad financiera y define el exit code del proceso."""
    if _is_worker(environment):
        return
    stop_live_reporter()
    summary = build_summary(
        environment,
        start_error=STATE.start_error,
        client_errors=STATE.client_errors,
    )
    environment.process_exit_code = 0 if summary["ok"] else 1
    print_final_report(environment, summary)
    logger.info("SLO gate ok=%s violations=%s", summary["ok"], summary["violations"])
