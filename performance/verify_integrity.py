"""Verificación financiera post-carga sobre SQLite.

Comprueba saldos no negativos, ausencia de débitos duplicados por
Idempotency-Key y el cuadre entre accounts y transfers. Sirve como
biblioteca del hook de Locust y como comando de línea.
"""

from __future__ import annotations
import json
import sqlite3
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.config import get_settings  # noqa: E402
from app.money import decimal_to_cents, quantize_money, to_decimal  # noqa: E402

REPORTS_DIR = REPO_ROOT / "reports"
INTEGRITY_REPORT_PATH = REPORTS_DIR / "locust-integrity.json"
OPENING_SNAPSHOT_PATH = REPORTS_DIR / "locust-opening.json"
SUMMARY_REPORT_PATH = REPORTS_DIR / "locust-summary.json"

_NEGATIVE_SQL = "SELECT COUNT(*) AS total FROM accounts WHERE balance_cents < 0"
_DUPLICATE_SQL = """
SELECT COUNT(*) AS total FROM (
    SELECT idempotency_key FROM transfers
    GROUP BY idempotency_key
    HAVING COUNT(*) > 1
)
"""
_TRANSFER_SQL = """
SELECT from_account, to_account, amount, fee, total_debited, created_at
FROM transfers
"""


def _now() -> str:
    """Marca de tiempo UTC en ISO-8601.

    @returns: Timestamp ISO-8601.
    """
    return datetime.now(UTC).isoformat()


def _display_path(path: Path) -> str:
    """Ruta relativa al repositorio cuando es posible.

    @param path: Ruta a mostrar.
    @returns: Ruta portable.
    """
    resolved = path.resolve()
    try:
        return resolved.relative_to(REPO_ROOT).as_posix()
    except ValueError:
        return str(resolved)


@contextmanager
def _open_readonly(db_path: Path) -> Iterator[sqlite3.Connection]:
    """Abre SQLite en modo solo lectura.

    @param db_path: Archivo SQLite existente.
    @yields: Conexión con row_factory y query_only.
    @raises FileNotFoundError: Si el archivo no existe.
    """
    if not db_path.is_file():
        raise FileNotFoundError(f"base de datos no encontrada: {db_path}")
    uri = f"file:{db_path.resolve().as_posix()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=5.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA query_only=ON;")
        yield conn
    finally:
        conn.close()


def _scalar(conn: sqlite3.Connection, sql: str) -> int:
    """Ejecuta una consulta de conteo parametrizable sin interpolar valores.

    @param conn: Conexión de solo lectura.
    @param sql: Sentencia SELECT de un entero.
    @returns: Primer valor de la fila, o 0.
    """
    row = conn.execute(sql).fetchone()
    return int(row[0]) if row is not None else 0


def _load_rows(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """Lee las transferencias persistidas.

    @param conn: Conexión de solo lectura.
    @returns: Filas de transfers.
    """
    return list(conn.execute(_TRANSFER_SQL).fetchall())


def _current_balances(conn: sqlite3.Connection) -> dict[str, int]:
    """Lee el saldo actual de cada cuenta en centavos.

    @param conn: Conexión de solo lectura.
    @returns: Mapa account_id -> balance_cents.
    """
    rows = conn.execute("SELECT account_id, balance_cents FROM accounts").fetchall()
    return {str(row["account_id"]): int(row["balance_cents"]) for row in rows}


def _row_is_inconsistent(row: sqlite3.Row) -> bool:
    """Indica si amount + fee no coincide con total_debited.

    @param row: Fila de transfers.
    @returns: True cuando el cuadre de la fila falla.
    """
    amount = to_decimal(str(row["amount"]))
    fee = to_decimal(str(row["fee"]))
    debited = to_decimal(str(row["total_debited"]))
    return quantize_money(amount + fee) != quantize_money(debited)


def _inconsistent_rows(rows: list[sqlite3.Row]) -> int:
    """Cuenta transferencias cuyo monto, comisión y débito no cuadran.

    @param rows: Filas de transfers.
    @returns: Cantidad de filas inconsistentes.
    """
    return sum(1 for row in rows if _row_is_inconsistent(row))


def _movement_maps(rows: list[sqlite3.Row]) -> tuple[dict[str, int], dict[str, int]]:
    """Acumula créditos (amount) y débitos (total_debited) en centavos.

    @param rows: Transferencias de la ventana auditada.
    @returns: Mapas (créditos, débitos) por account_id.
    """
    credits: dict[str, int] = {}
    debits: dict[str, int] = {}
    for row in rows:
        amount_cents = decimal_to_cents(to_decimal(str(row["amount"])))
        total_cents = decimal_to_cents(to_decimal(str(row["total_debited"])))
        dest = str(row["to_account"])
        source = str(row["from_account"])
        credits[dest] = credits.get(dest, 0) + amount_cents
        debits[source] = debits.get(source, 0) + total_cents
    return credits, debits


def _read_snapshot(require_snapshot: bool) -> tuple[str, dict[str, int] | None, str]:
    """Carga el snapshot de saldos tomado al iniciar la carga.

    @param require_snapshot: Exige el archivo de apertura.
    @returns: Marca de tiempo, saldos y estado (checked, skipped o missing).
    @raises ValueError: Si el archivo existe pero no es válido.
    """
    if not OPENING_SNAPSHOT_PATH.is_file():
        status = "missing" if require_snapshot else "skipped"
        return "", None, status
    try:
        payload = json.loads(OPENING_SNAPSHOT_PATH.read_text(encoding="utf-8"))
        captured_at = str(payload["captured_at"])
        balances = {str(key): int(value) for key, value in payload["balances_cents"].items()}
    except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"snapshot de apertura inválido: {exc}") from exc
    return captured_at, balances, "checked"


def _window(rows: list[sqlite3.Row], captured_at: str) -> list[sqlite3.Row]:
    """Filtra transferencias posteriores al snapshot.

    La comparación es lexicográfica: created_at y captured_at comparten
    el formato ISO-8601 de datetime.isoformat().

    @param rows: Todas las transferencias.
    @param captured_at: Marca de tiempo del snapshot.
    @returns: Filas de la ventana de carga.
    """
    return [row for row in rows if str(row["created_at"]) > captured_at]


def _mismatch_count(
    current: dict[str, int],
    opening: dict[str, int],
    credits: dict[str, int],
    debits: dict[str, int],
) -> int:
    """Cuenta cuentas cuyo saldo no explica los movimientos de la ventana.

    @param current: Saldos actuales en centavos.
    @param opening: Saldos al inicio de la ventana.
    @param credits: Centavos acreditados por cuenta.
    @param debits: Centavos debitados por cuenta.
    @returns: Número de cuentas descuadradas.
    """
    checked = set(opening) | set(credits) | set(debits)
    mismatches = 0
    for account_id in checked:
        expected = opening.get(account_id, 0)
        expected += credits.get(account_id, 0)
        expected -= debits.get(account_id, 0)
        if current.get(account_id) != expected:
            mismatches += 1
    return mismatches


def _anomalies(counts: dict[str, int], reconciliation: str) -> list[str]:
    """Construye los mensajes de anomalía a partir de los conteos.

    @param counts: Conteos negative, duplicates, inconsistent y mismatches.
    @param reconciliation: Estado del cuadre (checked, skipped o missing).
    @returns: Lista de anomalías. Vacía si la verificación pasa.
    """
    messages: list[str] = []
    if counts["negative"] > 0:
        messages.append(f"cuentas con balance_cents < 0: {counts['negative']}")
    if counts["duplicates"] > 0:
        messages.append(f"Idempotency-Key con débitos duplicados: {counts['duplicates']}")
    if counts["inconsistent"] > 0:
        detail = "transferencias con amount + fee distinto de total_debited"
        messages.append(f"{detail}: {counts['inconsistent']}")
    if reconciliation == "missing":
        messages.append("falta reports/locust-opening.json para el cuadre contable")
    if counts["mismatches"] > 0:
        detail = "cuentas no cuadran con las transferencias de la ventana"
        messages.append(f"{detail}: {counts['mismatches']}")
    return messages


def _report(
    db_path: Path,
    *,
    captured_at: str | None,
    reconciliation: str,
    counts: dict[str, int],
    anomalies: list[str],
    transfers_checked: int,
    transfers_in_window: int,
    accounts_checked: int,
) -> dict[str, Any]:
    """Arma el reporte JSON de integridad.

    @param db_path: Base auditada.
    @param counts: Conteos de anomalías.
    @param anomalies: Mensajes de fallo.
    @returns: Documento serializable.
    """
    return _report_body(
        db_path,
        captured_at=captured_at,
        reconciliation=reconciliation,
        counts=counts,
        anomalies=anomalies,
        transfers_checked=transfers_checked,
        transfers_in_window=transfers_in_window,
        accounts_checked=accounts_checked,
    )


def _report_body(
    db_path: Path,
    *,
    captured_at: str | None,
    reconciliation: str,
    counts: dict[str, int],
    anomalies: list[str],
    transfers_checked: int,
    transfers_in_window: int,
    accounts_checked: int,
) -> dict[str, Any]:
    """Cuerpo serializable del reporte de integridad."""
    return {
        "ok": not anomalies,
        "database_path": _display_path(db_path),
        "checked_at": _now(),
        "opening_captured_at": captured_at,
        "reconciliation": reconciliation,
        "negative_balance_accounts": counts["negative"],
        "duplicate_idempotency_keys": counts["duplicates"],
        "inconsistent_transfer_rows": counts["inconsistent"],
        "balance_mismatches": counts["mismatches"],
        "transfers_checked": transfers_checked,
        "transfers_in_window": transfers_in_window,
        "accounts_checked": accounts_checked,
        "anomalies": anomalies,
    }


def _failure_report(db_path: Path | None, exc: Exception) -> dict[str, Any]:
    """Reporte de fallo cuando la verificación no puede completarse.

    @param db_path: Ruta intentada, si se conoce.
    @param exc: Error capturado.
    @returns: Documento con ok en falso.
    """
    shown = db_path or get_settings().db_path
    return _report(
        shown,
        captured_at=None,
        reconciliation="error",
        counts={"negative": 0, "duplicates": 0, "inconsistent": 0, "mismatches": 0},
        anomalies=[f"{type(exc).__name__}: {exc}"],
        transfers_checked=0,
        transfers_in_window=0,
        accounts_checked=0,
    )


def _reconcile(
    rows: list[sqlite3.Row],
    current: dict[str, int],
    captured_at: str,
    opening: dict[str, int] | None,
) -> tuple[int, int]:
    """Calcula descuadres de saldo en la ventana posterior al snapshot.

    @param rows: Todas las transferencias.
    @param current: Saldos actuales.
    @param captured_at: Marca del snapshot.
    @param opening: Saldos de apertura. None omite el cuadre.
    @returns: Tupla (descuadres, transferencias en la ventana).
    """
    if opening is None:
        return 0, 0
    window = _window(rows, captured_at)
    credits, debits = _movement_maps(window)
    return _mismatch_count(current, opening, credits, debits), len(window)


def _verify(db_path: Path | None, require_snapshot: bool) -> dict[str, Any]:
    """Ejecuta las consultas de integridad sobre la base indicada.
    @param db_path: Ruta opcional. Usa la configuración si es None.
    @param require_snapshot: Exige el snapshot de apertura.
    @returns: Reporte de integridad todavía no persistido.
    """
    path = (db_path or get_settings().db_path).resolve()
    captured_at, opening, reconciliation = _read_snapshot(require_snapshot)
    with _open_readonly(path) as conn:
        negative = _scalar(conn, _NEGATIVE_SQL)
        duplicates = _scalar(conn, _DUPLICATE_SQL)
        rows = _load_rows(conn)
        current = _current_balances(conn)
    mismatches, window = _reconcile(rows, current, captured_at, opening)
    counts = {
        "negative": negative,
        "duplicates": duplicates,
        "inconsistent": _inconsistent_rows(rows),
        "mismatches": mismatches,
    }
    return _report(
        path,
        captured_at=captured_at or None,
        reconciliation=reconciliation,
        counts=counts,
        anomalies=_anomalies(counts, reconciliation),
        transfers_checked=len(rows),
        transfers_in_window=window,
        accounts_checked=len(opening or {}),
    )


def _write_report(report: dict[str, Any]) -> None:
    """Persiste el reporte de integridad en reports/.

    @param report: Documento serializable.
    """
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    INTEGRITY_REPORT_PATH.write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def verify_integrity(
    db_path: Path | None = None,
    *,
    require_snapshot: bool = False,
) -> dict[str, Any]:
    """Verifica la integridad financiera y escribe el reporte JSON.

    @param db_path: Ruta SQLite. Por defecto la de configuración.
    @param require_snapshot: Si es True, el cuadre exige el snapshot de apertura.
    @returns: Reporte con la clave ok. También queda en reports/locust-integrity.json.
    """
    try:
        report = _verify(db_path, require_snapshot)
    except Exception as exc:
        report = _failure_report(db_path, exc)
    _write_report(report)
    return report


def main() -> int:
    """Punto de entrada de línea de comandos.

    @returns: 0 si no hay anomalías; 1 en caso contrario.
    """
    report = verify_integrity(require_snapshot=OPENING_SNAPSHOT_PATH.is_file())
    sys.stdout.write(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
