"""Lógica financiera y transaccional de transferencias."""

from __future__ import annotations
import hashlib
import json
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from app.config import AppSettings, get_settings
from app.money import (
    calculate_transfer_fee,
    cents_to_decimal,
    decimal_to_cents,
    quantize_money,
    to_decimal,
)
from app.schemas import TransferRequest, TransferResponse


class TransferError(Exception):
    """Error de negocio de transferencias con código HTTP asociado."""

    def __init__(self, status_code: int, detail: str) -> None:
        """Inicializa el error de transferencia.

        @param status_code: Código HTTP a devolver.
        @param detail: Mensaje de error para el cliente.
        """
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


@dataclass(frozen=True)
class TransferResult:
    """Resultado de una operación de transferencia."""

    status_code: int
    body: TransferResponse


def _utc_now() -> str:
    """Retorna timestamp UTC ISO-8601.

    @returns: Cadena ISO-8601.
    """
    return datetime.now(UTC).isoformat()


def _canonical_request_hash(payload: TransferRequest) -> str:
    """Calcula el hash SHA-256 canónico del payload de transferencia.

    @param payload: Solicitud de transferencia.
    @returns: Hex digest SHA-256.
    """
    canonical = json.dumps(
        {
            "from_account": payload.from_account,
            "to_account": payload.to_account,
            "amount": payload.amount,
            "currency": payload.currency.upper(),
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _get_account(conn: sqlite3.Connection, account_id: str) -> sqlite3.Row | None:
    """Obtiene una cuenta por ID dentro de la transacción actual.

    @param conn: Conexión SQLite.
    @param account_id: Identificador de cuenta.
    @returns: Fila de cuenta o None.
    """
    return conn.execute(
        "SELECT * FROM accounts WHERE account_id = ?",
        (account_id,),
    ).fetchone()


def _validate_business_rules(
    payload: TransferRequest,
    owner_username: str,
    source: sqlite3.Row,
    destination: sqlite3.Row,
    settings: AppSettings,
) -> tuple[Decimal, Decimal, Decimal]:
    """Valida reglas de negocio y calcula monto, comisión y total.

    @param payload: Solicitud de transferencia.
    @param owner_username: Usuario autenticado.
    @param source: Cuenta origen.
    @param destination: Cuenta destino.
    @param settings: Configuración del SUT.
    @returns: Tupla (amount, fee, total_debited).
    @raises TransferError: Si alguna regla de negocio falla.
    """
    if payload.from_account == payload.to_account:
        raise TransferError(400, "no se permite transferir a la misma cuenta")
    if source["owner_username"] != owner_username:
        raise TransferError(403, "la cuenta origen no pertenece al usuario autenticado")

    currency = payload.currency.upper()
    if source["currency"] != currency or destination["currency"] != currency:
        raise TransferError(400, "las cuentas y el currency deben coincidir")

    amount = quantize_money(to_decimal(payload.amount))
    if amount < settings.transfer_min_amount or amount > settings.transfer_max_amount:
        min_amount = settings.transfer_min_amount
        max_amount = settings.transfer_max_amount
        raise TransferError(400, f"monto fuera de rango [{min_amount}, {max_amount}]")

    fee = calculate_transfer_fee(amount, settings.transfer_fee_rate)
    total = quantize_money(amount + fee)
    return amount, fee, total


def _replay_or_conflict(
    existing: sqlite3.Row,
    owner_username: str,
    request_hash: str,
) -> TransferResult:
    """Resuelve una clave de idempotencia existente.

    @param existing: Fila de idempotency_keys.
    @param owner_username: Usuario autenticado.
    @param request_hash: Hash del payload actual.
    @returns: Resultado original si coincide.
    @raises TransferError: Si el payload o el usuario difieren (409).
    """
    if existing["owner_username"] != owner_username or existing["request_hash"] != request_hash:
        raise TransferError(409, "Idempotency-Key en conflicto con otro payload o usuario")
    body = TransferResponse.model_validate_json(existing["response_body"])
    return TransferResult(status_code=int(existing["response_status"]), body=body)


def _persist_transfer(
    conn: sqlite3.Connection,
    *,
    owner_username: str,
    payload: TransferRequest,
    amount: Decimal,
    fee: Decimal,
    total: Decimal,
    request_hash: str,
    idempotency_key: str,
) -> TransferResult:
    """Debita, acredita e inserta el registro de transferencia.

    @param conn: Conexión dentro de BEGIN IMMEDIATE.
    @param owner_username: Usuario autenticado.
    @param payload: Solicitud original.
    @param amount: Monto cuantizado.
    @param fee: Comisión calculada.
    @param total: Total a debitar.
    @param request_hash: Hash canónico del payload.
    @param idempotency_key: Clave de idempotencia.
    @returns: Resultado 201 con el cuerpo de la transferencia.
    @raises TransferError: Si el saldo es insuficiente.
    """
    source = _get_account(conn, payload.from_account)
    if source is None:
        raise TransferError(404, "cuenta origen no encontrada")
    total_cents = decimal_to_cents(total)
    if source["balance_cents"] < total_cents:
        raise TransferError(409, "saldo insuficiente")

    now = _utc_now()
    transfer_id = str(uuid.uuid4())
    amount_txt = format(amount, "f")
    fee_txt = format(fee, "f")
    total_txt = format(total, "f")
    currency = payload.currency.upper()

    conn.execute(
        """
        UPDATE accounts
        SET balance_cents = balance_cents - ?, updated_at = ?
        WHERE account_id = ?
        """,
        (total_cents, now, payload.from_account),
    )
    conn.execute(
        """
        UPDATE accounts
        SET balance_cents = balance_cents + ?, updated_at = ?
        WHERE account_id = ?
        """,
        (decimal_to_cents(amount), now, payload.to_account),
    )
    conn.execute(
        """
        INSERT INTO transfers (
            transfer_id, idempotency_key, from_account, to_account,
            amount, fee, total_debited, currency, status, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            transfer_id,
            idempotency_key,
            payload.from_account,
            payload.to_account,
            amount_txt,
            fee_txt,
            total_txt,
            currency,
            "COMPLETED",
            now,
        ),
    )
    body = TransferResponse(
        transfer_id=transfer_id,
        from_account=payload.from_account,
        to_account=payload.to_account,
        amount=amount_txt,
        fee=fee_txt,
        total_debited=total_txt,
        currency=currency,
        status="COMPLETED",
        created_at=now,
    )
    conn.execute(
        """
        INSERT INTO idempotency_keys (
            key, owner_username, request_hash, response_status, response_body, created_at
        ) VALUES (?, ?, ?, ?, ?, ?)
        """,
        (idempotency_key, owner_username, request_hash, 201, body.model_dump_json(), now),
    )
    return TransferResult(status_code=201, body=body)


def execute_transfer(
    conn: sqlite3.Connection,
    *,
    owner_username: str,
    payload: TransferRequest,
    idempotency_key: str,
    settings: AppSettings | None = None,
) -> TransferResult:
    """Ejecuta una transferencia atómica con idempotencia y bloqueo IMMEDIATE.

    @param conn: Conexión SQLite compartida.
    @param owner_username: Usuario autenticado.
    @param payload: Solicitud de transferencia validada.
    @param idempotency_key: Clave UUID de idempotencia.
    @param settings: Configuración opcional del SUT.
    @returns: TransferResult con status HTTP y cuerpo.
    @raises TransferError: Ante errores de negocio o conflicto.
    """
    cfg = settings or get_settings()
    request_hash = _canonical_request_hash(payload)

    conn.execute("BEGIN IMMEDIATE")
    try:
        existing = conn.execute(
            "SELECT * FROM idempotency_keys WHERE key = ?",
            (idempotency_key,),
        ).fetchone()
        if existing is not None:
            result = _replay_or_conflict(existing, owner_username, request_hash)
            conn.commit()
            return result

        source = _get_account(conn, payload.from_account)
        destination = _get_account(conn, payload.to_account)
        if source is None or destination is None:
            raise TransferError(404, "una o ambas cuentas no existen")

        amount, fee, total = _validate_business_rules(
            payload, owner_username, source, destination, cfg
        )
        result = _persist_transfer(
            conn,
            owner_username=owner_username,
            payload=payload,
            amount=amount,
            fee=fee,
            total=total,
            request_hash=request_hash,
            idempotency_key=idempotency_key,
        )
        conn.commit()
        return result
    except TransferError:
        conn.rollback()
        raise
    except Exception:
        conn.rollback()
        raise


def get_account_balance_decimal(conn: sqlite3.Connection, account_id: str) -> Decimal:
    """Lee el saldo de una cuenta como Decimal.

    @param conn: Conexión SQLite.
    @param account_id: Identificador de cuenta.
    @returns: Saldo en Decimal a 2 decimales.
    @raises TransferError: Si la cuenta no existe.
    """
    row = _get_account(conn, account_id)
    if row is None:
        raise TransferError(404, "cuenta no encontrada")
    return cents_to_decimal(int(row["balance_cents"]))


def serialize_transfer_row(row: sqlite3.Row) -> dict[str, Any]:
    """Serializa una fila de transfers a dict.

    @param row: Fila SQLite de transfers.
    @returns: Diccionario con campos de transferencia.
    """
    return {
        "transfer_id": row["transfer_id"],
        "from_account": row["from_account"],
        "to_account": row["to_account"],
        "amount": row["amount"],
        "fee": row["fee"],
        "total_debited": row["total_debited"],
        "currency": row["currency"],
        "status": row["status"],
        "created_at": row["created_at"],
    }
