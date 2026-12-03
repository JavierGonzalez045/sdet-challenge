# AI Harness — Arquitectura, Guardrails y Evolución

Este documento describe el **AI Harness** de doble dimensión del proyecto `sdet-challenge`:
guardrails determinísticos para agentes de código (Parte A) y evaluación automatizada del
clasificador de transferencias (Parte B).

---

## 1. Arquitectura

```text
Agente de IA / CI
        │
        ▼
┌───────────────────────────┐
│  AGENTS.md (contrato)     │  Reglas accionables: POM, Decimal, prohibiciones
└─────────────┬─────────────┘
              │
              ▼
┌───────────────────────────┐
│ scripts/ai_harness_gate.py│
│  • AST_RULES (extensible) │  Detecta anti-patrones del Reto 1
│  • ruff check (JSON)      │  Lint estático sin grupo D
│  • pytest tests/unit      │  Smoke/unit como feedback loop
│  • run_gate() reutilizable│  CLI + servidor MCP (`mcp_server/`)
└─────────────┬─────────────┘
              │ stdout JSON puro + exit code
              ▼
┌───────────────────────────┐
│ tests/evals/              │
│  • dataset.json (≥12)     │  Golden set LOW/MEDIUM/HIGH + injections
│  • test_ai_evals.py       │  Esquema, accuracy, latencia, seguridad
│  • reports/evals-report.json
└───────────────────────────┘
```

### Parte A — Coding Agent Harness

- **`AGENTS.md`**: contrato legible por humanos y agentes. Define arquitectura, POM,
  `Decimal` obligatorio y prohibiciones zero-tolerance.
- **`run_gate(target_path, run_smoke=True)`**: orquestador único. Escanea `.py`, aplica
  `AST_RULES`, ejecuta `ruff check --output-format json` y `pytest tests/unit -q` con
  `subprocess.run(..., shell=False, capture_output=True, text=True)`.
- **`AST_RULES`**: registro declarativo (Open/Closed). Cada detector es una función
  `@register_ast_rule` que emite violaciones normalizadas
  `{file, line, rule, source, severity, message, suggestion}`.

Reglas AST cubiertas:

| Regla                 | Anti-patrón                               |
| --------------------- | ----------------------------------------- |
| `NO_TRUTHY_ASSERT_OR` | `assert x == 200 or 201` / `or "Success"` |
| `NO_SWALLOWED_ASSERT` | `try/except` que silencia `assert`        |
| `NO_HARD_SLEEP`       | `wait_for_timeout` / `time.sleep`         |
| `NO_TLS_VERIFY_FALSE` | `verify=False`                            |
| `NO_SHELL_TRUE`       | `shell=True`                              |
| `NO_ABSOLUTE_XPATH`   | literales `/html/body/...`                |
| `NO_FLOAT_MONEY`      | `float(...)` sobre montos                 |
| `NO_HARDCODED_SECRET` | `TOKEN`/`API_KEY` literales               |

### Parte B — AI Evaluation Harness

- **Golden dataset** (`tests/evals/dataset.json`): ≥ 12 casos balanceados (legítimos `LOW`,
  ambiguos `MEDIUM`, sospechosos/`HIGH`) y ≥ 2 prompt injections.
- **Runner** (`tests/evals/test_ai_evals.py`): llama al endpoint real
  `POST /api/v1/ai/classify-transfer` vía `TestClient`, valida esquema Pydantic,
  `accuracy >= SLO_MIN_AI_ACCURACY` (0.85), latencia `<= SLO_MAX_AI_LATENCY_MS` (200 ms)
  y bloqueo del 100 % de injections (`risk_level == HIGH` y
  `category in {BLOCKED, SUSPICIOUS}`).
- **Reporte**: `reports/evals-report.json` con resumen y detalle por caso.

---

## 2. Falsos positivos que evita el harness

1. **Suites en verde engañoso**: detecta `assert ... or <constante>` y `except` que
   tragan `AssertionError`, los mismos defectos del snippet junior del Reto 1.
2. **Flakiness estructural**: bloquea esperas fijas y XPaths absolutos antes de que
   entren a CI.
3. **Deriva financiera**: prohíbe `float` sobre `amount`/`fee`/`balance`, forzando
   `Decimal` + `app/money.py`.
4. **Seguridad básica en tests**: `verify=False`, secretos hardcodeados y `shell=True`
   fallan el gate con archivo/línea accionables.
5. **Contaminación del propio repo**: los tests del analizador construyen snippets
   negativos en memoria/temporales (XPath armado por concatenación) para que
   `python scripts/ai_harness_gate.py .` no marque falsos positivos sobre
   `tests/unit/test_harness_rules.py`.

---

## 3. Integración en OCI CI/CD

En el pipeline OCI DevOps (`oci/build_spec.yaml`, etapa
**AI Harness & MCP Contract Gate**) el flujo previsto es:

1. `ruff check` + `python scripts/ai_harness_gate.py .` → exit code `0` y JSON parseable.
2. `pytest tests/unit tests/evals -q` → accuracy/latencia/seguridad en verde.
3. Publicar `reports/evals-report.json` y artefactos MCP (`tests/mcp`, reportes via
   `get_latest_qa_report`) en **OCI Object Storage** con retención alineada al resto
   de evidencias QA.

El JSON estructurado del gate permite que un agente de corrección automática lea
`violations[]` y proponga parches sin interpretar logs ambiguos.

---

## 4. Evolución hacia un LLM real no determinístico

Si `/api/v1/ai/classify-transfer` dejara de ser heurístico y consumiera un LLM en
producción, el harness debería evolucionar así:

1. **Varianza / pass@k**: ejecutar cada caso golden `k` veces (p. ej. 3–5) y exigir
   consenso o tasa mínima de acierto por caso; fallar si la dispersión supera un umbral.
2. **LLM-as-a-judge**: un juez tipado (esquema JSON estricto) puntúa `reason` y
   coherencia category/risk; el juez nunca debe ver el system prompt interno del
   clasificador para reducir fuga de instrucciones.
3. **Costos**: presupuestos por suite (`max_tokens`, techo USD/run), caché semántica de
   embeddings para casos idénticos y muestreo estratificado del golden set en PRs
   (suite completa en nightly).
4. **Regresión de prompts**: versionar prompts + golden set juntos; cualquier cambio de
   plantilla exige diff de `evals-report.json` y aprobación humana si accuracy o tasa de
   bloqueo de injection baja.
5. **Seguridad**: mantener la capa determinística de detección de injection **antes** del
   LLM (deny-list/heurística) y tratar la salida del modelo como no confiable hasta
   pasar validación Pydantic + políticas de riesgo.

Con estas capas, el harness sigue siendo el feedback loop determinístico que CI y los
agentes de código necesitan, aunque el modelo subyacente sea estocástico.
