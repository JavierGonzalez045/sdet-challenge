"""Servidor MCP de QA con Tools tipadas y Resources de solo lectura.

Expone el AI Harness Gate, inspección SQLite en modo lectura y resumen de
reportes recientes. Transporte por defecto: stdio (mínimo privilegio).
"""

from __future__ import annotations
import json
import re
import sqlite3
import sys
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Literal
from mcp.server.fastmcp import FastMCP

WORKSPACE_ROOT = Path(__file__).resolve().parents[1]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from app.config import get_settings  # noqa: E402
from app.money import cents_to_decimal  # noqa: E402
from scripts.ai_harness_gate import run_gate  # noqa: E402
from tests.config import get_test_settings  # noqa: E402

ACCOUNT_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
REPORT_FILES: dict[str, str] = {
    "playwright": "playwright-junit.xml",
    "locust": "locust-summary.json",
    "evals": "evals-report.json",
}
RECENT_TRANSFERS_LIMIT = 10

mcp = FastMCP(
    name="sdet-challenge-qa",
    instructions=(
        "Servidor MCP de QA de mínimo privilegio. Tools: AI Harness Gate, "
        "inspección SQLite solo lectura y resumen de reportes. "
        "Resources: AGENTS.md y SLOs vigentes."
    ),
)


def resolve_workspace_path(target_path: str) -> Path:
    """Resuelve y valida que una ruta quede estrictamente dentro del workspace.

    Las rutas relativas se anclan a WORKSPACE_ROOT (no a os.getcwd()), para que
    el servidor MCP funcione aunque el cliente lo lance desde otro cwd.

    @param target_path: Ruta relativa o absoluta solicitada por el cliente.
    @returns: Path absoluto validado dentro de WORKSPACE_ROOT.
    @raises ValueError: Si la ruta escapa del workspace (path traversal).
    """
    candidate = Path(target_path)
    resolved = (
        candidate if candidate.is_absolute() else WORKSPACE_ROOT / candidate
    ).resolve()
    if not resolved.is_relative_to(WORKSPACE_ROOT):
        raise ValueError(
            f"Ruta fuera del workspace: {target_path!r} (resuelta: {resolved})"
        )
    return resolved


def validate_account_id(account_id: str) -> str:
    """Valida el formato estricto de un identificador de cuenta.

    @param account_id: Identificador recibido del cliente MCP.
    @returns: El mismo account_id si es válido.
    @raises ValueError: Si el formato no cumple el patrón alfanumérico/guion.
    """
    if not ACCOUNT_ID_PATTERN.fullmatch(account_id):
        raise ValueError(
            "account_id inválido: solo letras, dígitos, guion y guion bajo "
            "(máx. 64 caracteres)"
        )
    return account_id


@contextmanager
def open_readonly_sqlite(db_path: Path) -> Iterator[sqlite3.Connection]:
    """Abre SQLite en modo estrictamente solo lectura y cierra al salir.

    Usa URI `mode=ro` más `PRAGMA query_only=ON` como defensa en profundidad.
    El `finally` llama a `conn.close()` porque `with sqlite3.connect(...)`
    solo gestiona transacciones, no cierra el descriptor.

    @param db_path: Ruta absoluta al archivo SQLite.
    @yields: Conexión URI con mode=ro, query_only y row_factory Row.
    @raises FileNotFoundError: Si el archivo de base de datos no existe.
    """
    if not db_path.is_file():
        raise FileNotFoundError(f"Base de datos no encontrada: {db_path}")
    uri = f"file:{db_path.as_posix()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=5.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA query_only=ON;")
        yield conn
    finally:
        conn.close()


def _fetch_account_row(conn: sqlite3.Connection, account_id: str) -> sqlite3.Row:
    """Obtiene la fila de cuenta con query parametrizada.

    @param conn: Conexión SQLite de solo lectura.
    @param account_id: Identificador de cuenta ya validado.
    @returns: Fila sqlite3.Row de la cuenta.
    @raises ValueError: Si la cuenta no existe.
    """
    account = conn.execute(
        """
        SELECT account_id, owner_username, currency, balance_cents, updated_at
        FROM accounts
        WHERE account_id = ?
        """,
        (account_id,),
    ).fetchone()
    if account is None:
        raise ValueError(f"Cuenta no encontrada: {account_id}")
    return account


def _fetch_recent_transfers(
    conn: sqlite3.Connection,
    account_id: str,
) -> list[dict[str, Any]]:
    """Lista las transferencias recientes de una cuenta.

    @param conn: Conexión SQLite de solo lectura.
    @param account_id: Identificador de cuenta ya validado.
    @returns: Lista de transferencias como diccionarios.
    """
    rows = conn.execute(
        """
        SELECT transfer_id, from_account, to_account, amount, fee, total_debited,
               currency, status, created_at
        FROM transfers
        WHERE from_account = ? OR to_account = ?
        ORDER BY created_at DESC
        LIMIT ?
        """,
        (account_id, account_id, RECENT_TRANSFERS_LIMIT),
    ).fetchall()
    return [dict(row) for row in rows]


def fetch_account_snapshot(conn: sqlite3.Connection, account_id: str) -> dict[str, Any]:
    """Consulta saldo y transferencias recientes con queries parametrizadas.

    @param conn: Conexión SQLite de solo lectura.
    @param account_id: Identificador de cuenta ya validado.
    @returns: Diccionario con saldo, moneda y transferencias recientes.
    @raises ValueError: Si la cuenta no existe.
    """
    account = _fetch_account_row(conn, account_id)
    balance = cents_to_decimal(int(account["balance_cents"]))
    return {
        "ok": True,
        "account_id": account["account_id"],
        "owner_username": account["owner_username"],
        "currency": account["currency"],
        "balance": f"{balance:.2f}",
        "balance_cents": int(account["balance_cents"]),
        "updated_at": account["updated_at"],
        "recent_transfers": _fetch_recent_transfers(conn, account_id),
    }


def summarize_playwright_junit(report_path: Path) -> dict[str, Any]:
    """Resume un reporte JUnit XML de Playwright/pytest.

    @param report_path: Ruta al archivo playwright-junit.xml.
    @returns: Resumen con totales de tests, fallos y errores.
    """
    # Reportes locales del workspace (artefacto propio); no es XML no confiable externo.
    root = ET.parse(report_path).getroot()  # noqa: S314
    suites = root.findall("testsuite") if root.tag == "testsuites" else [root]
    tests = sum(int(suite.attrib.get("tests", 0)) for suite in suites)
    failures = sum(int(suite.attrib.get("failures", 0)) for suite in suites)
    errors = sum(int(suite.attrib.get("errors", 0)) for suite in suites)
    skipped = sum(int(suite.attrib.get("skipped", 0)) for suite in suites)
    status = "passed" if failures == 0 and errors == 0 else "failed"
    return {
        "ok": True,
        "suite": "playwright",
        "status": status,
        "path": report_path.relative_to(WORKSPACE_ROOT).as_posix(),
        "summary": {
            "tests": tests,
            "failures": failures,
            "errors": errors,
            "skipped": skipped,
        },
    }


def summarize_json_report(suite: str, report_path: Path) -> dict[str, Any]:
    """Lee y resume un reporte JSON (locust o evals).

    @param suite: Nombre lógico de la suite (locust | evals).
    @param report_path: Ruta al archivo JSON.
    @returns: Diccionario con estado y payload resumido.
    """
    payload = json.loads(report_path.read_text(encoding="utf-8"))
    if suite == "locust":
        status = "passed" if payload.get("ok") is True else "failed"
        summary = {
            "ok": payload.get("ok"),
            "p95_ms": payload.get("p95_ms"),
            "error_rate_pct": payload.get("error_rate_pct"),
            "integrity_ok": payload.get("integrity_ok"),
            "violations": payload.get("violations", []),
        }
    else:
        status = str(payload.get("status", "unknown"))
        summary = payload.get("summary", payload)
    return {
        "ok": True,
        "suite": suite,
        "status": status,
        "path": report_path.relative_to(WORKSPACE_ROOT).as_posix(),
        "summary": summary,
    }


def missing_report_response(suite: str, report_path: Path) -> dict[str, Any]:
    """Construye una respuesta controlada cuando el reporte aún no existe.

    @param suite: Nombre lógico de la suite.
    @param report_path: Ruta esperada del artefacto.
    @returns: Diccionario con status=missing y mensaje accionable.
    """
    relative = report_path.relative_to(WORKSPACE_ROOT).as_posix()
    return {
        "ok": False,
        "suite": suite,
        "status": "missing",
        "path": relative,
        "message": (
            f"Reporte '{suite}' no generado aún. "
            f"Ejecuta la suite correspondiente para crear {relative}."
        ),
    }


@mcp.tool()
def run_ai_harness_gate(target_path: str) -> dict[str, Any]:
    """Ejecuta el AI Harness Gate sobre una ruta validada del workspace.

    @param target_path: Archivo o directorio dentro del repositorio.
    @returns: Resultado JSON del gate (status, summary, violations) o error.
    """
    try:
        resolved = resolve_workspace_path(target_path)
        if not resolved.exists():
            return {
                "ok": False,
                "error": f"Ruta objetivo no encontrada: {target_path}",
            }
        result = run_gate(resolved, run_smoke=True)
        return {"ok": True, **result}
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}


@mcp.tool()
def inspect_account_readonly(account_id: str) -> dict[str, Any]:
    """Consulta saldo y transferencias recientes en SQLite solo lectura.

    @param account_id: Identificador de cuenta (alfanumérico/guion).
    @returns: Snapshot de la cuenta o error de validación/consulta.
    """
    try:
        safe_id = validate_account_id(account_id)
        db_path = get_settings().db_path
        with open_readonly_sqlite(db_path) as conn:
            return fetch_account_snapshot(conn, safe_id)
    except (ValueError, FileNotFoundError, sqlite3.Error) as exc:
        return {"ok": False, "error": str(exc)}


@mcp.tool()
def get_latest_qa_report(
    suite: Literal["playwright", "locust", "evals"],
) -> dict[str, Any]:
    """Lee y resume el último reporte de la suite solicitada.

    @param suite: Suite de QA (playwright | locust | evals).
    @returns: Resumen del reporte o estado missing si aún no existe.
    """
    filename = REPORT_FILES[suite]
    report_path = WORKSPACE_ROOT / "reports" / filename
    if not report_path.is_file():
        return missing_report_response(suite, report_path)
    try:
        if suite == "playwright":
            return summarize_playwright_junit(report_path)
        return summarize_json_report(suite, report_path)
    except (OSError, ET.ParseError, json.JSONDecodeError, KeyError) as exc:
        return {
            "ok": False,
            "suite": suite,
            "status": "error",
            "path": report_path.relative_to(WORKSPACE_ROOT).as_posix(),
            "error": f"No se pudo leer el reporte: {exc}",
        }


@mcp.resource("qa://rules/agents", mime_type="text/markdown")
def agents_rules_resource() -> str:
    """Expone el contrato AGENTS.md como Resource de solo lectura.

    @returns: Contenido completo de AGENTS.md.
    @raises FileNotFoundError: Si AGENTS.md no está en el workspace.
    """
    agents_path = WORKSPACE_ROOT / "AGENTS.md"
    if not agents_path.is_file():
        raise FileNotFoundError("AGENTS.md no encontrado en el workspace")
    return agents_path.read_text(encoding="utf-8")


@mcp.resource("qa://config/slos", mime_type="application/json")
def slos_config_resource() -> str:
    """Expone los SLOs vigentes centralizados en tests/config.py.

    @returns: JSON con umbrales de latencia, error rate y accuracy de IA.
    """
    settings = get_test_settings()
    payload = {
        "slo_p95_latency_ms": settings.slo_p95_latency_ms,
        "slo_max_error_rate_pct": settings.slo_max_error_rate_pct,
        "slo_min_ai_accuracy": settings.slo_min_ai_accuracy,
        "slo_max_ai_latency_ms": settings.slo_max_ai_latency_ms,
    }
    return json.dumps(payload, indent=2, ensure_ascii=False)


def main() -> None:
    """Arranca el servidor MCP por transporte stdio.

    @returns: None.
    """
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
