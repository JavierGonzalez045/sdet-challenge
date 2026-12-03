"""CLI ergonómico para construir la imagen y orquestar suites vía Docker Compose.

Invoca `docker` / `docker compose` con lista de argumentos (nunca shell=True).
"""

from __future__ import annotations
import argparse
import fnmatch
import os
import shutil
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Final

REPO_ROOT: Final[Path] = Path(__file__).resolve().parents[1]
IMAGE_TAG: Final[str] = "sdet-challenge:latest"
COMPOSE_FILE: Final[Path] = REPO_ROOT / "docker-compose.yml"
SUITE_CHOICES: Final[tuple[str, ...]] = (
    "playwright",
    "locust",
    "harness",
    "mcp",
    "all",
)
PROFILE_BY_SUITE: Final[dict[str, str]] = {
    "playwright": "playwright",
    "locust": "locust",
    "harness": "harness",
    "mcp": "mcp",
    "all": "qa-all",
}
SERVICE_BY_SUITE: Final[dict[str, str]] = {
    "playwright": "playwright",
    "locust": "locust",
    "harness": "harness",
    "mcp": "mcp",
    "all": "qa-all",
}
_ALL_PROFILES: Final[tuple[str, ...]] = (
    "playwright",
    "locust",
    "harness",
    "mcp",
    "qa-all",
)


def _die(message: str, code: int = 1) -> int:
    """Imprime un error en stderr y retorna el código de salida."""
    print(message, file=sys.stderr)
    return code


def _require_binaries() -> str | None:
    """Verifica que docker y docker compose estén disponibles."""
    docker_bin = shutil.which("docker")
    if docker_bin is None:
        return (
            "No se encontró `docker` en PATH. En macOS con MacPorts: "
            "`sudo port install colima qemu docker docker-compose-plugin "
            "docker-buildx-plugin`, exporta `/opt/local/bin` en PATH "
            "y ejecuta `colima start`."
        )
    probe = subprocess.run(  # noqa: S603
        [docker_bin, "compose", "version"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if probe.returncode != 0:
        return (
            "`docker compose` no responde. Instala el plugin Compose v2 "
            "(MacPorts: `docker-compose-plugin`) y asegúrate de que el daemon "
            "esté activo (`colima start` o Docker Desktop)."
        )
    return None


def _ensure_host_reports_dir() -> None:
    """Crea ./reports en el host para el bind mount de evidencias."""
    (REPO_ROOT / "reports").mkdir(parents=True, exist_ok=True)


def _run(argv: Sequence[str]) -> int:
    """Ejecuta un comando en el root del repo sin shell."""
    print(f"+ {' '.join(argv)}", flush=True)
    completed = subprocess.run(list(argv), cwd=REPO_ROOT, check=False)  # noqa: S603
    return int(completed.returncode)


def _compose(*args: str) -> list[str]:
    """Construye argv de docker compose apuntando al compose file del repo."""
    return [
        "docker",
        "compose",
        "-f",
        str(COMPOSE_FILE),
        *args,
    ]


def _profile_flags() -> list[str]:
    """Expande --profile para todos los perfiles de suites."""
    flags: list[str] = []
    for profile in _ALL_PROFILES:
        flags.extend(["--profile", profile])
    return flags


def _load_dockerignore_patterns() -> list[str]:
    """Carga los patrones de .dockerignore (omite líneas vacías y comentarios)."""
    dockerignore = REPO_ROOT / ".dockerignore"
    if not dockerignore.is_file():
        return []
    patterns: list[str] = []
    for line in dockerignore.read_text().splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#"):
            patterns.append(stripped)
    return patterns


def _is_ignored(path: Path, patterns: list[str]) -> bool:
    """Devuelve True si la ruta debe excluirse según los patrones .dockerignore."""
    relative = str(path.relative_to(REPO_ROOT))
    for pattern in patterns:
        if pattern.startswith("!"):
            continue
        # Comparar nombre de archivo y ruta relativa completa
        if fnmatch.fnmatch(path.name, pattern) or fnmatch.fnmatch(relative, pattern):
            return True
        # Patrón de directorio: docs/ → cualquier ruta que empiece por docs/
        if pattern.endswith("/") and relative.startswith(pattern):
            return True
        # Patrón glob doble: **/node_modules/** / **/__pycache__/
        if "**" in pattern:
            glob_base = pattern.replace("**/", "").rstrip("/*")
            if glob_base in relative:
                return True
    return False


def _show_build_context() -> None:
    """Lista archivos del contexto de build agrupados por instrucciones COPY del Dockerfile."""
    patterns = _load_dockerignore_patterns()
    # Grupos según las instrucciones COPY del Dockerfile
    groups: list[tuple[str, list[str | Path]]] = [
        ("pyproject.toml + README.md", ["pyproject.toml", "README.md"]),
        ("app/  (SUT FastAPI + SQLite)", ["app"]),
        ("tests/  (unit · evals · mcp)", ["tests"]),
        ("performance/  (Locust)", ["performance"]),
        ("scripts/  (harness + docker_qa)", ["scripts"]),
        ("mcp_server/  (FastMCP)", ["mcp_server"]),
        (
            "Docs raíz  (AGENTS · AI_HARNESS · MCP · AUDIT)",
            ["AGENTS.md", "AI_HARNESS.md", "MCP.md", "AUDIT.md"],
        ),
        (
            "e2e/package.json + package-lock.json",
            ["e2e/package.json", "e2e/package-lock.json"],
        ),
        ("e2e/  (Playwright TypeScript)", ["e2e"]),
        ("reports/.gitkeep", ["reports/.gitkeep"]),
    ]

    print("\n╔══════════════════════════════════════════════════════════════╗")
    print("║          Contexto de build  →  sdet-challenge:latest        ║")
    print("╠══════════════════════════════════════════════════════════════╣")
    print(f"║  Raíz del repositorio: {str(REPO_ROOT)[-38:]:<38} ║")
    print("╚══════════════════════════════════════════════════════════════╝\n")

    total_files = 0
    for label, entries in groups:
        file_list: list[Path] = []
        for entry in entries:
            target = REPO_ROOT / str(entry)
            if target.is_dir():
                file_list.extend(
                    p for p in target.rglob("*")
                    if p.is_file() and not _is_ignored(p, patterns)
                )
            elif target.is_file() and not _is_ignored(target, patterns):
                file_list.append(target)
        count = len(file_list)
        total_files += count
        marker = "✓" if count > 0 else "·"
        print(f"  {marker}  COPY  {label:<46}  [{count:>4} archivo(s)]")
        if count <= 8:
            for f in file_list:
                print(f"       └─ {f.relative_to(REPO_ROOT)}")
    print(f"\n  Total estimado en contexto: {total_files} archivo(s) (excluye .dockerignore)\n")


def _show_image_layers() -> None:
    """Muestra las capas de la imagen construida con tamaños."""
    print("\n── Capas de la imagen (docker history) ─────────────────────────")
    _run(["docker", "history", "--no-trunc", "--format",
          "table {{.CreatedBy}}\t{{.Size}}", IMAGE_TAG])
    # Resumen de tamaño total
    inspect_cmd = ["docker", "image", "inspect", IMAGE_TAG,
                   "--format", "Tamaño total de la imagen: {{.Size}} bytes"]
    _run(inspect_cmd)
    print()


def cmd_prepare(args: argparse.Namespace) -> int:
    """Construye la imagen sdet-challenge:latest.

    Con --verbose usa --progress=plain para ver cada capa en detalle y
    muestra el contexto de build y las capas resultantes.
    Con --show-context lista los archivos incluidos antes de construir.
    """
    if getattr(args, "show_context", False) or getattr(args, "verbose", False):
        _show_build_context()

    # --show-context sin --verbose: solo listar, no construir
    if getattr(args, "show_context", False) and not getattr(args, "verbose", False):
        return 0

    build_cmd = ["docker", "build", "-t", IMAGE_TAG]
    if args.no_cache:
        build_cmd.append("--no-cache")
    if getattr(args, "verbose", False):
        # --progress=plain: muestra stdout/stderr de cada RUN sin colapsar
        build_cmd.extend(["--progress", "plain"])
    build_cmd.append(str(REPO_ROOT))

    code = _run(build_cmd)

    if code == 0 and getattr(args, "verbose", False):
        _show_image_layers()

    return code


def _published_sut_port() -> int:
    """Puerto del host que publica el servicio sut de Compose."""
    raw = os.environ.get("SUT_HOST_PORT", "8000")
    return int(raw) if raw.isdigit() else 8000


def _free_published_sut_port() -> None:
    """Cierra un SUT local de Python que esté ocupando el puerto publicado."""
    from app.server_guard import free_tcp_port

    free_tcp_port(_published_sut_port(), lambda message: print(message, flush=True))


def cmd_sut(_: argparse.Namespace) -> int:
    """Levanta solo el SUT en primer plano (depuración)."""
    _ensure_host_reports_dir()
    _free_published_sut_port()
    return _run(_compose("up", "--build", "sut"))


def _ensure_sut_healthy() -> int:
    """Levanta sut en detached y espera el healthcheck."""
    _ensure_host_reports_dir()
    _free_published_sut_port()
    return _run(_compose("up", "-d", "--build", "--wait", "sut"))


def cmd_run(args: argparse.Namespace) -> int:
    """Ejecuta una suite aislada o el flujo completo tras sut healthy."""
    suite: str = args.suite
    profile = PROFILE_BY_SUITE[suite]
    service = SERVICE_BY_SUITE[suite]
    ready = _ensure_sut_healthy()
    if ready != 0:
        return ready
    return _run(
        _compose(
            "--profile",
            profile,
            "run",
            "--rm",
            "--no-deps",
            service,
        )
    )


def cmd_status(_: argparse.Namespace) -> int:
    """Muestra el estado de los servicios Compose del proyecto."""
    return _run(_compose("ps", "-a"))


def cmd_down(_: argparse.Namespace) -> int:
    """Detiene y elimina contenedores/redes del proyecto (conserva el volumen)."""
    return _run(_compose(*_profile_flags(), "down", "--remove-orphans"))


def cmd_clean(_: argparse.Namespace) -> int:
    """Borra contenedores, volumen SQLite, imagen y caché de build del proyecto."""
    steps: list[list[str]] = [
        _compose(*_profile_flags(), "down", "--remove-orphans", "--volumes"),
        ["docker", "rmi", "-f", IMAGE_TAG],
        ["docker", "builder", "prune", "-f"],
    ]
    last_code = 0
    for argv in steps:
        code = _run(argv)
        # rmi puede fallar si la imagen no existe; no aborta el clean.
        if code != 0 and argv[1] != "rmi":
            last_code = code
    print(
        "Limpieza lista. Siguiente: python scripts/docker_qa.py prepare "
        "(build completo, sin CACHED) y luego run all.",
        flush=True,
    )
    return last_code


def build_parser() -> argparse.ArgumentParser:
    """Define el CLI con un verbo por intención."""
    parser = argparse.ArgumentParser(
        prog="docker_qa",
        description=(
            "Orquesta Docker/Compose del sdet-challenge "
            "(prepare, sut, run, status, down, clean)."
        ),
    )
    sub = parser.add_subparsers(dest="command", required=True)

    prepare = sub.add_parser("prepare", help=f"Construye la imagen {IMAGE_TAG}")
    prepare.add_argument(
        "--no-cache",
        action="store_true",
        help="Ignora capas CACHED (rebuild completo sin borrar la imagen previa).",
    )
    prepare.add_argument(
        "--verbose",
        action="store_true",
        help=(
            "Muestra contexto de build, usa --progress=plain (cada capa en detalle) "
            "y lista las capas de la imagen al finalizar. Útil para depuración QA."
        ),
    )
    prepare.add_argument(
        "--show-context",
        action="store_true",
        help=(
            "Lista los archivos del contexto de build "
            "(sin construir la imagen)."
        ),
    )
    prepare.set_defaults(func=cmd_prepare)

    sut = sub.add_parser("sut", help="Levanta solo el SUT en foreground")
    sut.set_defaults(func=cmd_sut)

    run = sub.add_parser("run", help="Ejecuta una suite o el flujo completo")
    run.add_argument(
        "suite",
        choices=SUITE_CHOICES,
        help="playwright | locust | harness | mcp | all",
    )
    run.set_defaults(func=cmd_run)

    status = sub.add_parser("status", help="Lista contenedores del proyecto")
    status.set_defaults(func=cmd_status)

    down = sub.add_parser("down", help="Apaga servicios Compose (conserva volumen)")
    down.set_defaults(func=cmd_down)

    clean = sub.add_parser(
        "clean",
        help="Borra contenedores, volumen SQLite, imagen y caché de build",
    )
    clean.set_defaults(func=cmd_clean)

    return parser


def main(argv: list[str] | None = None) -> int:
    """Punto de entrada del CLI docker_qa."""
    parser = build_parser()
    args = parser.parse_args(argv)
    missing = _require_binaries()
    if missing is not None:
        return _die(missing)
    if not COMPOSE_FILE.is_file():
        return _die(f"No existe {COMPOSE_FILE}")
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
