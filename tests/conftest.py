"""Fixtures compartidos para suites Python (unit, evals, mcp).

La automatización Playwright del Reto 2 vive en `e2e/` (TypeScript).
"""

from __future__ import annotations
import os
import subprocess
import sys
from pathlib import Path
import pytest
from tests.config import TestSettings, get_test_settings


def pytest_configure(config: pytest.Config) -> None:
    """Crea los directorios de artefactos antes de iniciar la sesión."""
    del config
    Path("reports").mkdir(parents=True, exist_ok=True)


def _should_open_html_report(config: pytest.Config) -> bool:
    """Indica si abrir el reporte HTML al final (solo local; nunca en CI/xdist)."""
    if hasattr(config, "workerinput") or os.environ.get("CI") or os.environ.get("GITHUB_ACTIONS"):
        return False
    return os.environ.get("OPEN_TEST_REPORT", "1").strip() not in {"0", "false", "no"}


def _open_path_in_browser(path: Path) -> None:
    """Abre un reporte HTML local con el visor por defecto del SO."""
    target = str(path.resolve())
    if sys.platform == "darwin":
        cmd = ["open", target]
    elif sys.platform.startswith("linux"):
        cmd = ["xdg-open", target]
    elif sys.platform.startswith("win"):
        cmd = ["cmd", "/c", "start", "", target]
    else:
        return
    subprocess.run(cmd, shell=False, check=False, capture_output=True)  # noqa: S603


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    """Abre el reporte pytest-html al finalizar la sesión local si existe."""
    del exitstatus
    if not _should_open_html_report(session.config):
        return
    htmlpath = session.config.getoption("htmlpath", default=None)
    if htmlpath and (report := Path(str(htmlpath))).is_file():
        _open_path_in_browser(report)


@pytest.fixture(scope="session")
def test_settings() -> TestSettings:
    """Expone la configuración centralizada de pruebas."""
    return get_test_settings()
