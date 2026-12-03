# MCP — Arquitectura, Transporte y Seguridad

Este documento describe el servidor **Model Context Protocol (MCP)** de QA del
proyecto `sdet-challenge`: Tools tipadas de mínimo privilegio, Resources de solo
lectura, transporte local vs remoto en OCI e integración segura en el flujo SDET.

---

## 1. Tools, Resources y Prompts

| Concepto     | Qué es                                                                                     | Cuándo usarlo                                                                 |
| ------------ | ------------------------------------------------------------------------------------------ | ----------------------------------------------------------------------------- |
| **Tool**     | Acción con efectos controlados o consulta acotada. Tiene esquema de entrada/salida tipado. | Ejecutar el AI Harness Gate, inspeccionar una cuenta o resumir un reporte.    |
| **Resource** | Contenido de solo lectura direccionable por URI. No muta estado.                           | Exponer `AGENTS.md` o los SLOs vigentes como contexto estable para el agente. |
| **Prompt**   | Plantilla reutilizable de instrucciones (no implementada aquí).                            | Guiar flujos conversacionales tipados (triage, checklist de release).         |

Diferencias prácticas:

- Una **Tool** puede fallar, validar inputs y devolver JSON estructurado (`ok`/`error`).
- Un **Resource** no recibe argumentos de negocio: el cliente solo lee `qa://...`.
- Un **Prompt** no ejecuta código; reduce varianza al estandarizar la instrucción al LLM.

En este servidor:

| Tipo     | Identificador              | Privilegio                                                       |
| -------- | -------------------------- | ---------------------------------------------------------------- |
| Tool     | `run_ai_harness_gate`      | Lectura + ejecución acotada de `run_gate()` dentro del workspace |
| Tool     | `inspect_account_readonly` | Solo lectura SQLite (`mode=ro`, queries `?`)                     |
| Tool     | `get_latest_qa_report`     | Solo lectura de `reports/`                                       |
| Resource | `qa://rules/agents`        | Solo lectura de `AGENTS.md`                                      |
| Resource | `qa://config/slos`         | Solo lectura de SLOs desde `tests/config.py`                     |

---

## 2. `stdio` vs Streamable HTTP y arquitectura segura en OCI

### Transporte local: `stdio`

- El cliente (Cursor / Claude Desktop) lanza `python mcp_server/qa_mcp_server.py`.
- Comunicación por stdin/stdout del proceso hijo; sin puerto de red.
- Ideal para desarrollo local y CI en el mismo host que el workspace.
- Configuración de ejemplo: `mcp_server/mcp.example.json`.

### Transporte remoto: Streamable HTTP

- El servidor escucha HTTP (sesión MCP sobre stream) detrás de un ingress.
- Necesario cuando runners OCI o agentes remotos no comparten filesystem local.
- Expone superficie de red: exige autenticación, autorización y red privada.

### Arquitectura segura en OCI (remoto)

1. **Autenticación:** OAuth2/OIDC (Identity Domains) o **mTLS** entre cliente y servidor MCP.
2. **Autorización:** scopes por Tool (`gate:run`, `account:read`, `reports:read`); denegar por defecto.
3. **Secretos:** **OCI Vault** + Instance Principals / Dynamic Groups; cero claves estáticas en env planos.
4. **Red:** servidor MCP en **subred privada** de la VCN; acceso vía Service Gateway / Bastion; sin IP pública.
5. **Datos:** SQLite y `reports/` en volúmenes o Object Storage con políticas de retención; Tools solo lectura.

En local este reto usa **stdio** (cero exposición de red). El mismo código de Tools/Resources
se reutiliza detrás de Streamable HTTP cuando el despliegue OCI lo requiera.

---

## 3. Integración de MCPs existentes en el flujo SDET

### Playwright MCP

- Útil para exploración de selectores, regeneración de POM y diagnóstico visual.
- Mitigación: limitar a entornos QA; no permitir navegación a orígenes no allowlisteados;
  revisar diffs de locators antes de merge (el AI Harness Gate sigue bloqueando XPaths absolutos).

### DB / Jira MCP

- Acelera triage: leer defectos, enlazar evidencias (`reports/test-results/`) y consultar saldos.
- Mitigación: **solo lectura** en BD (como `inspect_account_readonly`); en Jira, scopes
  `read:issue` / comentarios acotados; nunca tokens con admin global.

### Riesgos y controles

| Riesgo                        | Mitigación en este diseño                                                                                                                             |
| ----------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Path traversal**            | `Path.resolve().is_relative_to(WORKSPACE_ROOT)` antes de `run_gate()`                                                                                 |
| **SQL injection**             | Regex estricto de `account_id` + placeholders `?`                                                                                                     |
| **Mutación accidental**       | SQLite `?mode=ro`; Tools no exponen escritura                                                                                                         |
| **`shell=True` / RCE**        | Gate y MCP usan `subprocess` con `shell=False`; test AST lo verifica                                                                                  |
| **Indirect prompt injection** | Tratar salidas de Tools/Resources como datos no confiables; no concatenarlas como instrucciones del sistema sin sanitizar; preferir JSON estructurado |
| **Exceso de privilegios**     | Tres Tools mínimas, Resources de lectura, sin shell arbitrario ni SQL libre                                                                           |

Flujo SDET típico con este MCP:

1. El agente lee `qa://rules/agents` y `qa://config/slos`.
2. Ejecuta `run_ai_harness_gate(".")` y corrige violaciones reportadas.
3. Ante un fallo de transferencia, llama `inspect_account_readonly` y `get_latest_qa_report`.
4. Publica evidencias; no solicita Tools con escritura ni comandos de sistema.
