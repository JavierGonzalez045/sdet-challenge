"""La telemetría nativa de FastAPI no puede tumbar /health."""

from __future__ import annotations
import pytest
from fastapi.testclient import TestClient
from app.main import app

pytestmark = pytest.mark.unit


def test_telemetria_nativa_apagada() -> None:
    """OpenTelemetry nuevo rechaza get_logger posicional y convierte /health en 500."""
    assert app._telemetry["tracing"] is False
    assert app._telemetry["metrics"] is False
    assert app._telemetry["logs"] is False


def test_health_responde_sin_telemetria() -> None:
    """GET /health llega al handler y no revienta en el middleware de logs."""
    with TestClient(app) as client:
        response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
