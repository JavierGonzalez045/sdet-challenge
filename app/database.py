"""Conexión SQLite WAL, migración idempotente de tablas y seed inicial."""

from __future__ import annotations
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from app.auth import hash_password
from app.config import AppSettings, get_settings
from app.money import decimal_to_cents
from app.money import to_decimal as money_to_decimal

# Seed alineado con el ejemplo oficial: DO-1001 -> DO-2002 en DOP
_SEED_USERS: tuple[tuple[str, str], ...] = (
    ("alice", "password123"),
    ("bob", "password123"),
)
_SEED_ACCOUNTS: tuple[tuple[str, str, str, str], ...] = (
    ("DO-1001", "alice", "DOP", "10000.00"),
    ("DO-1002", "alice", "USD", "5000.00"),
    ("DO-2001", "bob", "USD", "5000.00"),
    ("DO-2002", "bob", "DOP", "8000.00"),
)

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    username TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS accounts (
    account_id TEXT PRIMARY KEY,
    owner_username TEXT NOT NULL,
    currency TEXT NOT NULL,
    balance_cents INTEGER NOT NULL CHECK (balance_cents >= 0),
    updated_at TEXT NOT NULL,
    FOREIGN KEY (owner_username) REFERENCES users(username)
);

CREATE TABLE IF NOT EXISTS transfers (
    transfer_id TEXT PRIMARY KEY,
    idempotency_key TEXT UNIQUE NOT NULL,
    from_account TEXT NOT NULL,
    to_account TEXT NOT NULL,
    amount TEXT NOT NULL,
    fee TEXT NOT NULL,
    total_debited TEXT NOT NULL,
    currency TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (from_account) REFERENCES accounts(account_id),
    FOREIGN KEY (to_account) REFERENCES accounts(account_id)
);

CREATE TABLE IF NOT EXISTS idempotency_keys (
    key TEXT PRIMARY KEY,
    owner_username TEXT NOT NULL,
    request_hash TEXT NOT NULL,
    response_status INTEGER NOT NULL,
    response_body TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""


def _utc_now() -> str:
    """Retorna la marca de tiempo UTC en ISO-8601.

    @returns: Cadena ISO-8601 con zona UTC.
    """
    return datetime.now(UTC).isoformat()


def ensure_database_dir(db_path: Path) -> None:
    """Crea el directorio padre de la base de datos si no existe.

    @param db_path: Ruta absoluta al archivo SQLite.
    """
    db_path.parent.mkdir(parents=True, exist_ok=True)


class _ClosingConnection(sqlite3.Connection):
    """Cierra el archivo al salir de `with`.

    El context manager de sqlite3 solo hace commit o rollback. Sin este cierre,
    cada request deja el descriptor abierto y la carga de 50 usuarios termina en
    `OSError: Too many open files` (HTTP 500).
    """

    def __exit__(self, exc_type: object, exc: object, tb: object) -> bool | None:
        """Confirma o revierte la transacción y cierra la conexión."""
        try:
            return super().__exit__(exc_type, exc, tb)
        finally:
            self.close()


def connect(db_path: Path | None = None, settings: AppSettings | None = None) -> sqlite3.Connection:
    """Abre una conexión SQLite con WAL, busy_timeout y foreign_keys.

    @param db_path: Ruta opcional al archivo SQLite.
    @param settings: Configuración opcional del SUT.
    @returns: Conexión SQLite configurada (row_factory = Row).
    """
    cfg = settings or get_settings()
    path = db_path or cfg.db_path
    ensure_database_dir(path)
    conn = sqlite3.connect(
        path,
        timeout=5.0,
        check_same_thread=False,
        factory=_ClosingConnection,
    )
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=5000;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


@contextmanager
def get_connection(
    db_path: Path | None = None,
    settings: AppSettings | None = None,
) -> Iterator[sqlite3.Connection]:
    """Context manager que cierra la conexión al salir.

    @param db_path: Ruta opcional al archivo SQLite.
    @param settings: Configuración opcional del SUT.
    @yields: Conexión SQLite lista para usar.
    """
    conn = connect(db_path=db_path, settings=settings)
    try:
        yield conn
    finally:
        conn.close()


def create_schema(conn: sqlite3.Connection) -> None:
    """Crea las tablas del SUT de forma idempotente.

    @param conn: Conexión SQLite activa.
    """
    conn.executescript(_SCHEMA_SQL)
    conn.commit()


def seed_database(conn: sqlite3.Connection) -> None:
    """Inserta usuarios y cuentas de demostración si aún no existen.

    @param conn: Conexión SQLite activa.
    """
    now = _utc_now()
    for username, password in _SEED_USERS:
        conn.execute(
            """
            INSERT OR IGNORE INTO users (id, username, password_hash, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (username, username, hash_password(password), now),
        )
    for account_id, owner, currency, balance in _SEED_ACCOUNTS:
        conn.execute(
            """
            INSERT OR IGNORE INTO accounts
                (account_id, owner_username, currency, balance_cents, updated_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                account_id,
                owner,
                currency,
                decimal_to_cents(money_to_decimal(balance)),
                now,
            ),
        )
    conn.commit()


def initialize_database(
    db_path: Path | None = None,
    settings: AppSettings | None = None,
) -> Path:
    """Inicializa la base de datos desde cero (schema + seed).

    @param db_path: Ruta opcional al archivo SQLite.
    @param settings: Configuración opcional del SUT.
    @returns: Path absoluto de la base de datos inicializada.
    """
    cfg = settings or get_settings()
    path = db_path or cfg.db_path
    with get_connection(db_path=path, settings=cfg) as conn:
        create_schema(conn)
        seed_database(conn)
    return path
