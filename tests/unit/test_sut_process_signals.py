"""Señales al process group del SUT/Locust en Unix y Windows."""

from __future__ import annotations
import signal
from unittest.mock import MagicMock, patch
import pytest
from performance.sut_process import locust_target_host, signal_process_group

pytestmark = pytest.mark.unit


def test_localhost_en_windows_apunta_a_ipv4() -> None:
    """Locust no debe resolver localhost a ::1 cuando el SUT escucha en 127.0.0.1."""
    with patch("performance.sut_process.sys.platform", "win32"):
        assert locust_target_host("http://localhost:8000") == "http://127.0.0.1:8000"
        assert locust_target_host("http://127.0.0.1:8000") == "http://127.0.0.1:8000"
    with patch("performance.sut_process.sys.platform", "linux"):
        assert locust_target_host("http://localhost:8000") == "http://localhost:8000"


def test_signal_process_group_usa_killpg_en_unix() -> None:
    """En macOS/Linux la parada suave va al process group."""
    with (
        patch("performance.sut_process.sys.platform", "linux"),
        patch("performance.sut_process.os.killpg", create=True) as killpg,
    ):
        signal_process_group(4242, signal.SIGINT)
    killpg.assert_called_once_with(4242, signal.SIGINT)


def test_signal_process_group_taskkill_desde_el_primer_aviso_en_windows() -> None:
    """CTRL_BREAK llega a la ventana de CMD y deja el .cmd esperando S/N."""
    with (
        patch("performance.sut_process.sys.platform", "win32"),
        patch("performance.sut_process.os.kill") as kill,
        patch("performance.sut_process.subprocess.run") as run,
    ):
        signal_process_group(4242, signal.SIGINT)
    kill.assert_not_called()
    run.assert_called_once_with(
        ["taskkill", "/PID", "4242", "/T", "/F"],
        shell=False,
        capture_output=True,
        check=False,
    )


def test_signal_process_group_taskkill_si_hay_que_forzar() -> None:
    """SIGTERM/SIGKILL en Windows usan taskkill sobre el árbol del hijo."""
    completed = MagicMock()
    with (
        patch("performance.sut_process.sys.platform", "win32"),
        patch("performance.sut_process.subprocess.run", return_value=completed) as run,
    ):
        signal_process_group(4242, signal.SIGTERM)
    run.assert_called_once_with(
        ["taskkill", "/PID", "4242", "/T", "/F"],
        shell=False,
        capture_output=True,
        check=False,
    )
