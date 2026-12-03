import { Page, expect } from "@playwright/test";
import Decimal from "decimal.js";
import { TransfersPage } from "../pages/transfers-page";
import { formatUiAmount } from "./money";

/**
 * Acciones de alto nivel del portal de transferencias.
 * Orquesta TransfersPage sin exponer locators en los specs.
 */
export class TransferUtils {
  readonly page: Page;
  readonly transfersPage: TransfersPage;

  /**
   * @param page - Página de Playwright aislada por prueba.
   */
  constructor(page: Page) {
    this.page = page;
    this.transfersPage = new TransfersPage(page);
  }

  /** Espera a que el formulario esté listo. */
  async waitUntilReady() {
    await expect(this.transfersPage.fromAccountSelect).toBeVisible();
    await expect(this.transfersPage.submitTransferButton).toBeEnabled();
  }

  /**
   * Selecciona la cuenta origen y espera el saldo.
   *
   * @param accountId - Identificador de la cuenta origen.
   */
  async selectFromAccount(accountId: string) {
    await this.transfersPage.fromAccountSelect.selectOption(accountId);
    await expect(this.transfersPage.balanceAccountId).toHaveText(accountId);
  }

  /**
   * Completa y envía el formulario de transferencia.
   *
   * @param fromAccount - Cuenta origen.
   * @param toAccount - Cuenta destino.
   * @param amount - Monto como string decimal (ej. `"250.50"`).
   * @param currency - Moneda ISO-4217 (ej. `"DOP"`).
   */
  async submitTransfer(
    fromAccount: string,
    toAccount: string,
    amount: string,
    currency: string,
  ) {
    await this.selectFromAccount(fromAccount);
    await this.transfersPage.toAccountInput.fill(toAccount);
    await this.transfersPage.amountInput.fill(amount);
    await this.transfersPage.currencySelect.selectOption(currency);
    await this.transfersPage.submitTransferButton.click();
  }

  /** Toast de éxito visible y sin toast de error. */
  async expectSuccess() {
    await expect(this.transfersPage.successToast).toBeVisible();
    await expect(this.transfersPage.errorToast).not.toBeVisible();
  }

  /** Toast de error visible y sin toast de éxito (sin falsos positivos). */
  async expectError() {
    await expect(this.transfersPage.errorToast).toBeVisible();
    await expect(this.transfersPage.successToast).not.toBeVisible();
  }

  /**
   * Verifica el saldo mostrado en formato UI.
   *
   * @param balance - Decimal o string del saldo esperado.
   */
  async expectBalance(balance: string | Decimal) {
    await expect(this.transfersPage.balanceDisplay).toHaveText(
      formatUiAmount(balance),
    );
  }

  /** Verifica que el botón de envío esté habilitado. */
  async expectSubmitEnabled() {
    await expect(this.transfersPage.submitTransferButton).toBeEnabled();
  }

  /**
   * Verifica historial con transferencia COMPLETED.
   *
   * @param toAccount - Cuenta destino en el historial.
   * @param amount - Monto esperado (ej. `"250.50"`).
   */
  async expectCompletedTransfer(toAccount: string, amount: string) {
    await expect(this.transfersPage.transfersHistory).toContainText(toAccount);
    await expect(this.transfersPage.transfersHistory).toContainText(amount);
    await expect(this.transfersPage.transfersHistory).toContainText(
      "COMPLETED",
    );
  }

  /**
   * Intercepta `POST /api/v1/transfers` y fuerza un error HTTP.
   *
   * @param status - Código HTTP a devolver (por defecto `500`).
   */
  async installTransferErrorRoute(status = 500) {
    await this.page.route("**/api/v1/transfers", async (route) => {
      if (route.request().method() !== "POST") {
        await route.continue();
        return;
      }
      await route.fulfill({
        status,
        contentType: "application/json",
        body: JSON.stringify({ detail: "Internal Server Error simulado" }),
      });
    });
  }

  /** Elimina el interceptor de transferencias. */
  async uninstallTransferErrorRoute() {
    await this.page.unroute("**/api/v1/transfers");
  }
}
