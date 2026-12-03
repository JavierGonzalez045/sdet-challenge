"""Tareas HTTP de usuarios virtuales desacopladas del entrypoint de Locust."""

from __future__ import annotations
import threading
import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any
from locust import HttpUser
from performance.data.provision import LoadIdentity
from performance.profiles.workloads import WorkloadProfile
from tests.config import get_test_settings

if TYPE_CHECKING:
    from collections.abc import Callable

_MAX_REPLAYS = 5
_CLASSIFY_DESCRIPTIONS = (
    "Pago de servicio eléctrico residencial",
    "Nómina quincenal de empleados",
    "Transferencia a familiar",
    "Pago a comercio local",
)
_LOCK = threading.Lock()


@dataclass
class RunState:
    """Estado compartido de identidades y errores 4xx informativos."""

    pool: list[LoadIdentity]
    cursor: int = 0
    start_error: str | None = None
    client_errors: int = 0


@dataclass(frozen=True)
class ReplayRecord:
    """Transferencia reciente reutilizable para pruebas de idempotencia."""

    key: str
    body: dict[str, str]


STATE = RunState(pool=[])


def take_identity() -> LoadIdentity:
    """Asigna de forma cíclica una identidad aprovisionada al usuario virtual."""
    if not STATE.pool:
        raise RuntimeError(STATE.start_error or "el pool de cuentas de carga está vacío")
    with _LOCK:
        identity = STATE.pool[STATE.cursor % len(STATE.pool)]
        STATE.cursor += 1
        return identity


def settle_response(response: Any) -> None:
    """Evalúa la respuesta HTTP separando errores 5xx/timeouts de 4xx esperados."""
    error = getattr(response, "error", None)
    status_code = int(getattr(response, "status_code", 0))
    if error is not None or status_code == 0 or status_code >= 500:
        response.failure(str(error or f"HTTP {status_code}"))
        return
    if status_code >= 400:
        with _LOCK:
            STATE.client_errors += 1
    response.success()


def send_named(
    user: HttpUser,
    method: str,
    url: str,
    *,
    name: str,
    headers: dict[str, str] | None = None,
    body: dict[str, str] | None = None,
) -> int:
    """Ejecuta una petición HTTP agrupada y aplica la validación de SLO."""
    timeout = get_test_settings().load_request_timeout_seconds
    kwargs: dict[str, Any] = {"name": name, "catch_response": True, "timeout": timeout}
    if headers is not None:
        kwargs["headers"] = headers
    if body is not None:
        kwargs["json"] = body
    with user.client.request(method, url, **kwargs) as response:
        settle_response(response)
        return int(response.status_code)


def auth_headers(identity: LoadIdentity) -> dict[str, str]:
    """Construye la cabecera Bearer del usuario de carga."""
    return {"Authorization": f"Bearer {identity.token}"}


def transfer_payload(identity: LoadIdentity) -> dict[str, str]:
    """Construye el payload JSON de transferencia entre cuentas del usuario."""
    return {
        "from_account": identity.source_account_id,
        "to_account": identity.destination_account_id,
        "amount": identity.amount,
        "currency": identity.currency,
    }


def consult_account(user: Any) -> None:
    """Consulta el saldo e historial reciente de la cuenta origen."""
    account_id = user.identity.source_account_id
    send_named(
        user,
        "GET",
        f"/api/v1/accounts/{account_id}",
        name="GET /api/v1/accounts/{account_id}",
        headers=auth_headers(user.identity),
    )


def transfer_unique(user: Any) -> None:
    """Ejecuta una transferencia válida con una Idempotency-Key nueva."""
    key = str(uuid.uuid4())
    body = transfer_payload(user.identity)
    status_code = send_named(
        user,
        "POST",
        "/api/v1/transfers",
        name="POST /api/v1/transfers",
        headers={**auth_headers(user.identity), "Idempotency-Key": key},
        body=body,
    )
    if status_code in (200, 201):
        user.replays.append(ReplayRecord(key, body))
        if len(user.replays) > _MAX_REPLAYS:
            del user.replays[0]


def transfer_retry(user: Any) -> None:
    """Reintenta la última transferencia exitosa con la misma Idempotency-Key."""
    if not user.replays:
        transfer_unique(user)
    if not user.replays:
        return
    replay = user.replays[-1]
    send_named(
        user,
        "POST",
        "/api/v1/transfers",
        name="POST /api/v1/transfers [retry]",
        headers={**auth_headers(user.identity), "Idempotency-Key": replay.key},
        body=replay.body,
    )


def classify_transfer(user: Any) -> None:
    """Evalúa una descripción de transferencia en el clasificador de IA."""
    description = _CLASSIFY_DESCRIPTIONS[STATE.cursor % len(_CLASSIFY_DESCRIPTIONS)]
    send_named(
        user,
        "POST",
        "/api/v1/ai/classify-transfer",
        name="POST /api/v1/ai/classify-transfer",
        body={"description": description, "amount": user.identity.amount},
    )


def build_weighted_tasks(profile: WorkloadProfile) -> dict[Callable[[Any], None], int]:
    """Construye el mapa de tareas y pesos de Locust a partir de un perfil."""
    candidates: list[tuple[Callable[[Any], None], int]] = [
        (consult_account, profile.weight_balance),
        (transfer_unique, profile.weight_transfer),
        (transfer_retry, profile.weight_retry),
        (classify_transfer, profile.weight_classify),
    ]
    return {fn: weight for fn, weight in candidates if weight > 0}
