# Reto 1: Auditoría de Código SDET

Auditoría de la suite **Python + Playwright** del junior (enunciado), que reporta
_"en local pasa todo en verde"_. Las correcciones viven en la implementación del
**Reto 2** (`e2e/` con TypeScript + `@playwright/test`).

---

## Top 5 de hallazgos críticos

| Icono | Prioridad  | Descripción                                                   |
| :---: | :--------- | :------------------------------------------------------------ |
|  🔴   | Crítica    | Compromete el quality gate o la seguridad; no debe mergearse  |
|  🟠   | Alta       | Rompe paralelismo, precisión financiera o aislamiento en CI   |
|  🟡   | Media-Alta | Genera flakiness y deuda de mantenimiento; fallos observables |

### 1. Falsos positivos 🔴

Tres líneas hacen que la suite marque **PASSED** aunque el sistema esté roto:

- `assert "Transfer" in toast or "Success"`
- `assert resp.status_code == 200 or 201`
- `try: assert ... except Exception: print(...)`

**Riesgo:** el quality gate de CI/CD miente y deja pasar regresiones a producción.

#### A) Toast en UI

Código auditado (junior):

```python
assert "Transfer" in toast or "Success"
```

`in` gana a `or` → se evalúa `("Transfer" in toast) or "Success"`.  
El string `"Success"` siempre es verdadero → **PASSED** aunque el toast diga error.

#### B) Código HTTP en API

Código auditado (junior):

```python
assert resp.status_code == 200 or 201
```

`==` gana a `or` → `(status == 200) or 201`.  
El entero `201` siempre es verdadero → un `500` también da **PASSED**.

#### C) Excepción silenciada

Código auditado (junior):

```python
try:
    assert resp.status_code == 204
except Exception as e:
    print(f"Warning during cleanup: {e}")
```

`AssertionError` hereda de `Exception`. El `except` traga el fallo y solo imprime → **PASSED**.

**Cómo quedó en el Reto 2 (`e2e/`):**

```typescript
await transferUtils.expectSuccess(); // toast real, sin "or" tramposo
expect(response.status()).toBe(201); // código HTTP exacto
// sin try/catch alrededor de expect / assert
```

Archivos: [`e2e/utils/transfer-utils.ts`](e2e/utils/transfer-utils.ts), [`e2e/tests/api/transfers-api.spec.ts`](e2e/tests/api/transfers-api.spec.ts).

### 2. Credenciales hardcodeadas y TLS desactivado 🔴

- Token JWT estático y usuario/contraseña en el código.
- `verify=False` apaga la validación TLS.

**Riesgo:** secretos en Git y MitM invisible en QA.

**Cómo quedó en el Reto 2 (`e2e/`):** `BASE_URL` desde `.env`, JWT con `loginAndGetToken` en runtime, TLS activo (sin `ignoreHTTPSErrors`).

Archivos: [`e2e/config/settings.ts`](e2e/config/settings.ts), [`e2e/.env.example`](e2e/.env.example), [`e2e/utils/api-client.ts`](e2e/utils/api-client.ts).

### 3. Estado global mutable y pruebas acopladas 🟠

`playwright`, `browser`, `page` y `created_tx_id` globales. `test_03` depende de `test_02`. El navegador no se cierra.

**Riesgo:** no se puede paralelizar; orden frágil; fugas de Chromium en CI.

**Cómo quedó en el Reto 2 (`e2e/`):** fixtures por prueba con usuarios/cuentas UUID; `page` / `request` de Playwright; cero estado compartido.

Archivos: [`e2e/fixtures/test-fixtures.ts`](e2e/fixtures/test-fixtures.ts), [`e2e/utils/db.ts`](e2e/utils/db.ts).

### 4. Uso de `float` para dinero y aserción frágil 🟠

```python
assert float(latest["amount"]) + float(fee_from(latest)) == 100.25
```

Problemas: precisión binaria, `data[0]` sin filtrar, total hardcodeado.

**Cómo quedó en el Reto 2 (`e2e/`):** Decimal con `ROUND_HALF_EVEN` y verificación en SQLite.

```typescript
const expectedFee = calculateTransferFee(amount, feeRate);
expect(toDecimal(body.fee).equals(expectedFee)).toBe(true);
```

Fuente SUT: [`app/money.py`](app/money.py). Espejo en tests: [`e2e/utils/money.ts`](e2e/utils/money.ts). Spec: [`e2e/tests/api/transfers-api.spec.ts`](e2e/tests/api/transfers-api.spec.ts).

### 5. XPaths absolutos y esperas fijas (`wait_for_timeout`) 🟡

- `xpath=/html/body/div[1]/form/...` se rompe con cualquier cambio de HTML.
- `wait_for_timeout(5000)` genera flakiness y tiempos muertos.

**Cómo quedó en el Reto 2 (`e2e/`):** POM de dos capas (`pages/` locators + `utils/` acciones), `getByTestId`, auto-waiting con `expect(...)`.

```typescript
await loginUtils.loginAndWaitForPortal(username, password);
await transferUtils.submitTransfer(fromAccount, toAccount, amount, currency);
await transferUtils.expectSuccess();
```

Archivos: [`e2e/pages/`](e2e/pages/), [`e2e/utils/transfer-utils.ts`](e2e/utils/transfer-utils.ts), [`e2e/tests/transfers/transfers-ui.spec.ts`](e2e/tests/transfers/transfers-ui.spec.ts).

---

## Trazabilidad (Reto 1 → Reto 2)

| Hallazgo  | Solución en `e2e/`                                              | Dónde mirar                                                                            |
| :-------: | :-------------------------------------------------------------- | :------------------------------------------------------------------------------------- |
| **#1** 🔴 | `expectSuccess` / `expectError`, status exacto, sin `try/catch` | `e2e/utils/transfer-utils.ts`, `e2e/tests/api/transfers-api.spec.ts`                   |
| **#2** 🔴 | `.env` + `loginAndGetToken` + TLS activo                        | `e2e/config/settings.ts`, `e2e/utils/api-client.ts`, `e2e/.env.example`                |
| **#3** 🟠 | Fixtures UUID, cero globales                                    | `e2e/fixtures/test-fixtures.ts`, `e2e/utils/db.ts`                                     |
| **#4** 🟠 | Decimal.js (`ROUND_HALF_EVEN`) + SQLite                         | `e2e/utils/money.ts` (espejo de `app/money.py`), `e2e/tests/api/transfers-api.spec.ts` |
| **#5** 🟡 | POM (`pages/` + `utils/`), `getByTestId`, auto-waiting          | `e2e/pages/`, `e2e/utils/`, `e2e/tests/transfers/transfers-ui.spec.ts`                 |

Además, el AI Harness Gate (`scripts/ai_harness_gate.py` + `tests/unit/test_harness_rules.py`) detecta estos anti-patrones para que no vuelvan a entrar al repo.
