"""Punto de entrada: `python -m app` o el script `sdet-sut`.

Host y puerto salen de APP_HOST / APP_PORT (.env). Los flags CLI los sobrescriben.
"""

from __future__ import annotations
import argparse
import uvicorn
from app.config import get_settings


def _build_parser(default_host: str, default_port: int) -> argparse.ArgumentParser:
    """Construye el parser CLI con defaults tomados de la configuración."""
    parser = argparse.ArgumentParser(
        prog="python -m app",
        description="Levanta el SUT (FastAPI + Uvicorn).",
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
    return parser


def main() -> None:
    """Arranca Uvicorn con settings de entorno y overrides opcionales de CLI."""
    settings = get_settings()
    args = _build_parser(settings.app_host, settings.app_port).parse_args()
    host = args.host or settings.app_host
    port = args.port if args.port is not None else settings.app_port
    print(f"[sut] Escuchando en http://{host}:{port}")
    print(f"[sut] Abre en el navegador: {settings.base_url}")
    uvicorn.run(
        "app.main:app",
        host=host,
        port=port,
        reload=args.reload,
    )


if __name__ == "__main__":
    main()
