"""Configuración centralizada del SUT (Sistema Bajo Prueba).

Todas las constantes de negocio, rutas de base de datos y parámetros JWT
se cargan desde variables de entorno con valores por defecto seguros.
Ningún valor debe hardcodearse fuera de este módulo.
"""

from __future__ import annotations
import os
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# Fallback de desarrollo explícito. En producción/CI siempre definir JWT_SECRET_KEY
# vía entorno o archivo .env (ver .env.example). No es un secreto de producción.
_DEV_JWT_FALLBACK = (
    "dev-only-insecure-fallback-change-me-before-any-real-use"
)


def _jwt_secret_from_env() -> str:
    """Obtiene la clave JWT desde el entorno o el fallback de desarrollo.

    @returns: Clave HMAC-SHA256 para firmar tokens.
    """
    return os.environ.get("JWT_SECRET_KEY", _DEV_JWT_FALLBACK)


class AppSettings(BaseSettings):
    """Configuración completa del SUT cargada desde variables de entorno."""

    model_config = SettingsConfigDict(
        env_file=(".env", ".env.example"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    database_path: str = Field(
        default="./data/sdet_challenge.db",
        description="Ruta al archivo SQLite.",
    )
    jwt_secret_key: str = Field(
        default_factory=_jwt_secret_from_env,
        description="Clave HMAC-SHA256 para firmar tokens JWT (desde JWT_SECRET_KEY).",
    )
    jwt_expiration_minutes: int = Field(
        default=60,
        ge=1,
        description="Tiempo de vida del token JWT en minutos.",
    )
    jwt_algorithm: str = Field(
        default="HS256",
        description="Algoritmo de firma JWT.",
    )
    transfer_min_amount: Decimal = Field(
        default=Decimal("1.00"),
        description="Monto mínimo permitido por transferencia.",
    )
    transfer_max_amount: Decimal = Field(
        default=Decimal("50000.00"),
        description="Monto máximo permitido por transferencia.",
    )
    transfer_fee_rate: Decimal = Field(
        default=Decimal("0.0015"),
        description="Tasa de comisión (0.0015 = 0.15%).",
    )
    base_url: str = Field(
        default="http://localhost:8000",
        description="URL base del SUT para pruebas y clientes internos.",
    )
    app_host: str = Field(
        default="0.0.0.0",
        description="Host de bind de Uvicorn (APP_HOST).",
    )
    app_port: int = Field(
        default=8000,
        ge=1,
        le=65535,
        description="Puerto de bind de Uvicorn (APP_PORT).",
    )

    @property
    def db_path(self) -> Path:
        """Retorna la ruta absoluta de la base de datos sin efectos secundarios.

        @returns: Path absoluto al archivo SQLite.
        """
        return Path(self.database_path).resolve()


@lru_cache(maxsize=1)
def get_settings() -> AppSettings:
    """Retorna la instancia singleton de configuración del SUT.

    @returns: Instancia cacheada de AppSettings.
    """
    return AppSettings()
