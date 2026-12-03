import { test, expect } from "../../fixtures/test-fixtures";
import { getSettings } from "../../config/settings";
import {
  calculateTransferFee,
  quantizeMoney,
  toDecimal,
} from "../../utils/money";

/**
 * Suite E2E UI — Portal de Transferencias (Reto 2).
 *
 * 1. Login + transferencia exitosa con saldo e historial.
 * 2. Validaciones de negocio (misma cuenta, montos inválidos).
 * 3. Resiliencia con page.route: HTTP 500 sin falso éxito.
 */

const settings = getSettings();
const belowMin = toDecimal(settings.transferMinAmount).minus("0.01").toFixed(2);
const aboveMax = toDecimal(settings.transferMaxAmount).plus("0.01").toFixed(2);

test.describe("Transferencias UI", () => {
  test(
    "login y transferencia exitosa actualizan el saldo e historial",
    { tag: "@smoke" },
    async ({ authenticatedTransferUtils, uniqueTransferActors }) => {
      const source = uniqueTransferActors.sender.accounts[0];
      const destination = uniqueTransferActors.recipient.accounts[0];
      const amount = toDecimal("250.50");
      const fee = calculateTransferFee(amount, settings.transferFeeRate);
      const expectedBalance = quantizeMoney(
        source.balance.minus(amount).minus(fee),
      );

      await authenticatedTransferUtils.selectFromAccount(source.accountId);
      await authenticatedTransferUtils.expectBalance(source.balance);

      await authenticatedTransferUtils.submitTransfer(
        source.accountId,
        destination.accountId,
        amount.toFixed(2),
        source.currency,
      );

      await authenticatedTransferUtils.expectSuccess();
      await authenticatedTransferUtils.expectBalance(expectedBalance);
      await authenticatedTransferUtils.expectCompletedTransfer(
        destination.accountId,
        "250.50",
      );
    },
  );

  test("validaciones de negocio muestran error y no alteran el saldo", async ({
    authenticatedTransferUtils,
    uniqueTransferActors,
  }) => {
    const source = uniqueTransferActors.sender.accounts[0];
    const recipient = uniqueTransferActors.recipient.accounts[0].accountId;

    const invalidCases = [
      { toAccount: source.accountId, amount: "100.00" },
      { toAccount: recipient, amount: belowMin },
      { toAccount: recipient, amount: aboveMax },
    ];

    for (const invalidCase of invalidCases) {
      await authenticatedTransferUtils.submitTransfer(
        source.accountId,
        invalidCase.toAccount,
        invalidCase.amount,
        source.currency,
      );
      await authenticatedTransferUtils.expectError();
      await authenticatedTransferUtils.expectBalance(source.balance);
      await authenticatedTransferUtils.expectSubmitEnabled();
    }
  });

  test("error HTTP 500 en transfers muestra toast de error y no bloquea el formulario", async ({
    authenticatedTransferUtils,
    uniqueTransferActors,
  }) => {
    const source = uniqueTransferActors.sender.accounts[0];
    const destination = uniqueTransferActors.recipient.accounts[0];

    await authenticatedTransferUtils.installTransferErrorRoute(500);

    await authenticatedTransferUtils.submitTransfer(
      source.accountId,
      destination.accountId,
      "10.00",
      source.currency,
    );

    await authenticatedTransferUtils.expectError();
    await authenticatedTransferUtils.expectSubmitEnabled();
    await authenticatedTransferUtils.expectBalance(source.balance);

    await authenticatedTransferUtils.uninstallTransferErrorRoute();
  });

  test("acceso no autenticado a /transfers redirige al login", async ({
    page,
  }) => {
    await page.goto("/transfers");
    await expect(page).toHaveURL(/\/login/);
  });
});
