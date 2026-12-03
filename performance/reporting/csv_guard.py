"""Evita que el writer CSV de Locust reviente al cerrar los archivos."""

from __future__ import annotations
from typing import Any

_INSTALLED = False


def _handles(writer: Any) -> tuple[Any, ...]:
    """Devuelve los archivos CSV que Locust cierra en el shutdown."""
    return (
        writer.requests_csv_filehandle,
        writer.stats_history_csv_filehandle,
        writer.failures_csv_filehandle,
        writer.exceptions_csv_filehandle,
    )


def install_csv_shutdown_guard() -> None:
    """Ignora el seek sobre un CSV que el shutdown de Locust ya cerró.

    El greenlet `stats_writer` sigue vivo cuando `close_files()` cierra los
    CSV. El siguiente ciclo hace seek y Locust lo reporta como crítico
    (`ValueError: I/O operation on closed file`) aunque la corrida ya terminó.
    """
    global _INSTALLED
    if _INSTALLED:
        return
    from locust.stats import StatsCSVFileWriter

    original = StatsCSVFileWriter.stats_writer

    def stats_writer(self: StatsCSVFileWriter) -> None:
        """Deja morir el writer si los CSV ya se cerraron."""
        try:
            original(self)
        except ValueError:
            if any(handle.closed for handle in _handles(self)):
                return
            raise

    StatsCSVFileWriter.stats_writer = stats_writer  # type: ignore[method-assign]
    _INSTALLED = True
