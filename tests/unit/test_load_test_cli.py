"""Flags de run_load_test equivalentes a las variables de entorno de Locust."""

from __future__ import annotations
import os
import pytest
from performance.run_load_test import apply_cli_overrides

pytestmark = pytest.mark.unit


def test_cli_copia_users_spawn_tiempo_y_perfil(monkeypatch: pytest.MonkeyPatch) -> None:
    """Los flags quedan en el entorno con la misma prioridad que LOCUST_* y LOAD_PROFILE."""
    for key in ("LOCUST_USERS", "LOCUST_SPAWN_RATE", "LOCUST_RUN_TIME", "LOAD_PROFILE"):
        monkeypatch.delenv(key, raising=False)
    apply_cli_overrides(
        ["--users", "5", "--spawn-rate", "5", "--run-time", "15s", "--profile", "smoke"]
    )
    assert os.environ["LOCUST_USERS"] == "5"
    assert os.environ["LOCUST_SPAWN_RATE"] == "5"
    assert os.environ["LOCUST_RUN_TIME"] == "15s"
    assert os.environ["LOAD_PROFILE"] == "smoke"


def test_cli_sin_flags_conserva_el_entorno(monkeypatch: pytest.MonkeyPatch) -> None:
    """Invocar el script sin flags no borra una variable que ya estaba definida."""
    monkeypatch.setenv("LOCUST_USERS", "9")
    monkeypatch.setenv("LOAD_PROFILE", "default")
    apply_cli_overrides([])
    assert os.environ["LOCUST_USERS"] == "9"
    assert os.environ["LOAD_PROFILE"] == "default"
