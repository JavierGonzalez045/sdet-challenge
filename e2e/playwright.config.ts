import path from "node:path";
import { defineConfig, devices } from "@playwright/test";
import dotenv from "dotenv";
import { venvPythonPath } from "./config/settings";

/**
 * Configuración de Playwright para la suite E2E/API del Portal de Transferencias.
 *
 * - Trace y screenshot **solo en fallo** (evidencia para CI/CD).
 * - Reportes HTML + JUnit XML en `../reports/`.
 * - Arranque automático del SUT si `/health` no responde.
 *
 * @see https://playwright.dev/docs/test-configuration
 * @see e2e/.env.example
 */

dotenv.config({ path: path.resolve(__dirname, ".env") });
dotenv.config({ path: path.resolve(__dirname, "../.env") });

const BASE_URL = (process.env["BASE_URL"] ?? "http://localhost:8000").replace(
  /\/$/,
  "",
);
const SUT_PORT = new URL(BASE_URL).port || "8000";
const REPO_ROOT = path.resolve(__dirname, "..");
const PYTHON = venvPythonPath();

export default defineConfig({
  testDir: "./tests",
  fullyParallel: true,
  forbidOnly: !!process.env["CI"],
  retries: process.env["CI"] ? 2 : 0,
  workers: process.env["CI"] ? 2 : undefined,
  timeout: 60_000,

  outputDir: "../reports/test-results",

  reporter: [
    ["list"],
    ["html", { outputFolder: "../reports/playwright-html", open: "never" }],
    ["junit", { outputFile: "../reports/playwright-junit.xml" }],
  ],

  use: {
    baseURL: BASE_URL,
    /* Captura screenshot y trace solo cuando falla — evidencia para CI/CD */
    screenshot: "only-on-failure",
    video: "retain-on-failure",
    trace: "retain-on-failure",
  },

  /* Chromium es el navegador de CI; firefox/webkit opcionales vía --project */
  projects: [
    {
      name: "chromium",
      use: { ...devices["Desktop Chrome"] },
    },
  ],

  /*
   * Arranque local del SUT vía `python -m app`. Ese comando cierra antes
   * cualquier Uvicorn que ya escuche el puerto, para no reutilizar código viejo.
   * En Docker Compose el servicio `sut` ya está healthy: fijar
   * PLAYWRIGHT_REUSE_SUT=1 para no invocar webServer.
   */
  ...(process.env["PLAYWRIGHT_REUSE_SUT"] === "1"
    ? {}
    : {
        webServer: {
          command: `"${PYTHON}" -m app --host 127.0.0.1 --port ${SUT_PORT} --no-browser`,
          cwd: REPO_ROOT,
          url: `${BASE_URL}/health`,
          reuseExistingServer: false,
          timeout: 60_000,
        },
      }),
});

