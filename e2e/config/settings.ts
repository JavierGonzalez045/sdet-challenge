import path from "node:path";

/**
 * Configuración centralizada de la suite Playwright.
 * Límites de negocio y rutas desde variables de entorno — nunca hardcodear en specs.
 */
export type E2ESettings = {
  /** URL base del SUT (sin slash final). */
  baseUrl: string;
  /** Ruta absoluta al SQLite compartido con el SUT. */
  databasePath: string;
  /** Monto mínimo permitido por transferencia. */
  transferMinAmount: string;
  /** Monto máximo permitido por transferencia. */
  transferMaxAmount: string;
  /** Tasa de comisión (ej. `"0.0015"` = 0.15 %). */
  transferFeeRate: string;
  /** Contraseña para usuarios UUID sembrados por fixtures. */
  defaultTestPassword: string;
};

const REPO_ROOT = path.resolve(__dirname, "../..");

/**
 * Intérprete del `.venv` que crea el setup.
 * En Windows es `Scripts/python.exe`; en macOS y Linux, `bin/python`.
 *
 * @returns Ruta absoluta al ejecutable de Python del entorno virtual.
 */
export function venvPythonPath(): string {
  const relative =
    process.platform === "win32"
      ? path.join(".venv", "Scripts", "python.exe")
      : path.join(".venv", "bin", "python");
  return path.resolve(REPO_ROOT, relative);
}

/**
 * Resuelve una ruta relativa al root del repositorio (no a `e2e/`).
 *
 * @param relativeOrAbsolute - Ruta leída del entorno.
 */
function resolveRepoPath(relativeOrAbsolute: string) {
  if (path.isAbsolute(relativeOrAbsolute)) {
    return relativeOrAbsolute;
  }
  return path.resolve(REPO_ROOT, relativeOrAbsolute);
}

/**
 * Carga la configuración E2E desde `process.env`.
 */
export function getSettings(): E2ESettings {
  return {
    baseUrl: (process.env.BASE_URL ?? "http://localhost:8000").replace(
      /\/$/,
      "",
    ),
    databasePath: resolveRepoPath(
      process.env.DATABASE_PATH ?? "./data/sdet_challenge.db",
    ),
    transferMinAmount: process.env.TRANSFER_MIN_AMOUNT ?? "1.00",
    transferMaxAmount: process.env.TRANSFER_MAX_AMOUNT ?? "50000.00",
    transferFeeRate: process.env.TRANSFER_FEE_RATE ?? "0.0015",
    defaultTestPassword: process.env.E2E_TEST_PASSWORD ?? "TestPass-123!",
  };
}
