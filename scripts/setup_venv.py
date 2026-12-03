#!/usr/bin/env python3
"""Crea .venv con Python >=3.12 e instala el proyecto (macOS, Linux y Windows)."""

from __future__ import annotations
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Final

REPO_ROOT: Final[Path] = Path(__file__).resolve().parents[1]
VENV_DIR: Final[Path] = REPO_ROOT / ".venv"
MIN_VERSION: Final[tuple[int, int]] = (3, 12)
_VERSION_PROBE: Final[str] = (
    "import sys; v=sys.version_info; print(f'{v.major}.{v.minor}.{v.micro}')"
)


def _info(message: str) -> None:
    """Imprime un mensaje de progreso en stdout."""
    print(f"[setup_venv] {message}", flush=True)


def _warn(message: str) -> None:
    """Imprime una advertencia en stderr."""
    print(f"[setup_venv] AVISO: {message}", file=sys.stderr, flush=True)


def _die(message: str, code: int = 1) -> int:
    """Imprime un error en stderr y retorna el código de salida."""
    print(f"[setup_venv] ERROR: {message}", file=sys.stderr, flush=True)
    return code


def _os_family() -> str:
    """Clasifica el sistema operativo en windows, macos o linux."""
    system = platform.system().lower()
    if system == "windows":
        return "windows"
    if system == "darwin":
        return "macos"
    return "linux"


def _parse_version(text: str) -> tuple[int, int, int] | None:
    """Parsea una versión X.Y.Z desde la salida de un intérprete."""
    token = text.strip().split()[-1] if text.strip() else ""
    parts = token.split(".")
    if len(parts) < 2:
        return None
    try:
        major = int(parts[0])
        minor = int(parts[1])
        patch = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 0
    except ValueError:
        return None
    return major, minor, patch


def _probe_interpreter(command: list[str]) -> tuple[int, int, int] | None:
    """Obtiene la versión de un intérprete Python sin shell=True."""
    try:
        result = subprocess.run(  # noqa: S603
            [*command, "-c", _VERSION_PROBE],
            capture_output=True,
            text=True,
            check=False,
            timeout=20,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    return _parse_version(result.stdout)


def _supported_minors() -> list[int]:
    """Minors de Python a considerar, del más reciente soportado al mínimo (3.12)."""
    newest = max(14, sys.version_info.minor if sys.version_info.major == 3 else 14)
    return list(range(newest, MIN_VERSION[1] - 1, -1))


def _candidate_commands(family: str) -> list[list[str]]:
    """Lista de comandos candidatos ordenados de más reciente a más genérico."""
    named = [f"python3.{minor}" for minor in _supported_minors()]
    named.extend(["python3", "python"])
    commands: list[list[str]] = [[name] for name in named if shutil.which(name)]
    if family == "windows" and shutil.which("py"):
        py_cmds = [["py", f"-3.{minor}"] for minor in _supported_minors()]
        py_cmds.append(["py", "-3"])
        commands = py_cmds + commands
    return commands


def _mac_port_binaries() -> list[Path]:
    """Binarios Python de MacPorts en rutas conocidas."""
    roots = [
        Path("/opt/local/bin"),
        Path("/opt/local/Library/Frameworks/Python.framework/Versions"),
    ]
    found: list[Path] = []
    for minor in _supported_minors():
        found.append(Path(f"/opt/local/bin/python3.{minor}"))
        found.append(
            Path(
                f"/opt/local/Library/Frameworks/Python.framework/Versions/"
                f"3.{minor}/bin/python3.{minor}"
            )
        )
    for root in roots[:1]:
        if root.is_dir():
            found.extend(sorted(root.glob("python3.*"), reverse=True))
    return found


def _extra_python_binaries(family: str) -> list[list[str]]:
    """Rutas absolutas habituales cuando el instalador aún no actualizó el PATH."""
    extras: list[Path] = []
    if family == "macos":
        brew = shutil.which("brew")
        if brew is not None:
            for minor in _supported_minors():
                formula = f"python@{MIN_VERSION[0]}.{minor}"
                prefix = subprocess.run(  # noqa: S603
                    [brew, "--prefix", formula],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                if prefix.returncode == 0:
                    extras.append(Path(prefix.stdout.strip()) / "bin" / "python3")
        for minor in _supported_minors():
            extras.append(Path(f"/opt/homebrew/bin/python3.{minor}"))
            extras.append(Path(f"/usr/local/bin/python3.{minor}"))
        extras.extend(_mac_port_binaries())
    elif family == "windows":
        local = Path(os.environ.get("LOCALAPPDATA", ""))
        for minor in _supported_minors():
            tag = f"Python3{minor}"
            extras.append(local / "Programs" / "Python" / tag / "python.exe")
            extras.append(Path(rf"C:\{tag}\python.exe"))
    return [[str(path)] for path in extras if path.is_file()]


def find_best_python(family: str) -> list[str] | None:
    """Selecciona el intérprete >=3.12 más reciente disponible."""
    scored: list[tuple[tuple[int, int, int], list[str]]] = []
    seen: set[str] = set()
    for command in [*_candidate_commands(family), *_extra_python_binaries(family)]:
        key = " ".join(command)
        if key in seen:
            continue
        seen.add(key)
        version = _probe_interpreter(command)
        if version is None or version[:2] < MIN_VERSION:
            continue
        scored.append((version, command))
    if not scored:
        return None
    scored.sort(key=lambda item: item[0], reverse=True)
    return scored[0][1]


def _run(command: list[str], *, cwd: Path | None = None) -> int:
    """Ejecuta un comando mostrando salida en vivo; retorna el exit code."""
    _info("$ " + " ".join(command))
    completed = subprocess.run(command, cwd=cwd or REPO_ROOT, check=False)  # noqa: S603
    return completed.returncode


def _install_with_brew() -> int:
    """Instala Python 3.12 con Homebrew."""
    brew = shutil.which("brew")
    if brew is None:
        return 1
    return _run([brew, "install", "python@3.12"])


def _install_with_macports() -> int:
    """Instala Python 3.12 con MacPorts."""
    port = shutil.which("port")
    if port is None and Path("/opt/local/bin/port").is_file():
        port = "/opt/local/bin/port"
    if port is None:
        return 1
    sudo = shutil.which("sudo")
    prefix = [sudo] if sudo else []
    return _run([*prefix, port, "install", "python312"])


def _install_with_winget() -> int:
    """Instala Python 3.12 con winget en Windows."""
    winget = shutil.which("winget")
    if winget is None:
        _warn("winget no está disponible. Instala Python 3.12+ desde https://www.python.org/downloads/")
        return 1
    return _run(
        [
            winget,
            "install",
            "-e",
            "--id",
            "Python.Python.3.12",
            "--accept-package-agreements",
            "--accept-source-agreements",
        ]
    )


def _install_with_apt() -> int:
    """Instala Python 3.12 con apt en Linux Debian/Ubuntu."""
    apt = shutil.which("apt-get")
    if apt is None:
        _warn("apt-get no está disponible. Instala python3.12 manualmente y reintenta.")
        return 1
    sudo = shutil.which("sudo")
    prefix = [sudo] if sudo else []
    code = _run([*prefix, apt, "update"])
    if code != 0:
        return code
    return _run([*prefix, apt, "install", "-y", "python3.12", "python3.12-venv", "python3.12-dev"])


def _install_on_macos() -> int:
    """Intenta Homebrew y, si no hay, MacPorts."""
    if shutil.which("brew"):
        _info("Instalando con Homebrew (python@3.12)...")
        return _install_with_brew()
    port = shutil.which("port") or (
        "/opt/local/bin/port" if Path("/opt/local/bin/port").is_file() else None
    )
    if port is not None:
        _info("Instalando con MacPorts (python312)...")
        return _install_with_macports()
    _warn(
        "No hay Homebrew ni MacPorts. Instala Python 3.12+ desde "
        "https://www.python.org/downloads/ o `brew install python@3.12`."
    )
    return 1


def install_python(family: str) -> int:
    """Instala Python >=3.12 con el gestor nativo del sistema operativo."""
    _info(f"No hay Python >={MIN_VERSION[0]}.{MIN_VERSION[1]}. Intentando instalarlo ({family})...")
    if family == "macos":
        return _install_on_macos()
    if family == "windows":
        return _install_with_winget()
    return _install_with_apt()


def venv_python_path(family: str) -> Path:
    """Ruta al intérprete dentro de .venv según el SO."""
    if family == "windows":
        return VENV_DIR / "Scripts" / "python.exe"
    return VENV_DIR / "bin" / "python"


def create_venv(python_cmd: list[str], family: str) -> int:
    """Crea (o recrea) el entorno virtual en .venv."""
    target = venv_python_path(family)
    if target.is_file():
        existing = _probe_interpreter([str(target)])
        if existing is not None and existing[:2] >= MIN_VERSION:
            _info(f"Reutilizando .venv existente ({existing[0]}.{existing[1]}.{existing[2]}).")
            return 0
        _info("El .venv actual no cumple >=3.12; se recreará.")
        shutil.rmtree(VENV_DIR)
    return _run([*python_cmd, "-m", "venv", str(VENV_DIR)])


def install_project(family: str) -> int:
    """Instala el proyecto en modo editable dentro del venv."""
    python_bin = venv_python_path(family)
    if not python_bin.is_file():
        return _die(f"No se encontró el intérprete del venv: {python_bin}")
    upgrade = _run([str(python_bin), "-m", "pip", "install", "--upgrade", "pip"])
    if upgrade != 0:
        return upgrade
    return _run([str(python_bin), "-m", "pip", "install", "-e", str(REPO_ROOT)])


def activation_command(family: str) -> str:
    """Devuelve el comando de activación adecuado para la shell actual."""
    if family == "windows":
        return r".\.venv\Scripts\Activate.ps1"
    return "source .venv/bin/activate"


def resolve_python(family: str) -> list[str] | None:
    """Encuentra Python >=3.12 o intenta instalarlo; None si no hay intérprete usable."""
    python_cmd = find_best_python(family)
    if python_cmd is not None:
        return python_cmd
    if install_python(family) != 0:
        _die(
            "No se pudo instalar Python automáticamente. "
            "Instala Python 3.12+ y vuelve a ejecutar: "
            "python3 scripts/setup_venv.py"
        )
        return None
    python_cmd = find_best_python(family)
    if python_cmd is None:
        _die(
            "Python 3.12+ se instaló, pero no está visible en PATH. "
            "Cierra y abre la terminal, luego reintenta el script."
        )
    return python_cmd


def _print_activation_hint(family: str) -> None:
    """Muestra el comando de activación para la shell del usuario."""
    _info("Entorno listo.")
    print()
    print("Activa el entorno en esta terminal:")
    print(f"  {activation_command(family)}")
    print()
    print("Luego puedes levantar el SUT o correr las suites Python.")


def main() -> int:
    """Orquesta detección de SO, Python, creación de venv e instalación."""
    family = _os_family()
    _info(f"Sistema detectado: {family} ({platform.system()} {platform.machine()})")
    _info(f"Bootstrapper actual: Python {platform.python_version()} ({sys.executable})")

    python_cmd = resolve_python(family)
    if python_cmd is None:
        return 1

    version = _probe_interpreter(python_cmd)
    if version is None:
        return _die("No se pudo leer la versión del intérprete seleccionado.")
    _info(f"Usando {' '.join(python_cmd)} (Python {version[0]}.{version[1]}.{version[2]})")

    if create_venv(python_cmd, family) != 0:
        return _die("Falló la creación del entorno virtual (.venv).")
    if install_project(family) != 0:
        return _die("Falló `pip install -e .` dentro del venv.")

    _print_activation_hint(family)
    return 0


if __name__ == "__main__":
    sys.exit(main())
