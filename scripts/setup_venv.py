#!/usr/bin/env python3
"""Setup local: .venv Python >=3.12, dependencias del repo y suite e2e (npm + Chromium)."""

from __future__ import annotations
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path, PureWindowsPath
from typing import Final

REPO_ROOT: Final[Path] = Path(__file__).resolve().parents[1]
VENV_DIR: Final[Path] = REPO_ROOT / ".venv"
E2E_DIR: Final[Path] = REPO_ROOT / "e2e"
MIN_VERSION: Final[tuple[int, int]] = (3, 12)
_VERSION_PROBE: Final[str] = (
    "import sys; v=sys.version_info; print(f'{v.major}.{v.minor}.{v.micro}')"
)
_VERBOSE: Final[bool] = os.environ.get("SETUP_VERBOSE", "").lower() in {"1", "true", "yes"}
_COLOR: Final[bool] = sys.stdout.isatty() and os.environ.get("NO_COLOR") is None


def _c(code: str, text: str) -> str:
    """Aplica color ANSI si la salida es un TTY."""
    if not _COLOR:
        return text
    return f"\033[{code}m{text}\033[0m"


def _log(kind: str, message: str, *, err: bool = False) -> None:
    """Log unificado: step / ok / warn / err / cmd."""
    styles = {
        "step": ("36", "▸"),
        "ok": ("32", "✓"),
        "warn": ("33", "!"),
        "err": ("31", "✗"),
        "cmd": ("90", "$"),
        "info": ("90", "·"),
    }
    color, mark = styles.get(kind, ("0", "·"))
    prefix = _c(color, f"[setup] {mark}")
    print(f"{prefix} {message}", file=sys.stderr if err else sys.stdout, flush=True)


def _die(message: str, code: int = 1) -> int:
    """Imprime error y retorna código de salida."""
    _log("err", message, err=True)
    return code


def _os_family() -> str:
    """Clasifica el SO en windows, macos o linux."""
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
    """Minors de Python a considerar (más reciente → 3.12)."""
    newest = max(14, sys.version_info.minor if sys.version_info.major == 3 else 14)
    return list(range(newest, MIN_VERSION[1] - 1, -1))


def _candidate_commands(family: str) -> list[list[str]]:
    """Comandos candidatos ordenados de más reciente a más genérico."""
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
    found: list[Path] = []
    for minor in _supported_minors():
        found.append(Path(f"/opt/local/bin/python3.{minor}"))
        found.append(
            Path(
                "/opt/local/Library/Frameworks/Python.framework/Versions/"
                f"3.{minor}/bin/python3.{minor}"
            )
        )
    root = Path("/opt/local/bin")
    if root.is_dir():
        found.extend(sorted(root.glob("python3.*"), reverse=True))
    return found


def _extra_python_binaries(family: str) -> list[list[str]]:
    """Rutas absolutas habituales fuera de PATH."""
    extras: list[Path] = []
    if family == "macos":
        brew = shutil.which("brew")
        if brew is not None:
            for minor in _supported_minors():
                prefix = subprocess.run(  # noqa: S603
                    [brew, "--prefix", f"python@{MIN_VERSION[0]}.{minor}"],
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


def _run(
    command: list[str],
    *,
    cwd: Path | None = None,
    quiet: bool = False,
    env: dict[str, str] | None = None,
) -> int:
    """Ejecuta un comando; en modo quiet captura salida salvo error."""
    _log("cmd", " ".join(command))
    use_quiet = quiet and not _VERBOSE
    completed = subprocess.run(  # noqa: S603
        command,
        cwd=cwd or REPO_ROOT,
        check=False,
        capture_output=use_quiet,
        text=True,
        env=env,
    )
    if use_quiet and completed.returncode != 0:
        if completed.stdout:
            print(completed.stdout, end="")
        if completed.stderr:
            print(completed.stderr, end="", file=sys.stderr)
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
    return _run([*prefix, str(port), "install", "python312"])


def _install_with_winget() -> int:
    """Instala Python 3.12 con winget en Windows."""
    winget = shutil.which("winget")
    if winget is None:
        _log("warn", "winget no disponible. Instala Python 3.12+ desde python.org", err=True)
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


_APT_PYTHON_PACKAGES: Final[tuple[str, ...]] = (
    "python3.12",
    "python3.12-venv",
    "python3.12-dev",
)
_DEADSNAKES_PPA: Final[str] = "ppa:deadsnakes/ppa"


def apt_candidate_version(policy_text: str) -> str | None:
    """Devuelve el Candidate de `apt-cache policy`, o None si no hay paquete."""
    for line in policy_text.splitlines():
        stripped = line.strip()
        if not stripped.startswith("Candidate:"):
            continue
        candidate = stripped.split(":", 1)[1].strip()
        if candidate and candidate != "(none)":
            return candidate
        return None
    return None


def _apt_env() -> dict[str, str]:
    """Evita prompts de apt/needrestart en WSL y en instalaciones desatendidas."""
    env = os.environ.copy()
    env["DEBIAN_FRONTEND"] = "noninteractive"
    env["NEEDRESTART_MODE"] = "a"
    return env


def _apt_invoke(args: list[str]) -> list[str]:
    """Antepone sudo sin perder DEBIAN_FRONTEND (sudo limpia el entorno)."""
    sudo = shutil.which("sudo")
    if sudo is None:
        return args
    return [sudo, "DEBIAN_FRONTEND=noninteractive", "NEEDRESTART_MODE=a", *args]


def _apt_get() -> str | None:
    """Ruta de apt-get, o None si esta distro no lo tiene."""
    return shutil.which("apt-get")


def _python312_candidate() -> str | None:
    """Consulta si apt ya puede instalar python3.12."""
    apt_cache = shutil.which("apt-cache")
    if apt_cache is None:
        return None
    result = subprocess.run(  # noqa: S603
        [apt_cache, "policy", "python3.12"],
        capture_output=True,
        text=True,
        check=False,
        timeout=20,
    )
    if result.returncode != 0:
        return None
    return apt_candidate_version(result.stdout)


def _enable_deadsnakes(apt: str) -> int:
    """Activa el PPA deadsnakes. Ubuntu 22.04 y 26.04 no publican Python 3.12."""
    _log("info", "Esta Ubuntu no trae Python 3.12 en apt. Añadiendo el PPA deadsnakes…")
    code = _run(
        _apt_invoke([apt, "install", "-y", "software-properties-common"]),
        quiet=True,
        env=_apt_env(),
    )
    if code != 0:
        return code
    add_repo = shutil.which("add-apt-repository")
    if add_repo is None:
        return _die("No apareció add-apt-repository. Instala software-properties-common.")
    return _run(
        _apt_invoke([add_repo, "-y", _DEADSNAKES_PPA]),
        env=_apt_env(),
    )


def _install_python312_apt(apt: str) -> int:
    """Instala el intérprete 3.12 junto al Python del sistema, sin reemplazarlo."""
    return _run(
        _apt_invoke([apt, "install", "-y", *_APT_PYTHON_PACKAGES]),
        env=_apt_env(),
    )


def _install_with_apt() -> int:
    """Instala Python 3.12 con apt. En 22.04/26.04 usa deadsnakes; en 24.04, el archivo oficial."""
    apt = _apt_get()
    if apt is None:
        return _die("apt-get no disponible. Instala Python 3.12+ y reintenta.")
    if _run(_apt_invoke([apt, "update"]), quiet=True, env=_apt_env()) != 0:
        return 1
    if _python312_candidate() is None:
        if _enable_deadsnakes(apt) != 0:
            return 1
        if _run(_apt_invoke([apt, "update"]), quiet=True, env=_apt_env()) != 0:
            return 1
    if _python312_candidate() is None:
        return _die("python3.12 no está en apt ni en el PPA deadsnakes.")
    return _install_python312_apt(apt)


def _install_on_macos() -> int:
    """Intenta Homebrew y, si no hay, MacPorts."""
    if shutil.which("brew"):
        _log("info", "Instalando Python con Homebrew…")
        return _install_with_brew()
    port = shutil.which("port") or (
        "/opt/local/bin/port" if Path("/opt/local/bin/port").is_file() else None
    )
    if port is not None:
        _log("info", "Instalando Python con MacPorts…")
        return _install_with_macports()
    _log("warn", "Sin Homebrew/MacPorts. Instala Python 3.12+ y reintenta.", err=True)
    return 1


def install_python(family: str) -> int:
    """Instala Python >=3.12 con el gestor nativo del SO."""
    _log("step", f"Instalando Python >={MIN_VERSION[0]}.{MIN_VERSION[1]} ({family})")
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
    _log("step", "Entorno virtual (.venv)")
    target = venv_python_path(family)
    if target.is_file():
        existing = _probe_interpreter([str(target)])
        if existing is not None and existing[:2] >= MIN_VERSION:
            _log("ok", f"Reutilizado (.venv Python {existing[0]}.{existing[1]}.{existing[2]})")
            return 0
        _log("info", "El .venv actual no cumple >=3.12; se recreará")
        shutil.rmtree(VENV_DIR)
    code = _run([*python_cmd, "-m", "venv", str(VENV_DIR)])
    if code == 0:
        _log("ok", "Creado .venv")
    return code


def install_project(family: str) -> int:
    """Instala el proyecto en modo editable dentro del venv."""
    _log("step", "Dependencias Python (pip install -e .)")
    python_bin = venv_python_path(family)
    if not python_bin.is_file():
        return _die(f"No se encontró el intérprete del venv: {python_bin}")
    upgrade = _run(
        [str(python_bin), "-m", "pip", "install", "--upgrade", "pip"],
        quiet=True,
    )
    if upgrade != 0:
        return upgrade
    code = _run(
        [str(python_bin), "-m", "pip", "install", "-e", str(REPO_ROOT)],
        quiet=True,
    )
    if code == 0:
        _log("ok", "Paquete sdet-challenge instalado en el venv")
    return code


def first_existing_file(candidates: list[Path]) -> str | None:
    """Devuelve la primera ruta que existe."""
    for path in candidates:
        if path.is_file():
            return str(path)
    return None


def windows_npm_candidates() -> list[Path]:
    """Rutas habituales de npm cuando el PATH de CMD todavía no se actualizó."""
    roots = [
        os.environ.get("ProgramFiles", ""),
        os.environ.get("ProgramFiles(x86)", ""),
        str(Path(os.environ.get("LOCALAPPDATA", "")) / "Programs"),
    ]
    names = ("npm.cmd", "npm.exe")
    return [Path(root) / "nodejs" / name for root in roots if root for name in names]


def find_npm() -> str | None:
    """Localiza npm en PATH o, en Windows, en la carpeta de instalación de Node."""
    found = shutil.which("npm")
    if found:
        return found
    if sys.platform != "win32":
        return None
    return first_existing_file(windows_npm_candidates())


def node_dir_marker(npm: str) -> str:
    """Carpeta de Node con LF final. Sin ese salto, `set /p` de CMD no lee nada."""
    return f"{PureWindowsPath(npm).parent}\n"


def _remember_node_dir(npm: str) -> None:
    """Guarda la carpeta de Node para que el launcher de CMD la ponga en PATH."""
    if sys.platform != "win32":
        return
    marker = VENV_DIR / ".node_dir"
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(node_dir_marker(npm), encoding="utf-8", newline="\n")


def _expose_node_on_path(npm: str) -> None:
    """Deja `node` visible: npm.cmd no lo hereda si se invocó por ruta absoluta."""
    node_dir = str(Path(npm).resolve().parent)
    current = os.environ.get("PATH", "")
    parts = [part for part in current.split(os.pathsep) if part]
    already = any(os.path.normcase(part) == os.path.normcase(node_dir) for part in parts)
    if not already:
        os.environ["PATH"] = node_dir + (os.pathsep + current if current else "")
    _remember_node_dir(npm)


def _install_node_windows() -> int:
    """Instala Node.js LTS (22 o superior) con winget."""
    winget = shutil.which("winget")
    if winget is None:
        return _die("winget no está disponible. No se pudo instalar Node.js.")
    _log("info", "Instalando Node.js LTS con winget…")
    code = _run(
        [
            winget,
            "install",
            "-e",
            "--id",
            "OpenJS.NodeJS.LTS",
            "--accept-package-agreements",
            "--accept-source-agreements",
        ]
    )
    if find_npm() is not None:
        _log("ok", "Node.js disponible")
        return 0
    return code or 1


def _ensure_npm(family: str) -> str | None:
    """Devuelve npm. En Windows lo instala si falta; en macOS no toca un Node ya presente."""
    npm = find_npm()
    if npm is None and family == "windows":
        if _install_node_windows() != 0:
            return None
        npm = find_npm()
    if npm is None:
        _log(
            "warn",
            "npm no está en PATH. Instala Node.js 22+ y vuelve a ejecutar el setup.",
            err=True,
        )
        return None
    _expose_node_on_path(npm)
    return npm


def _install_playwright_chromium(npm: str) -> int:
    """Descarga Chromium de Playwright. En macOS no instala paquetes del sistema."""
    code = _run(
        [npm, "exec", "--", "playwright", "install", "chromium"],
        cwd=E2E_DIR,
        quiet=True,
    )
    if code != 0:
        return _die("Falló `playwright install chromium`")
    _log("ok", "Chromium de Playwright instalado")
    return 0


def _install_playwright_linux_deps(npm: str) -> int:
    """Instala libnspr4 y el resto de librerías que Chromium exige en Ubuntu/WSL."""
    _log("info", "Librerías de Chromium en Ubuntu (libnspr4, libnss3, …). Pide sudo.")
    code = _run(
        [npm, "exec", "--", "playwright", "install-deps", "chromium"],
        cwd=E2E_DIR,
    )
    if code != 0:
        return _die("Falló `playwright install-deps chromium`. Revisa el prompt de sudo.")
    _log("ok", "Librerías de Chromium instaladas")
    return 0


def install_e2e(family: str) -> int:
    """Instala dependencias npm de e2e/ y Chromium de Playwright."""
    _log("step", "Suite Playwright (e2e/)")
    if not (E2E_DIR / "package.json").is_file():
        return _die(f"No se encontró {E2E_DIR / 'package.json'}")
    npm = _ensure_npm(family)
    if npm is None:
        return 1 if family == "windows" else 0
    if _run([npm, "install", "--ignore-scripts"], cwd=E2E_DIR, quiet=True) != 0:
        return _die("Falló `npm install` en e2e/")
    _log("ok", "node_modules listo")
    if _install_playwright_chromium(npm) != 0:
        return 1
    if family != "linux":
        return 0
    return _install_playwright_linux_deps(npm)


def activation_command(family: str) -> str:
    """Comando de activación manual (fallback si el launcher no pudo sourcer)."""
    if family == "windows":
        return r".\.venv\Scripts\Activate.ps1"
    return "source .venv/bin/activate"


def resolve_python(family: str) -> list[str] | None:
    """Encuentra Python >=3.12 o intenta instalarlo."""
    python_cmd = find_best_python(family)
    if python_cmd is not None:
        return python_cmd
    if install_python(family) != 0:
        _die("No se pudo instalar Python automáticamente. Instala 3.12+ y reintenta.")
        return None
    python_cmd = find_best_python(family)
    if python_cmd is None:
        _die("Python 3.12+ instalado, pero no visible en PATH. Reabre la terminal.")
    return python_cmd


_CMD_ENV_HOOK = (
    'if exist "%~dp0..\\..\\scripts\\enable_cmd_env.cmd" '
    'call "%~dp0..\\..\\scripts\\enable_cmd_env.cmd"\r\n'
)


def hook_windows_activate() -> None:
    """Al activar el venv en CMD, enseña a leer `VAR=valor comando` como en bash."""
    if sys.platform != "win32":
        return
    activate = VENV_DIR / "Scripts" / "activate.bat"
    if not activate.is_file():
        return
    text = activate.read_text(encoding="utf-8", errors="replace")
    if "enable_cmd_env.cmd" in text:
        return
    if not text.endswith("\n") and not text.endswith("\r"):
        text += "\r\n"
    activate.write_text(text + _CMD_ENV_HOOK, encoding="utf-8", newline="\n")


def _write_activate_marker(family: str) -> None:
    """Escribe un marcador para que el launcher active el venv en la shell padre."""
    marker = REPO_ROOT / ".venv" / ".setup_activate"
    marker.write_text(activation_command(family) + "\n", encoding="utf-8")


def _print_summary(family: str) -> None:
    """Resumen final del setup."""
    _log("ok", "Setup completo")
    _log("info", "SUT:        python -m app   (o: sdet-sut; abre el navegador)")
    _log("info", "Salir venv: deactivate")
    _log("info", "E2E:        cd e2e && npm test")
    _log("info", "Gate:       python scripts/ai_harness_gate.py .")
    if os.environ.get("SETUP_ACTIVATE") == "1":
        _log("ok", "El launcher activará el venv en esta terminal")
        return
    _log("warn", f"Activa el venv: {activation_command(family)}", err=True)


def main() -> int:
    """Orquesta detección de SO, venv, pip y e2e."""
    family = _os_family()
    _log("step", f"Sistema: {family} ({platform.system()} {platform.machine()})")
    _log("info", f"Bootstrap: Python {platform.python_version()}")

    python_cmd = resolve_python(family)
    if python_cmd is None:
        return 1
    version = _probe_interpreter(python_cmd)
    if version is None:
        return _die("No se pudo leer la versión del intérprete seleccionado.")
    _log(
        "ok",
        f"Python {version[0]}.{version[1]}.{version[2]} ← {' '.join(python_cmd)}",
    )

    if create_venv(python_cmd, family) != 0:
        return _die("Falló la creación del entorno virtual (.venv).")
    if install_project(family) != 0:
        return _die("Falló `pip install -e .` dentro del venv.")
    if install_e2e(family) != 0:
        return 1

    _write_activate_marker(family)
    hook_windows_activate()
    _print_summary(family)
    return 0


if __name__ == "__main__":
    sys.exit(main())
