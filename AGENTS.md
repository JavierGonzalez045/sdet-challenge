# AGENTS.md — Contrato de Reglas para Agentes de IA

Este documento define las reglas accionables que todo agente de IA (Copilot, Cursor, Claude, etc.)
**debe respetar obligatoriamente** al generar o modificar código en este repositorio.
Su incumplimiento es detectado automáticamente por `scripts/ai_harness_gate.py`.

---

## 1. Arquitectura Obligatoria

### Stack

- **Lenguaje principal:** Python `>=3.12` para el SUT, unit, evals, MCP, Locust y scripts.
- **Excepción explícita:** `e2e/` usa **TypeScript + `@playwright/test`** (Reto 2: UI + API + SQLite). Todo lo que esté fuera de `e2e/` sigue siendo Python puro.
- **Sin frameworks adicionales fuera de `e2e/`:** No introducir React, Vue, Angular, Django, SQLAlchemy ni ningún ORM. El SUT usa FastAPI + SQLite3 nativo.
- **Sin TypeScript, JavaScript ni Node.js** en `app/`, `tests/`, `scripts/`, `mcp_server/` ni `performance/`.

### Estructura de módulos

- `app/money.py` es la **única fuente de verdad** para aritmética monetaria del SUT. En `e2e/utils/money.ts` vive el espejo Decimal.js (misma fórmula `ROUND_HALF_EVEN`); nunca inventar otra tasa ni usar `number` flotante.
- `app/config.py`, `tests/config.py` y `e2e/config/settings.ts` son los **únicos puntos de configuración**. Nunca hardcodear URLs, rutas, montos límite ni tasas.
- `app/classifier.py` define reglas de forma **declarativa** (listas/dicts). Nunca usar bloques `if/elif` monolíticos para clasificación.
- `scripts/ai_harness_gate.py` registra detectores AST en la lista `AST_RULES`. Nuevas reglas se añaden registrando una función; nunca modificar el orquestador.

---

## 2. Page Object Model (POM) — Reglas Obligatorias

Toda prueba UI **debe** usar el POM de dos capas definido en `e2e/`:

```
e2e/
├── pages/             # Solo locators (getByTestId / getByRole)
│   ├── base-page.ts
│   ├── login-page.ts
│   └── transfers-page.ts
├── utils/             # Acciones + aserciones de alto nivel
│   ├── login-utils.ts
│   └── transfer-utils.ts
└── tests/             # Specs: importan únicamente Utils / fixtures
```

- Los Page Objects exponen **únicamente locators**; nunca acciones ni aserciones.
- Las Utils exponen acciones de alto nivel (`login(...)`, `submitTransfer(...)`, `expectSuccess()`).
- Los locators se definen como atributos del Page Object y nunca se repiten en los specs.
- Los specs importan únicamente Utils/fixtures; nunca llaman a `page.getByTestId(...)` ni `page.locator(...)` directamente.
- Documentación TypeScript con **JSDoc** completo (`@param`, `@returns`, `@throws` cuando aplique).

---

## 3. Precisión Financiera — Uso Obligatorio de `Decimal`

**Prohibido** usar `float` para cualquier operación monetaria.

```python
# ❌ PROHIBIDO
fee = float(amount) * 0.0015
balance = amount - 25.5

# ✅ CORRECTO
from app.money import calculate_transfer_fee
from decimal import Decimal
fee = calculate_transfer_fee(amount, Decimal("0.0015"))
```

Reglas concretas:

- Siempre usar `decimal.Decimal` con `ROUND_HALF_EVEN` a 2 decimales.
- Almacenar centavos enteros en SQLite (`balance_cents INTEGER`).
- Convertir con `app/money.py`: `to_decimal()`, `decimal_to_cents()`, `cents_to_decimal()`.
- En las aserciones de prueba, calcular el valor esperado con `app/money.py`, nunca con `float`.

---

## 4. Locators Resilientes — Prohibiciones y Alternativas

| ❌ Prohibido                                         | ✅ Alternativa obligatoria                          |
| ---------------------------------------------------- | --------------------------------------------------- |
| `page.locator("xpath=/html/body/div[1]/form/input")` | `page.get_by_test_id("username-input")`             |
| `page.locator("/html/body/...")`                     | `page.get_by_label("Usuario")`                      |
| `page.locator("div > div > button")`                 | `page.get_by_role("button", name="Iniciar sesión")` |
| XPath absolutos con índices numéricos                | Atributos `data-testid` semánticos                  |

Todos los elementos interactivos del SUT (`app/static/`) **deben tener** `data-testid` semántico.

---

## 5. Prohibiciones Absolutas (Zero-Tolerance)

Estas prácticas son detectadas por el AI Harness Gate y bloquean el pipeline:

### 5.1 `wait_for_timeout` y `time.sleep` — PROHIBIDOS en pruebas

```python
# ❌ PROHIBIDO — genera flakiness y oculta problemas reales
page.wait_for_timeout(2000)
time.sleep(3)

# ✅ CORRECTO — auto-waiting de Playwright
expect(page.get_by_test_id("success-toast")).to_be_visible()
expect(page.get_by_test_id("balance-display")).to_have_text("$ 1,000.00")
```

### 5.2 `float` para dinero — PROHIBIDO

```python
# ❌ PROHIBIDO — precisión binaria incorrecta para dinero
assert float(response_amount) == float(expected) * 0.0015

# ✅ CORRECTO
from app.money import calculate_transfer_fee
assert Decimal(response_amount) == calculate_transfer_fee(expected, Decimal("0.0015"))
```

### 5.3 XPaths absolutos — PROHIBIDOS

```python
# ❌ PROHIBIDO
page.locator("xpath=/html/body/div[1]/main/section[2]/form/button")

# ✅ CORRECTO
page.get_by_role("button", name="Enviar transferencia")
```

### 5.4 `verify=False` — PROHIBIDO

```python
# ❌ PROHIBIDO — deshabilita validación TLS
httpx.get(url, verify=False)
requests.post(url, verify=False)

# ✅ CORRECTO
httpx.get(url)   # TLS habilitado por defecto
```

### 5.5 Credenciales hardcodeadas — PROHIBIDO

```python
# ❌ PROHIBIDO — expone secretos en el código fuente
TOKEN = "eyJhbGciOiJIUzI1NiJ9.eyJ1c2VyIjoidGVzdCJ9.abc"
API_KEY = "sk-prod-12345"

# ✅ CORRECTO — cargar desde entorno o generar en runtime
import os
token = os.environ.get("API_TOKEN") or generate_token_via_login()
```

### 5.6 `try/except` silenciando aserciones — PROHIBIDO

```python
# ❌ PROHIBIDO — oculta fallos reales, genera falsos positivos en verde
try:
    assert response.status_code == 201
except AssertionError:
    print("Falló pero continuamos...")

# ✅ CORRECTO — dejar que pytest maneje los AssertionError
assert response.status_code == 201, f"Esperado 201, recibido {response.status_code}"
```

### 5.7 Aserciones con `or` constante — PROHIBIDO

```python
# ❌ PROHIBIDO — siempre es True por precedencia de operadores
assert response.status_code == 200 or 201      # (== 200) or 201 → siempre True
assert "Transfer" in toast or "Success"         # siempre True (string no vacío)

# ✅ CORRECTO
assert response.status_code in (200, 201)
assert "Transfer" in toast or "Success" in toast
```

### 5.8 `shell=True` — PROHIBIDO

```python
# ❌ PROHIBIDO — riesgo de inyección de comandos
subprocess.run(f"ruff check {path}", shell=True)

# ✅ CORRECTO
subprocess.run(["ruff", "check", str(path)], shell=False, capture_output=True)
```

### 5.9 SQL sin parametrizar y escritura en herramientas de lectura — PROHIBIDO

```python
# ❌ PROHIBIDO — inyección SQL e interpolación insegura
conn.execute(f"SELECT * FROM accounts WHERE account_id = '{account_id}'")

# ✅ CORRECTO — placeholders y modo solo lectura para inspección
conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
conn.execute("SELECT * FROM accounts WHERE account_id = ?", (account_id,))
```

### 5.10 Path traversal en Tools MCP — PROHIBIDO

```python
# ❌ PROHIBIDO — permite escapar del workspace
path = Path(user_input)

# ✅ CORRECTO — validar que la ruta resuelta esté dentro del workspace
resolved = Path(user_input).resolve()
if not resolved.is_relative_to(WORKSPACE_ROOT):
    raise ValueError("Ruta fuera del workspace")
```

---

## 6. Estándares de Código

- **Tipado estricto:** Type hints completos en todas las firmas (`str | None`, `Decimal`, `Path`, `list[dict[str, Any]]`).
- **Docstrings en español (PEP 257):** una línea de intención que aclare el contrato; sin etiquetas JSDoc (`@param`, `@returns`). Los tipos van en la firma. Sin banners decorativos (`# --- Sección ---`) ni docstrings redundantes en `__init__` si la clase ya documenta el propósito.
- **Sin código muerto:** No imports sin usar, no bloques comentados, no `print()` de depuración.
- **Funciones ≤ 30 líneas** con una sola responsabilidad (SRP).
- **Sin estado global mutable en tests:** Cada prueba crea sus propios datos con UUID único.

---

## 7. Verificación Automática

Antes de hacer commit o abrir PR, ejecutar:

```bash
# Verificar que el repositorio completo no tiene violaciones
python scripts/ai_harness_gate.py . | python -m json.tool

# Debe retornar exit code 0 y JSON con "violations": []
```

Si el gate detecta alguna violación de las reglas anteriores, retorna exit code `1` con la lista
exacta de archivos, líneas y descripciones de cada problema.
