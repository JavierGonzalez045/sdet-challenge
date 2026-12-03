"""Parsers del guardián de puerto del SUT."""

from __future__ import annotations
from app.server_guard import pids_from_lsof, pids_from_netstat


def test_lsof_ignores_the_current_pid_and_blank_lines() -> None:
    """lsof -t solo conserva PIDs ajenos."""
    stdout = "\n4242\n\n7\n"
    assert pids_from_lsof(stdout, own_pid=7) == {4242}


def test_netstat_keeps_only_listeners_on_the_target_port() -> None:
    """netstat no confunde el puerto con otro que solo lo contiene."""
    stdout = "\n".join(
        [
            "  TCP    127.0.0.1:8000    0.0.0.0:0    LISTENING    111",
            "  TCP    0.0.0.0:8000      0.0.0.0:0    LISTENING    222",
            "  TCP    0.0.0.0:18000     0.0.0.0:0    LISTENING    333",
            "  TCP    127.0.0.1:8000    0.0.0.0:0    ESTABLISHED  444",
        ]
    )
    assert pids_from_netstat(stdout, port=8000, own_pid=222) == {111}
