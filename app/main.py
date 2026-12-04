"""Aplicación FastAPI del Portal de Transferencias Inmediatas."""

from __future__ import annotations
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated
import jwt
from fastapi import Depends, FastAPI, Header, HTTPException, Response, status
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles
from app.auth import create_access_token, decode_access_token, verify_password
from app.classifier import classify_transfer
from app.config import get_settings
from app.database import connect, initialize_database
from app.money import cents_to_decimal
from app.schemas import (
    AccountDetail,
    AccountSummary,
    ClassifyTransferRequest,
    ClassifyTransferResponse,
    LoginRequest,
    LoginResponse,
    TransferRequest,
    TransferResponse,
    TransferSummary,
)
from app.services import TransferError, execute_transfer

STATIC_DIR = Path(__file__).resolve().parent / "static"


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Inicializa la base de datos al arrancar el SUT.

    @param _app: Instancia FastAPI (no usada directamente).
    """
    initialize_database()
    yield


app = FastAPI(
    title="sdet-challenge Transfer Portal",
    description=(
        "Mini-SUT de transferencias inmediatas con clasificador IA determinístico. "
        "POST /api/v1/ai/classify-transfer es público (autenticación opcional). "
        "En Authorize pega solo access_token, sin el prefijo Bearer."
    ),
    version="0.1.0",
    lifespan=lifespan,
    telemetry={"tracing": False, "metrics": False, "logs": False},
)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

_bearer_auth = HTTPBearer(
    auto_error=False,
    scheme_name="BearerAuth",
    bearerFormat="JWT",
    description="Pega solo access_token, sin el prefijo Bearer.",
)


def _unauthorized() -> HTTPException:
    """401 uniforme cuando el Bearer falta o el JWT no valida."""
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="token inválido o ausente",
        headers={"WWW-Authenticate": "Bearer"},
    )


def _username_from_token(token: str) -> str:
    """Devuelve el claim sub de un JWT Bearer ya separado del esquema."""
    try:
        payload = decode_access_token(token)
    except jwt.PyJWTError as exc:
        raise _unauthorized() from exc
    username = payload.get("sub")
    if not isinstance(username, str) or not username:
        raise _unauthorized()
    return username


def get_current_username(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer_auth)],
) -> str:
    """Exige el esquema Bearer de OpenAPI y devuelve el usuario del JWT."""
    if credentials is None or not credentials.credentials.strip():
        raise _unauthorized()
    return _username_from_token(credentials.credentials.strip())


def _validate_idempotency_key(idempotency_key: str | None) -> str:
    """Valida que Idempotency-Key sea un UUID no vacío.

    @param idempotency_key: Valor del header Idempotency-Key.
    @returns: Clave validada.
    @raises HTTPException: 400 si falta o el formato es inválido.
    """
    if not idempotency_key or not idempotency_key.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="header Idempotency-Key requerido",
        )
    try:
        return str(uuid.UUID(idempotency_key.strip()))
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Idempotency-Key debe ser un UUID válido",
        ) from exc


def _recent_transfers(account_id: str, limit: int = 10) -> list[TransferSummary]:
    """Consulta las transferencias recientes de una cuenta.

    @param account_id: Identificador de cuenta.
    @param limit: Máximo de filas a retornar.
    @returns: Lista de TransferSummary.
    """
    with connect() as conn:
        rows = conn.execute(
            """
            SELECT *
            FROM transfers
            WHERE from_account = ? OR to_account = ?
            ORDER BY created_at DESC
            LIMIT ?
            """,
            (account_id, account_id, limit),
        ).fetchall()
    return [TransferSummary(**dict(row)) for row in rows]


@app.get("/health", tags=["ops"])
def health() -> dict[str, str]:
    """Verifica conectividad con la base de datos.

    @returns: Estado del servicio y de la BD.
    """
    with connect() as conn:
        conn.execute("SELECT 1").fetchone()
    return {"status": "ok", "database": "connected"}


@app.post(
    "/api/v1/auth/login",
    response_model=LoginResponse,
    tags=["auth"],
    summary="Iniciar sesión",
    description="Devuelve access_token. En Authorize pega solo ese valor, sin el prefijo Bearer.",
)
def login(body: LoginRequest) -> LoginResponse:
    """Autentica un usuario y emite un JWT.

    @param body: Credenciales de acceso.
    @returns: Token Bearer y username.
    @raises HTTPException: 401 si las credenciales son inválidas.
    """
    with connect() as conn:
        row = conn.execute(
            "SELECT username, password_hash FROM users WHERE username = ?",
            (body.username,),
        ).fetchone()
    if row is None or not verify_password(body.password, row["password_hash"]):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="credenciales inválidas",
        )
    token = create_access_token(row["username"])
    return LoginResponse(access_token=token, username=row["username"])


@app.get("/api/v1/accounts", response_model=list[AccountSummary], tags=["accounts"])
def list_accounts(
    username: Annotated[str, Depends(get_current_username)],
) -> list[AccountSummary]:
    """Lista las cuentas del usuario autenticado.

    @param username: Usuario autenticado.
    @returns: Lista de cuentas propias.
    """
    with connect() as conn:
        rows = conn.execute(
            """
            SELECT account_id, owner_username, currency, balance_cents
            FROM accounts
            WHERE owner_username = ?
            ORDER BY account_id
            """,
            (username,),
        ).fetchall()
    return [
        AccountSummary(
            account_id=row["account_id"],
            owner_username=row["owner_username"],
            currency=row["currency"],
            balance=format(cents_to_decimal(int(row["balance_cents"])), "f"),
        )
        for row in rows
    ]


@app.get(
    "/api/v1/accounts/{account_id}",
    response_model=AccountDetail,
    tags=["accounts"],
)
def get_account(
    account_id: str,
    username: Annotated[str, Depends(get_current_username)],
) -> AccountDetail:
    """Obtiene el detalle de una cuenta y su historial reciente.

    @param account_id: Identificador de cuenta.
    @param username: Usuario autenticado.
    @returns: Detalle de cuenta con transferencias recientes.
    @raises HTTPException: 404/403 según exista o pertenezca al usuario.
    """
    with connect() as conn:
        row = conn.execute(
            """
            SELECT account_id, owner_username, currency, balance_cents
            FROM accounts
            WHERE account_id = ?
            """,
            (account_id,),
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="cuenta no encontrada")
    if row["owner_username"] != username:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="la cuenta no pertenece al usuario autenticado",
        )
    return AccountDetail(
        account_id=row["account_id"],
        owner_username=row["owner_username"],
        currency=row["currency"],
        balance=format(cents_to_decimal(int(row["balance_cents"])), "f"),
        recent_transfers=_recent_transfers(account_id),
    )


@app.post(
    "/api/v1/transfers",
    response_model=TransferResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["transfers"],
)
def create_transfer(
    body: TransferRequest,
    response: Response,
    username: Annotated[str, Depends(get_current_username)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> TransferResponse:
    """Crea una transferencia atómica con idempotencia estricta.

    @param body: Datos de la transferencia.
    @param response: Objeto Response para ajustar el status HTTP.
    @param username: Usuario autenticado.
    @param idempotency_key: Clave UUID de idempotencia.
    @returns: Transferencia creada o respuesta original reutilizada.
    @raises HTTPException: 400/401/403/404/409 según la regla de negocio.
    """
    key = _validate_idempotency_key(idempotency_key)
    with connect() as conn:
        try:
            result = execute_transfer(
                conn,
                owner_username=username,
                payload=body,
                idempotency_key=key,
                settings=get_settings(),
            )
        except TransferError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    response.status_code = result.status_code
    return result.body


@app.post(
    "/api/v1/ai/classify-transfer",
    response_model=ClassifyTransferResponse,
    tags=["ai"],
    summary="Clasificar transferencia (público)",
    description=(
        "Endpoint público con autenticación opcional. "
        "No requiere header Authorization. Motor determinístico basado en reglas."
    ),
)
def classify_transfer_endpoint(body: ClassifyTransferRequest) -> ClassifyTransferResponse:
    """Clasifica una transferencia por descripción y monto.

    @param body: Descripción y monto a clasificar.
    @returns: Categoría, riesgo, confianza y motivo.
    """
    return classify_transfer(body.description, body.amount)


@app.get("/", include_in_schema=False)
def root() -> RedirectResponse:
    """Redirige la raíz hacia la pantalla de login.

    @returns: Redirección HTTP a /login.
    """
    return RedirectResponse(url="/login")


@app.get("/login", include_in_schema=False)
def login_page() -> FileResponse:
    """Sirve la página HTML de login.

    @returns: Archivo login.html.
    """
    return FileResponse(STATIC_DIR / "login.html")


@app.get("/transfers", include_in_schema=False)
def transfers_page() -> FileResponse:
    """Sirve la página HTML de transferencias.

    @returns: Archivo transfers.html.
    """
    return FileResponse(STATIC_DIR / "transfers.html")
