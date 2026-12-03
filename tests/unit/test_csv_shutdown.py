"""El writer CSV de Locust termina limpio cuando el shutdown cierra los archivos."""

from __future__ import annotations
from pathlib import Path
import gevent
import pytest
from locust.env import Environment
from locust.stats import StatsCSVFileWriter
from performance.reporting.csv_guard import install_csv_shutdown_guard

pytestmark = pytest.mark.unit


def test_stats_writer_termina_si_cierran_los_csv(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cerrar los CSV durante el sleep del writer no deja excepción en el greenlet."""
    import locust.stats as stats

    monkeypatch.setattr(stats, "CSV_STATS_INTERVAL_SEC", 0.05)
    install_csv_shutdown_guard()
    writer = StatsCSVFileWriter(Environment(), [0.95], str(tmp_path / "locust"))
    greenlet = gevent.spawn(writer.stats_writer)
    gevent.sleep(0.02)
    writer.close_files()
    gevent.joinall([greenlet], timeout=1)
    assert greenlet.dead
    assert greenlet.exception is None
