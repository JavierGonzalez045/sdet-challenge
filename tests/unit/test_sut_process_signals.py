"""Señales al process group del SUT/Locust en Unix y Windows."""

from __future__ import annotations
import signal
from unittest.mock import MagicMock, patch
import pytest
from performance.sut_process import signal_process_group

pytestmark = pytest.mark.unit


def test_signal_process_group_usa_killpg_en_unix() -> None:
    """En macOS/Linux la parada suave va al process group."""
    with (
        patch("performance.sut_process.sys.platform", "linux"),
        patch("performance.sut_process.os.killpg", create=True) as killpg,
    ):
        signal_process_group(4242, signal.SIGINT)
    killpg.assert_called_once_with(4242, signal.SIGINT)


def test_signal_process_group_ctrl_break_en_windows() -> None:
    """Con start_new_session, Windows recibe CTRL_BREAK en lugar de killpg."""
    ctrl_break = object()
    with (
        patch("performance.sut_process.sys.platform", "win32"),
        patch("performance.sut_process.signal.CTRL_BREAK_EVENT", ctrl_break, create=True),
        patch("performance.sut_process.os.kill") as kill,
        patch("performance.sut_process.subprocess.run") as run,
    ):
        signal_process_group(4242, signal.SIGINT)
    kill.assert_called_once_with(4242, ctrl_break)
    run.assert_not_called()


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
