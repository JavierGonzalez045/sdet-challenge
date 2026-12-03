"""Ejecuta AI Harness Gate + evals + MCP en secuencia (perfil Docker harness)."""

from __future__ import annotations
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def _run(argv: list[str]) -> int:
    """Lanza un subproceso sin shell y propaga su código de salida."""
    completed = subprocess.run(argv, cwd=REPO_ROOT, check=False)  # noqa: S603
    return int(completed.returncode)


def main() -> int:
    """Corre gate, evals y contrato MCP; falla en el primer código distinto de 0."""
    steps: list[list[str]] = [
        [sys.executable, "scripts/ai_harness_gate.py", "."],
        [sys.executable, "-m", "pytest", "tests/evals", "-q"],
        [sys.executable, "-m", "pytest", "tests/mcp", "-q"],
    ]
    for argv in steps:
        code = _run(argv)
        if code != 0:
            return code
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
