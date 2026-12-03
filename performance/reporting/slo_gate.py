"""Evaluación de SLOs de latencia y errores inesperados al cerrar Locust."""

from __future__ import annotations
import json
from decimal import Decimal
from typing import Any
from locust.env import Environment
from performance.verify_integrity import SUMMARY_REPORT_PATH, verify_integrity
from tests.config import get_test_settings

_P95_PERCENTILE = 0.95


def _rate_pct(failures: int, requests: int) -> Decimal | None:
    """Calcula la tasa de fallos inesperados en porcentaje.

    @param failures: Solicitudes 5xx, timeouts o excepciones.
    @param requests: Solicitudes registradas.
    @returns: Porcentaje exacto, o None si no hubo tráfico.
    """
    if requests <= 0:
        return None
    return (Decimal(failures) * Decimal(100)) / Decimal(requests)


def _format_rate(rate: Decimal | None) -> str | None:
    """Formatea una tasa para el JSON de resumen.

    @param rate: Porcentaje o None.
    @returns: Texto a 4 decimales, o None.
    """
    if rate is None:
        return None
    return format(rate.quantize(Decimal("0.0001")), "f")


def _p95_ms(total: Any) -> int | None:
    """Obtiene el percentil 95 global en milisegundos.

    @param total: Entrada agregada de estadísticas de Locust.
    @returns: p95, o None si no hubo solicitudes.
    """
    if int(total.num_requests) <= 0:
        return None
    return int(total.get_response_time_percentile(_P95_PERCENTILE))


def _slo_violations(p95: int | None, rate: Decimal | None, requests: int) -> list[str]:
    """Compara latencia y tasa de error contra los umbrales configurados.

    @param p95: Latencia p95 en milisegundos.
    @param rate: Tasa de errores inesperados.
    @param requests: Volumen registrado.
    @returns: Mensajes de violación. Vacío si ambos SLOs se cumplen.
    """
    settings = get_test_settings()
    if requests <= 0:
        return ["no se registraron solicitudes; no es posible evaluar los SLOs"]
    violations: list[str] = []
    if p95 is None or p95 >= settings.slo_p95_latency_ms:
        violations.append(f"p95 {p95} ms no cumple el SLO < {settings.slo_p95_latency_ms} ms")
    threshold = Decimal(str(settings.slo_max_error_rate_pct))
    if rate is None or rate >= threshold:
        shown = _format_rate(rate)
        violations.append(f"tasa de error {shown} % no cumple el SLO < {threshold} %")
    return violations


def _write_summary(summary: dict[str, Any]) -> None:
    """Persiste el resumen de SLOs.

    @param summary: Documento serializable.
    """
    SUMMARY_REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    SUMMARY_REPORT_PATH.write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def _violations(
    start_error: str | None,
    slo_violations: list[str],
    integrity: dict[str, Any],
) -> list[str]:
    """Junta fallos de arranque, SLO e integridad.

    @param start_error: Fallo de aprovisionamiento, si ocurrió.
    @param slo_violations: Violaciones de latencia o tasa de error.
    @param integrity: Reporte de verify_integrity.
    @returns: Lista combinada. Vacía si la corrida es aceptable.
    """
    violations = list(slo_violations)
    if start_error:
        violations.insert(0, start_error)
    if not integrity["ok"]:
        violations.extend(str(item) for item in integrity["anomalies"])
    return violations


def _summary_payload(
    *,
    p95: int | None,
    rate: Decimal | None,
    requests: int,
    failures: int,
    client_errors: int,
    integrity: dict[str, Any],
    violations: list[str],
) -> dict[str, Any]:
    """Arma el documento de resumen sin escribirlo."""
    threshold = get_test_settings()
    return {
        "ok": not violations,
        "p95_ms": p95,
        "p95_threshold_ms": threshold.slo_p95_latency_ms,
        "error_rate_pct": _format_rate(rate),
        "error_rate_threshold_pct": str(threshold.slo_max_error_rate_pct),
        "requests": requests,
        "unexpected_failures": failures,
        "client_errors": client_errors,
        "integrity_ok": bool(integrity["ok"]),
        "integrity_report": "reports/locust-integrity.json",
        "violations": violations,
    }


def build_summary(
    environment: Environment,
    *,
    start_error: str | None = None,
    client_errors: int = 0,
) -> dict[str, Any]:
    """Evalúa SLOs, ejecuta la integridad y arma el resumen de la corrida.

    @param environment: Entorno Locust al momento de quitting.
    @param start_error: Fallo de aprovisionamiento, si ocurrió.
    @param client_errors: Respuestas 4xx, informativas y fuera del SLO de 5xx.
    @returns: Resumen con ok y violations.
    """
    total = environment.stats.total
    requests, failures = int(total.num_requests), int(total.num_failures)
    p95 = _p95_ms(total)
    rate = _rate_pct(failures, requests)
    integrity = verify_integrity(require_snapshot=True)
    violations = _violations(start_error, _slo_violations(p95, rate, requests), integrity)
    summary = _summary_payload(
        p95=p95,
        rate=rate,
        requests=requests,
        failures=failures,
        client_errors=client_errors,
        integrity=integrity,
        violations=violations,
    )
    _write_summary(summary)
    return summary
