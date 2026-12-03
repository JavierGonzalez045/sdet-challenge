"""Autenticación: hashing PBKDF2-HMAC-SHA256 y tokens JWT HS256."""

from __future__ import annotations
import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any
import jwt
from app.config import AppSettings, get_settings

_PBKDF2_ITERATIONS = 120_000
_SALT_BYTES = 16
_HASH_NAME = "sha256"


def hash_password(password: str) -> str:
    """Genera un hash seguro PBKDF2-HMAC-SHA256 de la contraseña.

    @param password: Contraseña en texto plano.
    @returns: Cadena 'salt_hex$hash_hex' lista para persistir.
    """
    salt = secrets.token_bytes(_SALT_BYTES)
    digest = hashlib.pbkdf2_hmac(_HASH_NAME, password.encode("utf-8"), salt, _PBKDF2_ITERATIONS)
    return f"{salt.hex()}${digest.hex()}"


def verify_password(password: str, password_hash: str) -> bool:
    """Verifica una contraseña contra un hash almacenado.

    @param password: Contraseña en texto plano.
    @param password_hash: Hash en formato 'salt_hex$hash_hex'.
    @returns: True si la contraseña coincide; False en caso contrario.
    """
    try:
        salt_hex, digest_hex = password_hash.split("$", maxsplit=1)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(digest_hex)
    except (ValueError, AttributeError):
        return False
    candidate = hashlib.pbkdf2_hmac(
        _HASH_NAME, password.encode("utf-8"), salt, _PBKDF2_ITERATIONS
    )
    return hmac.compare_digest(candidate, expected)


def create_access_token(
    username: str,
    settings: AppSettings | None = None,
) -> str:
    """Emite un JWT HS256 con expiración configurable.

    @param username: Usuario autenticado (claim 'sub').
    @param settings: Configuración opcional; usa get_settings() por defecto.
    @returns: Token JWT firmado.
    """
    cfg = settings or get_settings()
    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "sub": username,
        "iat": now,
        "exp": now + timedelta(minutes=cfg.jwt_expiration_minutes),
    }
    return jwt.encode(payload, cfg.jwt_secret_key, algorithm=cfg.jwt_algorithm)


def decode_access_token(
    token: str,
    settings: AppSettings | None = None,
) -> dict[str, Any]:
    """Valida y decodifica un JWT HS256.

    @param token: Token JWT sin prefijo Bearer.
    @param settings: Configuración opcional; usa get_settings() por defecto.
    @returns: Payload decodificado del token.
    @raises jwt.PyJWTError: Si el token está expirado, manipulado o es inválido.
    """
    cfg = settings or get_settings()
    return jwt.decode(token, cfg.jwt_secret_key, algorithms=[cfg.jwt_algorithm])


def extract_bearer_token(authorization: str | None) -> str:
    """Extrae el token JWT del header Authorization.

    @param authorization: Valor del header (ej. 'Bearer <token>').
    @returns: Token JWT sin el prefijo Bearer.
    @raises ValueError: Si el header falta, está vacío o no usa el esquema Bearer.
    """
    if not authorization or not authorization.strip():
        raise ValueError("header Authorization ausente")
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise ValueError("se requiere el esquema Bearer")
    return token.strip()
