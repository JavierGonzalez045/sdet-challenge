"""Prefijo VAR=valor de bash interpretado desde CMD."""

from __future__ import annotations
import os
import sys
import pytest
from scripts.cmd_env_launch import (
    command_argv,
    main,
    parse_env_command,
    strip_line_continuations,
)

pytestmark = pytest.mark.unit

_DEMO = [
    "5",
    "LOCUST_SPAWN_RATE",
    "5",
    "LOCUST_RUN_TIME",
    "15s",
    "python",
    "performance/run_load_test.py",
]


def test_cmd_reconstruye_asignaciones_sin_signo_igual() -> None:
    """CMD parte `LOCUST_USERS=5` en el nombre y el valor."""
    env, command = parse_env_command("LOCUST_USERS", _DEMO)
    assert env == {
        "LOCUST_USERS": "5",
        "LOCUST_SPAWN_RATE": "5",
        "LOCUST_RUN_TIME": "15s",
    }
    assert command == ["python", "performance/run_load_test.py"]


def test_perfil_y_valores_propios() -> None:
    """Acepta otro perfil y números distintos de los del ejemplo."""
    env, command = parse_env_command(
        "LOCUST_USERS",
        ["3", "LOAD_PROFILE", "read_heavy", "python", "performance/run_load_test.py"],
    )
    assert env == {"LOCUST_USERS": "3", "LOAD_PROFILE": "read_heavy"}
    assert command[0] == "python"


def test_conserva_el_igual_si_cmd_no_lo_parte() -> None:
    """Si el signo sigue en el token, el valor no se pierde."""
    env, command = parse_env_command(
        "LOCUST_USERS",
        ["=5", "LOAD_PROFILE=smoke", "python", "performance/run_load_test.py"],
    )
    assert env == {"LOCUST_USERS": "5", "LOAD_PROFILE": "smoke"}
    assert command == ["python", "performance/run_load_test.py"]


def test_locust_en_varias_lineas_queda_abierto() -> None:
    """La barra final de bash pide el resto del comando pegado."""
    cleaned, open_ended = strip_line_continuations(
        ["locust", "-f", "performance/locustfile.py", "--headless", "\\"]
    )
    assert open_ended is True
    assert cleaned == ["locust", "-f", "performance/locustfile.py", "--headless"]


def test_main_aplica_el_entorno_y_usa_el_python_del_venv(monkeypatch: pytest.MonkeyPatch) -> None:
    """El alias deja las variables puestas y lanza el mismo intérprete."""
    for key in ("LOCUST_USERS", "LOCUST_SPAWN_RATE", "LOCUST_RUN_TIME"):
        monkeypatch.delenv(key, raising=False)
    captured: dict[str, list[str]] = {}

    def _run(argv: list[str], check: bool = False) -> object:
        captured["argv"] = argv
        captured["users"] = [os.environ["LOCUST_USERS"]]
        return type("Done", (), {"returncode": 0})()

    monkeypatch.setattr("scripts.cmd_env_launch.subprocess.run", _run)
    code = main(["--env", "LOCUST_USERS", *_DEMO])
    assert code == 0
    assert captured["users"] == ["5"]
    assert captured["argv"] == [sys.executable, "performance/run_load_test.py"]


def test_locust_directo_entra_como_modulo(monkeypatch: pytest.MonkeyPatch) -> None:
    """`locust -f ...` se traduce a `python -m locust`."""
    captured: dict[str, list[str]] = {}

    def _run(argv: list[str], check: bool = False) -> object:
        captured["argv"] = argv
        return type("Done", (), {"returncode": 0})()

    monkeypatch.setattr("scripts.cmd_env_launch.subprocess.run", _run)
    code = main(["--run", "locust", "-f", "performance/locustfile.py", "--headless"])
    assert code == 0
    assert captured["argv"][:3] == [sys.executable, "-m", "locust"]
    assert command_argv(["python", "performance/run_load_test.py"])[0] == sys.executable
