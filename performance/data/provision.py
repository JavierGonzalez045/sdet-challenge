"""Aprovisionamiento de cuentas con saldo suficiente para la prueba de carga."""

from __future__ import annotations
import json
import logging
import re
import secrets
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from app.auth import create_access_token, hash_password
from app.database import connect, initialize_database
from app.money import calculate_transfer_fee, decimal_to_cents, quantize_money, to_decimal
from performance.verify_integrity import OPENING_SNAPSHOT_PATH, REPORTS_DIR
from tests.config import TestSettings, get_test_settings

logger = logging.getLogger(__name__)

_USER_PREFIX = "load"
_SOURCE_PREFIX = "LD-SRC"
_DEST_PREFIX = "LD-DST"
_SAFETY = Decimal(2)
_SPAWN_MARGIN_SECONDS = 5
_DURATION_PARTS = re.compile(r"(\d+)([hms])")


@dataclass(frozen=True)
class LoadIdentity:
    """Cuenta de carga asignable a un usuario virtual."""

    username: str
    token: str
    source_account_id: str
    destination_account_id: str
    currency: str
    amount: str


def parse_duration_seconds(value: str) -> int:
    """Convierte una duración de Locust (60s, 5m, 1h, 1h30m) a segundos.

    @param value: Texto de duración.
    @returns: Segundos totales.
    @raises ValueError: Si el formato no es válido o la duración es cero.
    """
    text = value.strip().lower()
    if text.isdigit():
        seconds = int(text)
    else:
        matches = _DURATION_PARTS.findall(text)
        remainder = _DURATION_PARTS.sub("", text)
        if not matches or remainder:
            raise ValueError(f"duración de carga inválida: {value}")
        factors = {"h": 3600, "m": 60, "s": 1}
        seconds = sum(int(number) * factors[unit] for number, unit in matches)
    if seconds <= 0:
        raise ValueError(f"duración de carga inválida: {value}")
    return seconds


def _amount_text(settings: TestSettings) -> str:
    """Valida y formatea el monto de transferencia de la carga.

    @param settings: Configuración de pruebas.
    @returns: Monto cuantizado a 2 decimales.
    @raises ValueError: Si el monto cae fuera del rango del SUT.
    """
    amount = quantize_money(to_decimal(settings.load_transfer_amount))
    if amount < settings.transfer_min_amount or amount > settings.transfer_max_amount:
        raise ValueError("LOAD_TRANSFER_AMOUNT está fuera del rango de transferencia configurado")
    return format(amount, "f")


def _validate_profile(settings: TestSettings) -> None:
    """Rechaza un perfil de espera incoherente.

    @param settings: Configuración de pruebas.
    @raises ValueError: Si la espera mínima supera a la máxima.
    """
    if settings.load_wait_min_seconds > settings.load_wait_max_seconds:
        raise ValueError("LOAD_WAIT_MIN_SECONDS no puede ser mayor que LOAD_WAIT_MAX_SECONDS")


def required_source_cents(settings: TestSettings, amount_text: str) -> int:
    """Calcula el saldo de origen necesario para no agotar fondos.

    @param settings: Configuración de pruebas.
    @param amount_text: Monto ya validado.
    @returns: Saldo de origen en centavos, con margen de seguridad.
    """
    amount = to_decimal(amount_text)
    fee = calculate_transfer_fee(amount, settings.transfer_fee_rate)
    seconds = parse_duration_seconds(settings.locust_run_time) + _SPAWN_MARGIN_SECONDS
    worst = Decimal(seconds)
    total = quantize_money((amount + fee) * worst * _SAFETY)
    return decimal_to_cents(total)


def _slot(index: int) -> str:
    """Formatea el índice estable de una identidad de carga.

    @param index: Posición en el pool.
    @returns: Índice de cuatro dígitos.
    """
    return f"{index:04d}"


def _username(index: int) -> str:
    """Nombre de usuario estable del pool.

    @param index: Posición en el pool.
    @returns: Username load-NNNN.
    """
    return f"{_USER_PREFIX}-{_slot(index)}"


def _user_exists(conn: sqlite3.Connection, username: str) -> bool:
    """Indica si el usuario ya está sembrado.

    @param conn: Conexión SQLite.
    @param username: Username a buscar.
    @returns: True si existe.
    """
    row = conn.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone()
    return row is not None


def _password_hashes(usernames: list[str]) -> dict[str, str]:
    """Genera hashes solo para usuarios de carga que todavía no existen.

    @param usernames: Usernames del pool.
    @returns: Mapa username -> hash PBKDF2.
    """
    hashes: dict[str, str] = {}
    with connect() as conn:
        pending = [name for name in usernames if not _user_exists(conn, name)]
    for username in pending:
        hashes[username] = hash_password(secrets.token_urlsafe(18))
    return hashes


def _insert_user(conn: sqlite3.Connection, username: str, password_hash: str, now: str) -> None:
    """Inserta un usuario de carga si aún no existe.

    @param conn: Conexión dentro de la transacción de aprovisionamiento.
    @param username: Username estable.
    @param password_hash: Hash PBKDF2 ya calculado.
    @param now: Marca de tiempo UTC.
    """
    conn.execute(
        """
        INSERT OR IGNORE INTO users (id, username, password_hash, created_at)
        VALUES (?, ?, ?, ?)
        """,
        (str(uuid.uuid4()), username, password_hash, now),
    )


def _upsert_account(
    conn: sqlite3.Connection,
    account_id: str,
    owner: str,
    currency: str,
    cents: int,
    now: str,
) -> None:
    """Crea o reponen el saldo de una cuenta de carga.

    @param conn: Conexión dentro de la transacción.
    @param account_id: Identificador estable.
    @param owner: Username dueño.
    @param currency: Moneda ISO de 3 letras.
    @param cents: Saldo objetivo en centavos.
    @param now: Marca de tiempo UTC.
    """
    conn.execute(
        """
        INSERT INTO accounts (
            account_id, owner_username, currency, balance_cents, updated_at
        ) VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(account_id) DO UPDATE SET
            balance_cents = excluded.balance_cents,
            currency = excluded.currency,
            updated_at = excluded.updated_at
        """,
        (account_id, owner, currency, cents, now),
    )


def _read_balances(conn: sqlite3.Connection) -> dict[str, int]:
    """Lee todos los saldos mientras la transacción de escritura sigue abierta.

    @param conn: Conexión con el lock de escritura.
    @returns: Mapa account_id -> balance_cents.
    """
    rows = conn.execute("SELECT account_id, balance_cents FROM accounts").fetchall()
    return {str(row["account_id"]): int(row["balance_cents"]) for row in rows}


def write_opening_snapshot(captured_at: str, balances_cents: dict[str, int]) -> None:
    """Persiste los saldos de apertura para el cuadre posterior.

    @param captured_at: Marca ISO-8601 tomada dentro del lock.
    @param balances_cents: Saldos en centavos.
    """
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    payload = {"captured_at": captured_at, "balances_cents": balances_cents}
    OPENING_SNAPSHOT_PATH.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def _apply_pool(
    conn: sqlite3.Connection,
    *,
    pool_size: int,
    hashes: dict[str, str],
    currency: str,
    source_cents: int,
    now: str,
) -> None:
    """Inserta usuarios y repone saldos del pool.

    @param conn: Conexión en BEGIN IMMEDIATE.
    @param pool_size: Cantidad de pares.
    @param hashes: Hashes de usuarios nuevos.
    @param currency: Moneda de las cuentas.
    @param source_cents: Saldo de cada cuenta origen.
    @param now: Marca de tiempo de la escritura.
    """
    for index in range(pool_size):
        username = _username(index)
        slot = _slot(index)
        if username in hashes:
            _insert_user(conn, username, hashes[username], now)
        _upsert_account(conn, f"{_SOURCE_PREFIX}-{slot}", username, currency, source_cents, now)
        _upsert_account(conn, f"{_DEST_PREFIX}-{slot}", username, currency, 0, now)


def _identities(pool_size: int, currency: str, amount: str) -> list[LoadIdentity]:
    """Emite un JWT por usuario de carga ya persistido.

    @param pool_size: Cantidad de pares.
    @param currency: Moneda del perfil.
    @param amount: Monto de transferencia.
    @returns: Identidades listas para Locust.
    """
    identities: list[LoadIdentity] = []
    for index in range(pool_size):
        username = _username(index)
        identities.append(
            LoadIdentity(
                username=username,
                token=create_access_token(username),
                source_account_id=f"{_SOURCE_PREFIX}-{_slot(index)}",
                destination_account_id=f"{_DEST_PREFIX}-{_slot(index)}",
                currency=currency,
                amount=amount,
            )
        )
    return identities


def _commit_pool(
    pool_size: int,
    hashes: dict[str, str],
    currency: str,
    source_cents: int,
) -> tuple[str, dict[str, int]]:
    """Persiste el pool bajo un lock de escritura y lee los saldos finales.

    @param pool_size: Cantidad de pares.
    @param hashes: Hashes de usuarios nuevos.
    @param currency: Moneda de las cuentas.
    @param source_cents: Saldo de cada origen.
    @returns: Marca de tiempo y saldos en centavos.
    """
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        now = datetime.now(UTC).isoformat()
        _apply_pool(
            conn,
            pool_size=pool_size,
            hashes=hashes,
            currency=currency,
            source_cents=source_cents,
            now=now,
        )
        balances = _read_balances(conn)
        conn.commit()
    return now, balances


def provision_pool(pool_size: int) -> tuple[list[LoadIdentity], str, dict[str, int]]:
    """Crea el pool de carga y devuelve identidades más el snapshot de saldos.

    @param pool_size: Usuarios virtuales a cubrir, uno por par de cuentas.
    @returns: Identidades, marca de tiempo y saldos en centavos.
    @raises ValueError: Si el pool, el monto o la duración son inválidos.
    """
    if pool_size < 1:
        raise ValueError("el tamaño del pool de carga debe ser >= 1")
    settings = get_test_settings()
    _validate_profile(settings)
    amount = _amount_text(settings)
    currency = settings.load_currency.upper()
    source_cents = required_source_cents(settings, amount)
    initialize_database()
    hashes = _password_hashes([_username(index) for index in range(pool_size)])
    now, balances = _commit_pool(pool_size, hashes, currency, source_cents)
    logger.info("pool de carga listo: %s pares, saldo origen=%s centavos", pool_size, source_cents)
    return _identities(pool_size, currency, amount), now, balances
