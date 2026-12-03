"""Catálogo declarativo de perfiles de carga y mezcla de tráfico.

Hay dos ejes independientes:

1. Mezcla de operaciones (`weight_*`): qué porcentaje de cada tarea se ejecuta.
   Solo vive en este archivo. Se elige el perfil con `LOAD_PROFILE`.
2. Forma de la corrida (`users` / `spawn_rate` / `run_time`): cuántos VUs,
   a qué ritmo y durante cuánto tiempo. Es el mismo concepto que las variables
   del enunciado `LOCUST_USERS`, `LOCUST_SPAWN_RATE` y `LOCUST_RUN_TIME`.

Mapeo campo del perfil → variable de entorno → flag Locust → default global
(`tests/config.py` / `.env`):

| Campo perfil   | Variable entorno      | Flag Locust | Default global |
|----------------|-----------------------|-------------|----------------|
| `users`        | `LOCUST_USERS`        | `-u`        | `50`           |
| `spawn_rate`   | `LOCUST_SPAWN_RATE`   | `-r`        | `5`            |
| `run_time`     | `LOCUST_RUN_TIME`     | `-t`        | `60s`          |
| `weight_*`     | (ninguna)             | n/a         | solo el perfil |
| `name`         | `LOAD_PROFILE`        | n/a         | `default`      |

Prioridad al resolver la forma de la corrida
(`resolve_runtime_shape`):

1. Variable de entorno explícita (`LOCUST_USERS=5 ...`)
2. Campo opcional del perfil (`users=5` en `WorkloadProfile`)
3. Default global de `TestSettings` (`locust_users=50`)

Por eso `default` / `read_heavy` / `transfer_stress` omiten `users`,
`spawn_rate` y `run_time`: heredan 50 / 5 / 60s. `smoke` sí los define
porque es una corrida corta empaquetada. Los `weight_*` siempre son
obligatorios en cada perfil.

Ejemplo de estructura completa (todos los campos):

```python
WorkloadProfile(
    name="demo",                 # LOAD_PROFILE=demo
    description="Ejemplo.",
    weight_balance=65,           # % GET /api/v1/accounts/{account_id}
    weight_transfer=25,          # % POST /api/v1/transfers (key nueva)
    weight_retry=5,              # % POST /api/v1/transfers (misma key)
    weight_classify=5,           # % POST /api/v1/ai/classify-transfer
    users=5,                     # opcional → LOCUST_USERS / -u
    spawn_rate=2,                # opcional → LOCUST_SPAWN_RATE / -r
    run_time="15s",              # opcional → LOCUST_RUN_TIME / -t
)
```
"""

from __future__ import annotations
import os
from dataclasses import dataclass
from tests.config import TestSettings


@dataclass(frozen=True)
class WorkloadProfile:
    """Perfil de carga: mezcla obligatoria + forma de corrida opcional.

    Campos obligatorios (mezcla; sin equivalente en `LOCUST_*`):
        name: Clave de `LOAD_PROFILE`.
        description: Texto humano del perfil.
        weight_balance: Peso de consulta de saldo.
        weight_transfer: Peso de transferencia con Idempotency-Key nueva.
        weight_retry: Peso de reintento idempotente.
        weight_classify: Peso del clasificador IA.

    Campos opcionales (mismo significado que `LOCUST_*`; `None` = heredar
    el default global de `TestSettings`):
        users: Equivale a `LOCUST_USERS` / `-u`.
        spawn_rate: Equivale a `LOCUST_SPAWN_RATE` / `-r`.
        run_time: Equivale a `LOCUST_RUN_TIME` / `-t` (ej. ``\"15s\"``).
    """

    name: str
    description: str
    weight_balance: int
    weight_transfer: int
    weight_retry: int
    weight_classify: int
    users: int | None = None
    spawn_rate: int | None = None
    run_time: str | None = None

    def mix_label(self) -> str:
        """Resume la distribución porcentual del perfil."""
        return (
            f"{self.weight_balance}% balance · "
            f"{self.weight_transfer}% transfer · "
            f"{self.weight_retry}% retry · "
            f"{self.weight_classify}% classify"
        )

    def short_mix(self) -> str:
        """Versión compacta de la mezcla (para veredicto)."""
        return (
            f"{self.weight_balance}/{self.weight_transfer}/"
            f"{self.weight_retry}/{self.weight_classify}"
        )


WORKLOAD_PROFILES: dict[str, WorkloadProfile] = {
    "default": WorkloadProfile(
        name="default",
        description="Perfil mixto estándar del Reto 3 (65/25/5/5).",
        weight_balance=65,
        weight_transfer=25,
        weight_retry=5,
        weight_classify=5,
        # users/spawn_rate/run_time omitidos → 50 / 5 / 60s (TestSettings)
    ),
    "smoke": WorkloadProfile(
        name="smoke",
        description="Verificación rápida de humo previa al despliegue.",
        weight_balance=60,
        weight_transfer=25,
        weight_retry=5,
        weight_classify=10,
        users=5,  # LOCUST_USERS
        spawn_rate=2,  # LOCUST_SPAWN_RATE
        run_time="15s",  # LOCUST_RUN_TIME
    ),
    "read_heavy": WorkloadProfile(
        name="read_heavy",
        description="Pico de consultas de saldo en día de pago.",
        weight_balance=85,
        weight_transfer=10,
        weight_retry=2,
        weight_classify=3,
    ),
    "transfer_stress": WorkloadProfile(
        name="transfer_stress",
        description="Alta concurrencia de escritura e idempotencia en SQLite.",
        weight_balance=20,
        weight_transfer=55,
        weight_retry=20,
        weight_classify=5,
    ),
}


def get_active_profile() -> WorkloadProfile:
    """Obtiene el perfil activo desde LOAD_PROFILE (por defecto `default`)."""
    profile_name = os.getenv("LOAD_PROFILE", "default").strip().lower()
    if profile_name not in WORKLOAD_PROFILES:
        available = ", ".join(sorted(WORKLOAD_PROFILES))
        raise ValueError(f"LOAD_PROFILE '{profile_name}' inválido. Disponibles: {available}")
    return WORKLOAD_PROFILES[profile_name]


def resolve_runtime_shape(
    profile: WorkloadProfile,
    settings: TestSettings,
) -> tuple[int, int, str]:
    """Resuelve users/spawn/run_time: env explícita > perfil > TestSettings."""
    users = (
        int(os.environ["LOCUST_USERS"])
        if "LOCUST_USERS" in os.environ
        else (profile.users or settings.locust_users)
    )
    spawn_rate = (
        int(os.environ["LOCUST_SPAWN_RATE"])
        if "LOCUST_SPAWN_RATE" in os.environ
        else (profile.spawn_rate or settings.locust_spawn_rate)
    )
    run_time = os.environ.get("LOCUST_RUN_TIME") or profile.run_time or settings.locust_run_time
    return users, spawn_rate, run_time
