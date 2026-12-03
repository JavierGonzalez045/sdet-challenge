# sdet-challenge

Suite SDET completa para un **Portal de Transferencias Inmediatas & Clasificador IA**.
Incluye mini-SUT en FastAPI + SQLite (WAL), automatización E2E/API con **Playwright + TypeScript**,
pruebas de carga con Locust, AI Harness Gate, evaluaciones de IA y servidor MCP de mínimo privilegio.

---

## Contenido

- [Arquitectura del repositorio](#arquitectura-del-repositorio)
- [Requisitos previos](#requisitos-previos)
- [Instalación local](#instalación-local)
- [Levantar el SUT](#levantar-el-sut)
- [OpenAPI y Postman](#openapi-y-postman)
- [Ejecutar las suites de prueba](#ejecutar-las-suites-de-prueba)
- [Pruebas de carga (Locust)](#pruebas-de-carga-locust)
- [AI Harness Gate y Evals de IA](#ai-harness-gate-y-evals-de-ia)
- [Servidor MCP](#servidor-mcp)
- [Ejecución con Docker (Reto 4)](#ejecución-con-docker-reto-4)
- [Variables de entorno](#variables-de-entorno)
- [Auditoría de código SDET](#auditoría-de-código-sdet)
- [Entregables](#entregables)

---

## Arquitectura del repositorio

```text
sdet-challenge/
├── app/                   # Mini-SUT (FastAPI, SQLite WAL, JWT, Decimal, clasificador IA y UI)
├── postman/               # Colección y environment para importar en Postman
├── e2e/                   # Reto 2: Playwright + TypeScript (POM + Utils, API + SQLite)
│   ├── pages/             # Page Objects — solo locators
│   ├── utils/             # Acciones de alto nivel + money/db/api
│   ├── fixtures/          # Actores UUID aislados por prueba
│   ├── config/            # Settings desde entorno
│   └── tests/             # Specs UI + API
├── tests/
│   ├── config.py          # Configuración centralizada de pruebas y SLOs (pydantic-settings)
│   ├── conftest.py        # Fixtures compartidos para suites Python
│   ├── evals/             # Golden dataset y runner del clasificador IA
│   ├── mcp/               # Pruebas de contrato y seguridad del servidor MCP
│   └── unit/              # Pruebas unitarias (money, núcleo SUT y reglas AST del gate)
├── performance/           # Reto 3: Locust + SLO gate + integridad SQLite
│   ├── locustfile.py      # Entrypoint Locust (ensambla perfil, User y hooks)
│   ├── run_load_test.py   # Lanzador headless; arranca el SUT local si /health no responde
│   ├── verify_integrity.py
│   ├── profiles/          # Mezclas de tráfico (default 65/25/5/5, smoke, …)
│   ├── tasks/             # Acciones HTTP con pesos dinámicos
│   ├── data/              # Aprovisionamiento de cuentas y snapshot de apertura
│   └── reporting/         # SLO gate + consola estilo k6
├── scripts/               # setup_venv (.sh/.cmd + .py), ai_harness_gate, docker_qa
├── mcp_server/            # FastMCP (Tools + Resources) + mcp.example.json
├── oci/build_spec.yaml    # Reto 4: pipeline OCI DevOps (6 etapas)
├── Dockerfile             # Reto 4: imagen sdet-challenge
├── docker-compose.yml     # Reto 4: sut + suites (sqlite_data, healthcheck, reports)
├── OCI_CICD.md            # Reto 4: arquitectura OCI (≤ 2 páginas)
├── AUDIT.md · AI_HARNESS.md · MCP.md · AGENTS.md
└── reports/               # Artefactos (HTML, JUnit, traces, CSV, JSON)
```

---

## Requisitos previos

| Herramienta                | Versión mínima                               | Verificación                                |
| -------------------------- | -------------------------------------------- | ------------------------------------------- |
| Python                     | 3.12+                                        | `python3 --version` / `py -3 --version`     |
| Node.js                    | 22+ (local e2e; la imagen Docker usa 22 LTS) | `node --version`                            |
| Docker Engine + Compose v2 | vigente                                      | `docker version` · `docker compose version` |

> El SUT, Locust, evals, MCP y el AI Harness Gate son Python.
> El Reto 2 (UI + API + SQLite) vive en `e2e/` con Playwright TypeScript.
> Docker es obligatorio para el Reto 4; el resto corre en `.venv` local.
>
> **macOS + MacPorts (sin Homebrew):**  
> `sudo port install colima qemu docker docker-compose-plugin docker-buildx-plugin`  
> luego `export PATH="/opt/local/bin:$PATH"` y `colima start --vm-type qemu`.

---

## Instalación local

```bash
# 1. Clonar el repositorio
git clone https://github.com/JavierGonzalez045/sdet-challenge.git sdet-challenge
cd sdet-challenge
```

**2. Setup completo** (Python + `.venv` + `pip install -e .` + `e2e` npm + Chromium).
Elige el binario de Python por ti y **activa el venv al terminar**:

| SO                         | Comando                        |
| -------------------------- | ------------------------------ |
| macOS / Linux / WSL        | `source scripts/setup_venv.sh` |
| Windows (CMD o PowerShell) | `scripts\setup_venv.cmd`       |

> **Ubuntu en WSL:** la imagen habitual es Ubuntu 22.04 y trae Python 3.10. `apt` no tiene
> `python3.12` (tampoco Ubuntu 26.04, que trae 3.14). El mismo comando lo instala al lado del
> Python del sistema, desde el PPA [deadsnakes](https://launchpad.net/~deadsnakes/+archive/ubuntu/ppa),
> y pide la contraseña de `sudo`. En Ubuntu 24.04 el paquete ya está en `apt` y no se añade el PPA.
> macOS no usa este camino: sigue con Homebrew o MacPorts.
>
> En macOS/Linux hay que usar `source` (no `sh …`): solo así el venv queda activo en tu
> terminal. En Windows, `scripts\setup_venv.cmd` vale igual desde CMD o PowerShell y activa
> con `call activate.bat`.
>
> Para salir del venv y seguir en la misma terminal, escribe `deactivate`. El prompt deja
> de mostrar `(.venv)`. `exit` cierra la terminal completa. Si el SUT sigue en primer
> plano, primero `Ctrl+C` y después `deactivate`.
>
> Motor único: `scripts/setup_venv.py`. Launchers: `.sh` (Unix) y `.cmd` (Windows).
> Logs `[setup]` (`▸` `✓` `!` `✗`). Detalle pip/npm: `SETUP_VERBOSE=1 source scripts/setup_venv.sh`.
>
> **Variables de entorno:** carga `.env` o `.env.example`. Personalizar:
> `cp .env.example .env` (Windows: `copy .env.example .env`).

Con el setup listo y el venv activo, ya puedes levantar el SUT o correr las suites.

---

## Levantar el SUT

El SUT es la app FastAPI (API + UI + SQLite). Hace falta para Locust y para pruebas
manuales en el navegador. La suite `e2e/` puede arrancarlo sola con `webServer` de
Playwright si `/health` no responde.

```bash
# Comando corto. Lee APP_HOST y APP_PORT del .env y abre el navegador.
python -m app
# el mismo entrypoint, ya instalado en el venv:
sdet-sut

# Ese comando corto es este uvicorn, con los defaults de .env:
uvicorn app.main:app --host 0.0.0.0 --port 8000

# Un flag pisa el .env y el uvicorn equivalente cambia igual:
python -m app --port 8080
# uvicorn app.main:app --host 0.0.0.0 --port 8080

python -m app --host 127.0.0.1 --port 9000
# uvicorn app.main:app --host 127.0.0.1 --port 9000

python -m app --reload
# uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload

python -m app --no-browser
# mismo uvicorn, sin abrir la ventana
```

| Variable   | Default                 | Rol                                    |
| ---------- | ----------------------- | -------------------------------------- |
| `APP_HOST` | `0.0.0.0`               | Bind de Uvicorn (todas las interfaces) |
| `APP_PORT` | `8000`                  | Puerto de escucha                      |
| `BASE_URL` | `http://localhost:8000` | URL de clientes y pruebas              |

> `0.0.0.0` es la dirección de _bind_, no la URL del navegador. `python -m app`
> abre solo `http://localhost:8000` (o `http://localhost:<APP_PORT>` si cambias el puerto).
> La raíz redirige a `/login`.
>
> Antes de escuchar, el comando revisa el puerto (`APP_PORT` o `--port`) en todas
> las interfaces. Si hay un Python o Uvicorn ahí —aunque sea el viejo de
> `127.0.0.1`— lo detiene y arranca este proceso. La suite `e2e/` usa el mismo
> comando, así que tampoco reutiliza un SUT que se quedó colgado.

Al iniciar crea el esquema SQLite (WAL) y los datos seed.

| Ruta                                 | Descripción                                                             |
| ------------------------------------ | ----------------------------------------------------------------------- |
| `http://localhost:8000/health`       | Estado del servicio y SQLite (`{"status":"ok","database":"connected"}`) |
| `http://localhost:8000/docs`         | Swagger. Authorize pide solo el `access_token`, sin `Bearer`            |
| `http://localhost:8000/openapi.json` | Contrato OpenAPI que FastAPI arma al arrancar                           |
| `http://localhost:8000/login`        | Pantalla de autenticación                                               |
| `http://localhost:8000/transfers`    | Portal de transferencias                                                |

**Credenciales del seed (solo verificación manual):**

| Usuario | Contraseña    | Cuentas                          |
| ------- | ------------- | -------------------------------- |
| `alice` | `password123` | `DO-1001` (DOP), `DO-1002` (USD) |
| `bob`   | `password123` | `DO-2001` (USD), `DO-2002` (DOP) |

**Transferencia manual de verificación:**

1. Abre `http://localhost:8000/login` e inicia sesión con `alice` / `password123`.
2. En `/transfers`, selecciona origen `DO-1001`, destino `DO-2002`, monto `250.50` y moneda `DOP`.
3. Pulsa **Enviar transferencia** y valida el toast de éxito, el débito exacto (`250.50` + comisión `0.15 %` = `0.38` → total `250.88`) y la fila en el historial.

> Las pruebas automatizadas **no** usan alice/bob: cada spec siembra usuarios/cuentas con UUID.

---

## OpenAPI y Postman

FastAPI arma el contrato al arrancar, a partir de las rutas de `app/main.py`. El setup no
genera ningún archivo y no hay nada que borrar después: con el SUT en marcha existen
`/docs` y `/openapi.json`.

En Swagger ejecuta **Iniciar sesión**, copia `access_token` y pulsa **Authorize**. Pega
solo el token. Swagger envía `Authorization: Bearer <token>`.

La colección de Postman vive en el repo, porque los endpoints no cambian. En Postman:
**Import → File**, los dos JSON, y elige el environment **sdet-challenge local**.

| Qué         | Ruta                                                    |
| ----------- | ------------------------------------------------------- |
| Colección   | `postman/sdet-challenge.postman_collection.json`        |
| Environment | `postman/sdet-challenge.local.postman_environment.json` |

Ejecuta **Login** primero. El script guarda `access_token` y el resto de requests lo reutiliza.
**Crear transferencia** manda un `Idempotency-Key` nuevo en cada envío y debita `DO-1001`.

---

## Ejecutar las suites de prueba

### Reto 2 — Playwright TypeScript (UI + API + SQLite)

```bash
cd e2e

# Suite completa (12 tests: 4 UI incl. redirect + 8 API) en paralelo
npm test

# Solo API + verificación SQLite
npm run test:api

# Solo UI (POM + page.route)
npm run test:e2e

# Smoke (@smoke)
npm run test:smoke

# Con navegador visible
npm run test:headed

# Abrir reporte HTML
npm run report
```

| Artefacto                                    | Ubicación                      |
| -------------------------------------------- | ------------------------------ |
| Traces, screenshots y videos (solo en fallo) | `reports/test-results/`        |
| Reporte HTML                                 | `reports/playwright-html/`     |
| JUnit XML (CI/CD)                            | `reports/playwright-junit.xml` |

**Arquitectura de la suite:**

| Capa     | Carpeta         | Responsabilidad                                            |
| -------- | --------------- | ---------------------------------------------------------- |
| Locators | `e2e/pages/`    | Solo `getByTestId` / `getByRole`                           |
| Acciones | `e2e/utils/`    | `login`, `submitTransfer`, `expectSuccess`, money, DB, API |
| Specs    | `e2e/tests/`    | Importan Utils/fixtures; cero locators crudos              |
| Fixtures | `e2e/fixtures/` | Actores UUID aislados, sin estado compartido               |

### Suites Python (unit, evals, mcp)

```bash
# Pruebas unitarias rápidas (money, auth/db/services y reglas AST)
pytest tests/unit -v

# Evals del clasificador IA
pytest tests/evals -v

# Contrato y seguridad del servidor MCP
pytest tests/mcp -v
```

---

## Pruebas de carga (Locust)

`python performance/run_load_test.py` comprueba `GET /health` en `TARGET_HOST` antes de Locust.

- Si ya responde, usa ese SUT y lo deja corriendo al terminar.
- Si no responde y el host es local (`localhost`, `127.0.0.1` o `::1`), levanta
  `python -m app --host 127.0.0.1 --port <puerto> --no-browser` como proceso hijo,
  espera `/health` y apaga solo ese proceso al acabar. El log queda en `reports/sut-load.log`.
- Si el host no es local y `/health` no responde, el lanzador termina con exit code `1`
  y no arranca otro SUT. En Docker el servicio `sut` ya está healthy y `TARGET_HOST`
  es `http://sut:8000`, así que el lanzador lo reutiliza.

El comando directo `locust -f performance/locustfile.py` no gestiona el SUT: hay que
tenerlo arriba antes (`python -m app`).

```bash
# Aceptación / CI — perfil default 65/25/5/5 (requisito del enunciado).
# Arranca el SUT local si http://localhost:8000/health no responde.
python performance/run_load_test.py

# Demo corta — mismas variables del enunciado; la mezcla NO cambia (sigue 65/25/5/5)
LOCUST_USERS=5 LOCUST_SPAWN_RATE=5 LOCUST_RUN_TIME=15s python performance/run_load_test.py

# Perfil alternativo (extensión; mezcla distinta). LOCUST_* explícitas siguen ganando
LOAD_PROFILE=smoke python performance/run_load_test.py

# Equivalente directo. No arranca el SUT: hace falta `python -m app` antes.
# El hook @events.quitting evalúa SLOs e integridad financiera.
locust -f performance/locustfile.py --headless \
  --host http://localhost:8000 \
  -u 50 -r 5 -t 60s \
  --html reports/locust-report.html \
  --csv reports/locust
```

**Perfil de tráfico (`LOAD_PROFILE=default`, el del enunciado):** `65 %` consulta de cuenta
(`GET /api/v1/accounts/{account_id}`), `25 %` transferencia única (`POST /api/v1/transfers`),
`5 %` reintento idempotente con la misma `Idempotency-Key` y `5 %` clasificación IA
(`POST /api/v1/ai/classify-transfer`). Los pesos viven en `performance/profiles/workloads.py`.

**Dos ejes (no se confunden):**

| Eje                 | Qué controla                   | Dónde se define                                          | Variables                                                |
| ------------------- | ------------------------------ | -------------------------------------------------------- | -------------------------------------------------------- |
| Mezcla              | % de cada operación            | `weight_*` en `WorkloadProfile`                          | Solo `LOAD_PROFILE` elige el perfil                      |
| Forma de la corrida | cuántos VUs, ramp-up, duración | opcionales `users` / `spawn_rate` / `run_time` **o** env | `LOCUST_USERS` / `LOCUST_SPAWN_RATE` / `LOCUST_RUN_TIME` |

**Mapeo campo del perfil ↔ entorno ↔ Locust** (detalle en el docstring de `performance/profiles/workloads.py`):

| Campo en `WorkloadProfile` | Variable de entorno | Flag Locust | ¿Obligatorio en el perfil? | Default si se omite   |
| -------------------------- | ------------------- | ----------- | -------------------------- | --------------------- |
| `users`                    | `LOCUST_USERS`      | `-u`        | No                         | `50` (`TestSettings`) |
| `spawn_rate`               | `LOCUST_SPAWN_RATE` | `-r`        | No                         | `5`                   |
| `run_time`                 | `LOCUST_RUN_TIME`   | `-t`        | No                         | `60s`                 |
| `weight_balance`           | —                   | —           | Sí                         | —                     |
| `weight_transfer`          | —                   | —           | Sí                         | —                     |
| `weight_retry`             | —                   | —           | Sí                         | —                     |
| `weight_classify`          | —                   | —           | Sí                         | —                     |
| `name`                     | `LOAD_PROFILE`      | —           | Sí                         | `default`             |

**Prioridad:** env explícita (`LOCUST_USERS=5 ...`) > campo del perfil (`users=5`) > default global (`50`). Por eso `default` no declara `users`/`spawn_rate`/`run_time` (usa 50/5/60s) y `smoke` sí los declara (empaqueta una corrida corta).

El banner de consola separa ambos ejes: `users` / `spawn_rate` / `run_time` llevan etiqueta `[env|profile|settings]`, y `traffic_mix` muestra el nombre del `WorkloadProfile` (p. ej. `default · 65%…`). Pasar `LOCUST_USERS=3` **no** crea un perfil “custom”: solo sobreescribe la forma; la mezcla sigue siendo `default` hasta que uses `LOAD_PROFILE=…`.

**Criterios de aceptación (SLO Gate):** el proceso retorna exit code `0` solo si `p95 < 500 ms`,
la tasa de errores inesperados (`5xx`, timeouts y excepciones) es `< 1 %` y SQLite mantiene `0`
saldos negativos, `0` débitos duplicados por `Idempotency-Key` y cuadre contable exacto.

| Variable               | Valor por defecto          | Descripción                                                                                                           |
| ---------------------- | -------------------------- | --------------------------------------------------------------------------------------------------------------------- |
| `TARGET_HOST`          | `http://localhost:8000`    | URL destino del SUT                                                                                                   |
| `LOCUST_USERS`         | `50`                       | VUs concurrentes (= `WorkloadProfile.users`)                                                                          |
| `LOCUST_SPAWN_RATE`    | `5`                        | VUs nuevos por segundo (= `WorkloadProfile.spawn_rate`)                                                               |
| `LOCUST_RUN_TIME`      | `60s`                      | Duración total (= `WorkloadProfile.run_time`)                                                                         |
| `LOAD_PROFILE`         | `default`                  | Elige el `WorkloadProfile` (`default`, `smoke`, `read_heavy`, `transfer_stress`). Extensión; el enunciado no la exige |
| `LOAD_TRANSFER_AMOUNT` | `100.00`                   | Monto base por transferencia                                                                                          |
| `LOAD_CURRENCY`        | `DOP`                      | Moneda de las cuentas aprovisionadas                                                                                  |
| `DATABASE_PATH`        | `./data/sdet_challenge.db` | Ruta SQLite compartida con el SUT                                                                                     |

| Artefacto                   | Ubicación                       |
| --------------------------- | ------------------------------- |
| Reporte HTML                | `reports/locust-report.html`    |
| Estadísticas CSV            | `reports/locust_stats.csv`      |
| Resumen de SLOs             | `reports/locust-summary.json`   |
| Auditoría financiera SQLite | `reports/locust-integrity.json` |
| Veredicto legible Reto 3    | `reports/locust-verdict.md`     |

Abrir el HTML de la última corrida:

| SO                         | Comando                            |
| -------------------------- | ---------------------------------- |
| macOS                      | `open reports/locust-report.html`  |
| Windows (CMD)              | `start reports/locust-report.html` |
| Linux                      | `xdg-open reports/locust-report.html` |

Verificación financiera independiente sobre SQLite (retorna exit code `1` ante anomalías):

```bash
python performance/verify_integrity.py
```

---

## AI Harness Gate y Evals de IA

### Parte A — Coding Agent Harness

`scripts/ai_harness_gate.py` ejecuta las reglas AST extensibles (`AST_RULES`), `ruff check` y las
pruebas unitarias smoke, emitiendo **exclusivamente JSON válido** por `stdout` (`status`, `summary`,
`violations`) y retornando exit code `0` si no hay violaciones o `1` en caso contrario.

```bash
# Auditar el repositorio completo (exit code 0 y "violations": [])
python scripts/ai_harness_gate.py . | python -m json.tool

# Auditar una ruta específica
python scripts/ai_harness_gate.py tests/unit
```

Contrato de reglas para agentes en [`AGENTS.md`](AGENTS.md) y arquitectura completa en
[`AI_HARNESS.md`](AI_HARNESS.md).

### Parte B — Evaluación del clasificador IA (Evals)

Valida esquema Pydantic estricto, `accuracy >= 85 %`, latencia máxima (`<= 200 ms`) y bloqueo del
`100 %` de los intentos de _prompt injection_ contra el golden dataset (`14` casos).

```bash
pytest tests/evals -v
```

| Artefacto             | Ubicación                                              |
| --------------------- | ------------------------------------------------------ |
| Golden dataset        | [`tests/evals/dataset.json`](tests/evals/dataset.json) |
| Reporte de evaluación | `reports/evals-report.json`                            |

---

## Servidor MCP

Servidor MCP de QA de mínimo privilegio (SDK oficial `mcp` / `FastMCP`) sobre transporte `stdio`.

```bash
# Arranque local por stdio (invocado por clientes MCP como Cursor o Claude Desktop)
python mcp_server/qa_mcp_server.py

# Pruebas de protocolo y seguridad (descubrimiento, path traversal, SQLi, modo ro, sin shell=True)
pytest tests/mcp -v
```

| Tipo     | Identificador              | Alcance y privilegio                                          |
| -------- | -------------------------- | ------------------------------------------------------------- |
| Tool     | `run_ai_harness_gate`      | Ejecuta `run_gate()` tras validar anti _path traversal_       |
| Tool     | `inspect_account_readonly` | Consulta SQLite en `mode=ro` con queries parametrizadas (`?`) |
| Tool     | `get_latest_qa_report`     | Resume `playwright`, `locust` o `evals` desde `reports/`      |
| Resource | `qa://rules/agents`        | Expone [`AGENTS.md`](AGENTS.md) en solo lectura               |
| Resource | `qa://config/slos`         | Expone los SLOs vigentes (`tests/config.py`) en JSON          |

**Configuración de cliente local:** copia [`mcp_server/mcp.example.json`](mcp_server/mcp.example.json)
a la configuración MCP de tu cliente y ajusta `cwd` al workspace. Arquitectura y seguridad en OCI
documentadas en [`MCP.md`](MCP.md).

---

## Ejecución con Docker (Reto 4)

Lo que pide el enunciado: `Dockerfile` + `docker-compose.yml`, `oci/build_spec.yaml` (6 etapas)
y `OCI_CICD.md`. El wrapper `scripts/docker_qa.py` evita teclear Compose a mano.

Compose usa volumen `sqlite_data:/app/data`, healthcheck `GET /health` y
`./reports:/app/reports`.

```bash
# Flujo de aceptación (esto demuestra el Reto 4)
python scripts/docker_qa.py prepare          # 1ª vez tarda; luego capas CACHED
python scripts/docker_qa.py run all          # Playwright + Locust + harness/MCP → ./reports/

# Una sola suite
python scripts/docker_qa.py run playwright
python scripts/docker_qa.py run locust
python scripts/docker_qa.py run harness
python scripts/docker_qa.py run mcp

# Depuración / QA del build
python scripts/docker_qa.py prepare --show-context   # lista archivos incluidos (sin construir)
python scripts/docker_qa.py prepare --verbose        # contexto + --progress=plain + capas finales
python scripts/docker_qa.py prepare --no-cache       # rebuild completo sin clean

# Utilidades
python scripts/docker_qa.py sut              # SUT en foreground
python scripts/docker_qa.py status
python scripts/docker_qa.py down             # apaga (conserva volumen SQLite)
python scripts/docker_qa.py clean            # borra contenedores + volumen + imagen + caché
```

Pipeline y arquitectura: [`oci/build_spec.yaml`](oci/build_spec.yaml) · [`OCI_CICD.md`](OCI_CICD.md).
No hace falta un tenancy Oracle para validar el Reto 4 en local.

---

## Variables de entorno

Todas las variables parametrizables y sus valores por defecto están documentados en
[`.env.example`](.env.example) (raíz) y [`e2e/.env.example`](e2e/.env.example), agrupados en:

- **API y BD:** `BASE_URL`, `TARGET_HOST`, `APP_HOST`, `APP_PORT`, `DATABASE_PATH`
- **JWT:** `JWT_SECRET_KEY`, `JWT_EXPIRATION_MINUTES`, `JWT_ALGORITHM`
- **Negocio:** `TRANSFER_MIN_AMOUNT`, `TRANSFER_MAX_AMOUNT`, `TRANSFER_FEE_RATE`
- **SLOs:** `SLO_P95_LATENCY_MS`, `SLO_MAX_ERROR_RATE_PCT`, `SLO_MIN_AI_ACCURACY`, `SLO_MAX_AI_LATENCY_MS`
- **Locust:** `LOCUST_USERS`, `LOCUST_SPAWN_RATE`, `LOCUST_RUN_TIME`, `LOAD_PROFILE`, `LOAD_*`
- **E2E:** `E2E_TEST_PASSWORD` (usuarios UUID sembrados por fixtures)

---

## Auditoría de código SDET

El análisis técnico priorizado del código defectuoso del Reto 1 (Top 5 por riesgo, demostración de
falsos positivos en verde y trazabilidad hacia las correcciones del Reto 2 en `e2e/`) se encuentra en
[`AUDIT.md`](AUDIT.md).

---

## Entregables

| Recurso                                                                                                                                               | Descripción                                                          |
| ----------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------- |
| [`app/`](app/)                                                                                                                                        | Mini-SUT: FastAPI, SQLite WAL, `app/money.py`, clasificador IA y UI  |
| [`e2e/`](e2e/)                                                                                                                                        | Reto 2: Playwright TS — POM + Utils, UI, API y SQLite                |
| [`tests/`](tests/)                                                                                                                                    | Suites Python: `unit`, `evals` y `mcp`                               |
| [`performance/`](performance/)                                                                                                                        | Suite Locust + SLO gate + verificación financiera SQLite             |
| [`scripts/ai_harness_gate.py`](scripts/ai_harness_gate.py)                                                                                            | AI Harness Gate: AST + ruff + smoke unit en JSON puro                |
| [`scripts/docker_qa.py`](scripts/docker_qa.py)                                                                                                        | CLI Docker (`prepare` / `run` / `sut` / `status` / `down` / `clean`) |
| [`mcp_server/`](mcp_server/)                                                                                                                          | Servidor MCP de QA (`qa_mcp_server.py` + `mcp.example.json`)         |
| [`AGENTS.md`](AGENTS.md)                                                                                                                              | Contrato de reglas para agentes de IA                                |
| [`AUDIT.md`](AUDIT.md)                                                                                                                                | Auditoría priorizada de código SDET (Reto 1)                         |
| [`AI_HARNESS.md`](AI_HARNESS.md)                                                                                                                      | Arquitectura AI Harness y evolución hacia LLM real                   |
| [`MCP.md`](MCP.md)                                                                                                                                    | Arquitectura, transporte y seguridad MCP                             |
| [`Dockerfile`](Dockerfile) · [`docker-compose.yml`](docker-compose.yml) · [`oci/build_spec.yaml`](oci/build_spec.yaml) · [`OCI_CICD.md`](OCI_CICD.md) | Reto 4 — contenedores y CI/CD OCI                                    |
| `reports/`                                                                                                                                            | Artefactos generados (HTML, JUnit XML, traces, CSV, JSON)            |
