"""Flujo unificado Docker: Playwright → Locust → harness (gate + evals + MCP)."""

from __future__ import annotations
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def _run(argv: list[str]) -> int:
    """Ejecuta un comando sin shell y retorna su exit code."""
    print(f"[qa-all] → {' '.join(argv)}", flush=True)
    completed = subprocess.run(argv, cwd=REPO_ROOT, check=False)  # noqa: S603
    return int(completed.returncode)


def main() -> int:
    """Corre las suites en orden; detiene el flujo ante el primer fallo."""
    steps: list[list[str]] = [
        ["npm", "test", "--prefix", "e2e"],
        [sys.executable, "performance/run_load_test.py"],
        [sys.executable, "scripts/run_harness_suite.py"],
    ]
    for argv in steps:
        code = _run(argv)
        if code != 0:
            print(f"[qa-all] falló con exit code {code}", flush=True)
            return code
    print("[qa-all] todas las suites OK", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
