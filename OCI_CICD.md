# Arquitectura CI/CD en Oracle Cloud Infrastructure

Documento de diseño para ejecutar el portal SDET (`sdet-challenge`) en OCI de forma
reproducible, sin secretos estáticos y con evidencia retenida. Complementa
`oci/build_spec.yaml` y `scripts/docker_qa.py`.

## 1. Secretos: Vault, Dynamic Groups e Instance Principals

- **OCI Vault** almacena `JWT_SECRET_KEY`, credenciales de OCIR (si no se usa
  resource principal) y cualquier token de notificación. El `build_spec` solo
  referencia OCIDs en `env.vaultVariables`; nunca literales en el repo.
- Un **Dynamic Group** agrupa build runners / compute de QA
  (`resource.type='devopsbuildpipeline'`, instancias etiquetadas `role=qa-runner`).
- Políticas IAM otorgan a ese grupo `read secret-bundles`, `push/pull` en
  **OCIR** y escritura en el bucket de reportes.
- Los runners autentican con **Instance Principals** (o resource principals del
  servicio DevOps): cero claves API en variables planas ni en imágenes Docker.

## 2. Red: VCN, subredes privadas y TLS real

```text
Internet → API Gateway / LB (TLS) → subred privada QA
                ↘ Bastion (sesión, sin puerto 22 público)
Service Gateway → OCIR + Object Storage (sin NAT obligatorio)
```

- **VCN** dedicada con subred privada para runners y para el SUT de integración.
- Salida a OCIR y Object Storage por **Service Gateway**; administración
  humana vía **Bastion** o VPN, no con nodos públicos.
- Clientes HTTP de pruebas (`httpx`, Locust, Playwright) usan TLS válido hacia
  frontends internos/públicos; **prohibido `verify=False`**. Certificados vía
  OCI Certificates o ACME interno.

## 3. Artefactos: Object Storage y retención

| Artefacto | Prefijo típico | Retención |
|---|---|---|
| JUnit / summaries JSON | `reports/junit/`, `reports/summary/` | 90 días |
| HTML Locust / Playwright | `reports/html/` | 30 días |
| Traces / videos / screenshots on-failure | `reports/traces/` | 14 días (más pesados) |

- El stage **Publish Artifacts** del `build_spec` genera `artifacts/qa-reports.tar.gz`
  y publica la imagen en **OCIR** (`<region>.ocir.io/<namespace>/sdet-challenge:<build>`).
- Una **Lifecycle Policy** del bucket aplica caducidad por prefijo; versionado
  opcional solo en summaries de release.
- Metadatos mínimos: `build_run_id`, commit SHA, perfil Locust (`LOAD_PROFILE`).

## 4. Anti-flakiness y escala en OCI Compute

- **Determinismo:** misma imagen `sdet-challenge`, volumen SQLite aislado por
  corrida (no reutilizar WAL entre pipelines), seed UUID por test.
- **Paralelización:** sharding Playwright por file/project (`--shard=i/n`) en N
  shapes de Compute; un Chromium por worker; `ipc=host` en contenedores UI.
- **Estabilidad:** auto-waiting (cero `waitForTimeout`); traces solo en fallo;
  cuarentena de flaky con ticket, no reintento ciego infinito.
- **Carga:** Locust smoke (`LOAD_PROFILE=smoke`) en cada PR; perfil `default` en
  nightly sobre shapes mayores; SLO gate (`p95`, error rate, integridad SQLite)
  falla el pipeline si se viola.
- **Escala a cientos de pruebas:** cola DevOps → pool de runners en subred
  privada; cache de capas OCIR; artefactos asíncronos a Object Storage para no
  bloquear el build runner.

## Operación local ↔ OCI

Local: `python scripts/docker_qa.py prepare` y `run all` (Compose + volumen
`sqlite_data` + `./reports`). OCI: el Managed Build ejecuta las **6 etapas** del
`build_spec` con los mismos verbos, inyectando secretos desde Vault y publicando
imagen/reportes en OCIR y Object Storage.
