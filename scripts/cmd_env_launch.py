"""Ejecuta en CMD un comando con prefijo `VAR=valor`, como lo hace bash.

CMD parte `LOCUST_USERS=5` por el `=` y busca un programa llamado `LOCUST_USERS`.
Al activar el venv, `enable_cmd_env.cmd` pone en el PATH un `.cmd` por cada
variable. Ese `.cmd` reenvía aquí los argumentos ya separados.
"""

from __future__ import annotations
import ctypes
import os
import subprocess
import sys
from ctypes import wintypes
from pathlib import Path

ENV_COMMANDS: tuple[str, ...] = (
    "LOCUST_USERS",
    "LOCUST_SPAWN_RATE",
    "LOCUST_RUN_TIME",
    "LOAD_PROFILE",
    "TARGET_HOST",
    "LOAD_TRANSFER_AMOUNT",
    "LOAD_CURRENCY",
    "DATABASE_PATH",
    "LOAD_WAIT_MIN_SECONDS",
    "LOAD_WAIT_MAX_SECONDS",
    "LOAD_REQUEST_TIMEOUT_SECONDS",
)
_COMMANDS = frozenset({"python", "python.exe", "py", "locust", "locust.exe"})
_STD_INPUT = wintypes.DWORD(0xFFFFFFF6)


def _is_env_key(token: str) -> bool:
    """True si el token parece un nombre de variable de entorno."""
    body = token.replace("_", "")
    return bool(body) and body.isalnum() and token.isupper() and token[0].isalpha()


def _is_command(token: str) -> bool:
    """True si el token es el ejecutable que sigue a las asignaciones."""
    return Path(token).name.lower() in _COMMANDS


def parse_env_command(macro_key: str, tokens: list[str]) -> tuple[dict[str, str], list[str]]:
    """Separa asignaciones del comando. CMD a veces se come el signo '='."""
    if not tokens:
        return {}, []
    env, index = _take_macro_value(macro_key, tokens)
    while index < len(tokens):
        extra, index, done = _take_next_assignment(tokens, index)
        if done:
            break
        env.update(extra)
    return env, tokens[index:]


def _take_macro_value(macro_key: str, tokens: list[str]) -> tuple[dict[str, str], int]:
    """El primer tramo es el valor de la variable que dio nombre al .cmd."""
    first = tokens[0]
    if _is_command(first):
        return {}, 0
    if first.startswith("="):
        return {macro_key: first[1:]}, 1
    key, sep, value = first.partition("=")
    if sep and key == macro_key:
        return {macro_key: value}, 1
    return {macro_key: first}, 1


def _take_next_assignment(
    tokens: list[str], index: int
) -> tuple[dict[str, str], int, bool]:
    """Lee un par clave/valor. True si desde aquí ya empieza el comando."""
    token = tokens[index]
    if _is_command(token):
        return {}, index, True
    if "=" in token and not token.startswith("-"):
        key, value = token.split("=", 1)
        if _is_env_key(key):
            return {key: value}, index + 1, False
        return {}, index, True
    nxt = index + 1
    if _is_env_key(token) and nxt < len(tokens) and not _is_command(tokens[nxt]):
        return {token: tokens[nxt]}, nxt + 1, False
    return {}, index, True


def strip_line_continuations(tokens: list[str]) -> tuple[list[str], bool]:
    """Quita las barras de continuación de bash. True si la línea quedó abierta."""
    cleaned: list[str] = []
    open_ended = False
    for piece in tokens:
        if piece == "\\":
            open_ended = True
            continue
        if piece.endswith("\\"):
            open_ended = True
            kept = piece[:-1].rstrip()
            if kept:
                cleaned.append(kept)
            continue
        open_ended = False
        cleaned.append(piece)
    return cleaned, open_ended


def _kernel32() -> ctypes.WinDLL:
    """kernel32 con firmas explícitas. Sin ellas ctypes falla en Windows de 64 bits."""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetStdHandle.argtypes = [wintypes.DWORD]
    kernel.GetStdHandle.restype = wintypes.HANDLE
    kernel.GetNumberOfConsoleInputEvents.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(wintypes.DWORD),
    ]
    kernel.GetNumberOfConsoleInputEvents.restype = wintypes.BOOL
    kernel.ReadConsoleW.argtypes = [
        wintypes.HANDLE,
        ctypes.c_wchar_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        ctypes.c_void_p,
    ]
    kernel.ReadConsoleW.restype = wintypes.BOOL
    return kernel


def console_has_pending_input() -> bool:
    """True si la consola ya tiene teclas pegadas y no hay que bloquear la lectura."""
    if sys.platform != "win32":
        return False
    kernel = _kernel32()
    handle = kernel.GetStdHandle(_STD_INPUT)
    pending = wintypes.DWORD()
    if not kernel.GetNumberOfConsoleInputEvents(handle, ctypes.byref(pending)):
        return False
    return int(pending.value) > 0


def read_console_line() -> str:
    """Lee una línea que ya está en el búfer de la consola."""
    kernel = _kernel32()
    handle = kernel.GetStdHandle(_STD_INPUT)
    buffer = ctypes.create_unicode_buffer(8192)
    read = wintypes.DWORD()
    if not kernel.ReadConsoleW(handle, buffer, 8191, ctypes.byref(read), None):
        return ""
    return buffer.value.strip("\r\n")


def pasted_continuation_lines() -> list[str]:
    """Completa un comando bash partido con `\\` cuando el pegado ya está en CMD."""
    lines: list[str] = []
    while console_has_pending_input():
        line = read_console_line().strip()
        if line == "":
            break
        more = line.endswith("\\")
        kept = line[:-1].strip() if more else line
        if kept:
            lines.append(kept)
        if not more:
            break
    return lines


def command_argv(tokens: list[str]) -> list[str]:
    """Arma el argv real. `python` y `locust` salen del mismo intérprete del venv."""
    if not tokens:
        return []
    name = Path(tokens[0]).name.lower()
    if name in {"python", "python.exe"}:
        return [sys.executable, *tokens[1:]]
    if name in {"locust", "locust.exe"}:
        return [sys.executable, "-m", "locust", *tokens[1:]]
    return tokens


def run_command(tokens: list[str]) -> int:
    """Aplica continuaciones `\\` y ejecuta el comando sin shell."""
    cleaned, open_ended = strip_line_continuations(tokens)
    if open_ended:
        for line in pasted_continuation_lines():
            extra, _ = strip_line_continuations(line.split())
            cleaned.extend(extra)
    argv = command_argv(cleaned)
    if not argv:
        return 1
    completed = subprocess.run(argv, check=False)  # noqa: S603
    return int(completed.returncode)


def _shim_text(arguments: str) -> str:
    """Un .cmd: reenvía a este módulo lo que CMD ya separó por `=`."""
    launch = '"%~dp0..\\python.exe" "%~dp0..\\..\\..\\scripts\\cmd_env_launch.py"'
    return f"@echo off\r\n{launch} {arguments} %*\r\nexit /b\r\n"


def _write_shim(path: Path, arguments: str) -> None:
    """Escribe el .cmd en ASCII y CRLF para que CMD no altere `%*`."""
    path.write_text(_shim_text(arguments), encoding="ascii", newline="")


def install_shims(directory: Path) -> None:
    """Crea los .cmd que CMD ejecuta al partir `VAR=valor` por el signo igual."""
    directory.mkdir(parents=True, exist_ok=True)
    for name in ENV_COMMANDS:
        _write_shim(directory / f"{name}.cmd", f"--env {name}")
    _write_shim(directory / "locust.cmd", "--run locust")


def main(argv: list[str] | None = None) -> int:
    """Punto de entrada de los `.cmd` instalados al activar el venv."""
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) >= 2 and args[0] == "--install-shims":
        install_shims(Path(args[1]))
        return 0
    if len(args) >= 2 and args[0] == "--run" and args[1] == "locust":
        return run_command(["locust", *args[2:]])
    if len(args) >= 2 and args[0] == "--env":
        env, command = parse_env_command(args[1], args[2:])
        os.environ.update(env)
        return run_command(command)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
