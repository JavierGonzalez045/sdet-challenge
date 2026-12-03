"""Punto de entrada: `python -m app` o el script `sdet-sut`.

Host y puerto salen de APP_HOST / APP_PORT (.env). Los flags CLI los sobrescriben.
Al arrancar abre el navegador en la URL navegable (localhost si el bind es 0.0.0.0).
"""

from __future__ import annotations
import argparse
import threading
import webbrowser
import httpx
import uvicorn
from app.config import get_settings
from app.server_guard import free_tcp_port

_HEALTH_ATTEMPTS = 40
_HEALTH_WAIT_SECONDS = 0.25


def _build_parser(default_host: str, default_port: int) -> argparse.ArgumentParser:
    """Construye el parser CLI con defaults tomados de la configuración."""
    parser = argparse.ArgumentParser(
        prog="python -m app",
        description="Levanta el SUT (FastAPI + Uvicorn) y abre el navegador.",
    )
    parser.add_argument(
        "--host",
        default=None,
        help=f"Host de bind (default: {default_host} desde APP_HOST).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=None,
        help=f"Puerto de bind (default: {default_port} desde APP_PORT).",
    )
    parser.add_argument(
        "--reload",
        action="store_true",
        help="Recarga automática ante cambios de código (solo desarrollo).",
    )
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="No abrir el navegador al arrancar.",
    )
    return parser


def _is_wildcard_bind(bind_host: str) -> bool:
    """True si el host escucha en todas las interfaces y no se puede navegar."""
    if bind_host in {"::", "[::]"}:
        return True
    octets = bind_host.split(".")
    return len(octets) == 4 and all(octet == "0" for octet in octets)


def _browser_origin(bind_host: str, port: int) -> str:
    """Arma la URL que el navegador puede abrir."""
    host = "localhost" if _is_wildcard_bind(bind_host) else bind_host
    return f"http://{host}:{port}"


def _health_is_up(origin: str) -> bool:
    """True si este origen responde 200 en /health."""
    try:
        response = httpx.get(f"{origin}/health", timeout=0.5)
    except httpx.HTTPError:
        return False
    return response.status_code == 200


def _say(message: str) -> None:
    """Escribe una línea de arranque y la muestra al momento."""
    print(message, flush=True)


def _print_startup(host: str, port: int, origin: str, reload: bool, no_browser: bool) -> None:
    """Muestra el uvicorn equivalente y dónde escucha el proceso."""
    reload_flag = " --reload" if reload else ""
    raw = f"uvicorn app.main:app --host {host} --port {port}{reload_flag}"
    _say(f"[sut] Equivale a: {raw}")
    _say(f"[sut] Escuchando en http://{host}:{port}")
    if no_browser:
        _say(f"[sut] Navegador: {origin}")


def _open_browser_when_ready(origin: str) -> None:
    """Abre el navegador cuando /health de este arranque pasa a responder."""
    if _health_is_up(origin):
        _say(f"[sut] Ya responde {origin}; no abro otra ventana.")
        return

    def _wait_and_open() -> None:
        pause = threading.Event()
        for _ in range(_HEALTH_ATTEMPTS):
            if _health_is_up(origin):
                webbrowser.open(origin)
                return
            pause.wait(_HEALTH_WAIT_SECONDS)

    _say(f"[sut] Abriendo el navegador en: {origin}")
    threading.Thread(target=_wait_and_open, name="sut-browser", daemon=True).start()


def main() -> None:
    """Arranca Uvicorn con settings de entorno y overrides opcionales de CLI."""
    settings = get_settings()
    args = _build_parser(settings.app_host, settings.app_port).parse_args()
    host = args.host or settings.app_host
    port = args.port if args.port is not None else settings.app_port
    origin = _browser_origin(host, port)
    free_tcp_port(port, _say)
    _print_startup(host, port, origin, args.reload, args.no_browser)
    if not args.no_browser:
        _open_browser_when_ready(origin)
    uvicorn.run("app.main:app", host=host, port=port, reload=args.reload)


if __name__ == "__main__":
    main()
