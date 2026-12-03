"""Configuración centralizada de las suites de prueba (SLOs, evals y Locust)."""

from __future__ import annotations
from decimal import Decimal
from functools import lru_cache
from pydantic import Field
from app.config import AppSettings

__all__ = ["TestSettings", "get_test_settings"]


class TestSettings(AppSettings):
    """Extiende AppSettings con SLOs, evals de IA y parámetros de Locust."""

    __test__ = False

    slo_p95_latency_ms: int = Field(default=500, ge=1, description="Latencia máxima p95 (ms).")
    slo_max_error_rate_pct: float = Field(
        default=1.0,
        ge=0.0,
        le=100.0,
        description="Tasa máxima de errores inesperados (%).",
    )
    slo_min_ai_accuracy: float = Field(
        default=0.85,
        ge=0.0,
        le=1.0,
        description="Precisión mínima del clasificador IA.",
    )
    slo_max_ai_latency_ms: int = Field(
        default=200,
        ge=1,
        description="Latencia máxima por caso de eval IA (ms).",
    )
    target_host: str = Field(default="http://localhost:8000", description="Host objetivo Locust.")
    locust_users: int = Field(default=50, ge=1, description="Usuarios virtuales concurrentes.")
    locust_spawn_rate: int = Field(default=5, ge=1, description="Usuarios generados por segundo.")
    locust_run_time: str = Field(default="60s", description="Duración total de la carga.")
    load_transfer_amount: Decimal = Field(
        default=Decimal("100.00"),
        description="Monto base por transferencia de carga.",
    )
    load_currency: str = Field(
        default="DOP",
        min_length=3,
        max_length=3,
        description="Moneda de las cuentas de carga.",
    )
    load_wait_min_seconds: float = Field(
        default=1.0,
        ge=0.0,
        description="Espera mínima entre tareas Locust (s).",
    )
    load_wait_max_seconds: float = Field(
        default=2.0,
        ge=0.0,
        description="Espera máxima entre tareas Locust (s).",
    )
    load_request_timeout_seconds: float = Field(
        default=5.0,
        gt=0.0,
        description="Timeout HTTP por solicitud Locust (s).",
    )


@lru_cache(maxsize=1)
def get_test_settings() -> TestSettings:
    """Retorna la instancia singleton cacheada de TestSettings."""
    return TestSettings()
