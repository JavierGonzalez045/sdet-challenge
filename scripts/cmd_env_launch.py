"""Ejecuta en CMD un comando con prefijo `VAR=valor`, como lo hace bash."""

from __future__ import annotations
import ctypes
import os
import subprocess
import sys
from ctypes import wintypes
from pathlib import Path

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
    if any("=" in token for token in tokens):
        return _parse_with_equals(macro_key, tokens)
    return _parse_split_equals(macro_key, tokens)


def _parse_with_equals(macro_key: str, tokens: list[str]) -> tuple[dict[str, str], list[str]]:
    """Lee tokens que todavía traen `clave=valor`."""
    env: dict[str, str] = {}
    rest = tokens
    if rest and rest[0].startswith("="):
        env[macro_key] = rest[0][1:]
        rest = rest[1:]
    for index, token in enumerate(rest):
        if "=" not in token or token.startswith("-"):
            return env, rest[index:]
        key, value = token.split("=", 1)
        env[key] = value
    return env, []


def _parse_split_equals(macro_key: str, tokens: list[str]) -> tuple[dict[str, str], list[str]]:
    """Reconstruye pares clave/valor cuando CMD ya separó el '='."""
    if not tokens:
        return {}, []
    env = {macro_key: tokens[0]}
    index = 1
    while index < len(tokens) and not _is_command(tokens[index]):
        if index + 1 >= len(tokens) or not _is_env_key(tokens[index]):
            break
        env[tokens[index]] = tokens[index + 1]
        index += 2
    return env, tokens[index:]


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


def main(argv: list[str] | None = None) -> int:
    """Punto de entrada de los alias `doskey` instalados al activar el venv."""
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) >= 2 and args[0] == "--run" and args[1] == "locust":
        return run_command(["locust", *args[2:]])
    if len(args) >= 2 and args[0] == "--env":
        env, command = parse_env_command(args[1], args[2:])
        os.environ.update(env)
        return run_command(command)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
