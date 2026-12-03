import { randomUUID } from "node:crypto";
import { test, expect } from "../../fixtures/test-fixtures";
import { getSettings } from "../../config/settings";
import { loginAndGetToken, postTransfer } from "../../utils/api-client";
import {
  countTransfers,
  fetchLatestTransfer,
  getBalanceCents,
} from "../../utils/db";
import {
  calculateTransferFee,
  centsToDecimal,
  decimalToCents,
  quantizeMoney,
  toDecimal,
} from "../../utils/money";

/**
 * Suite API + verificación real en SQLite (Reto 2).
 *
 * 1. Happy path: HTTP 201, fee Decimal y saldos en SQLite.
 * 2. Bordes: mínimo, máximo, misma cuenta, monedas distintas.
 * 3. Idempotencia: replay y conflicto 409.
 * 4. Autorización: 401 / 403.
 * 5. Concurrencia: 201+409 y saldo final 0.00.
 */

const settings = getSettings();
const belowMin = toDecimal(settings.transferMinAmount).minus("0.01").toFixed(2);
const aboveMax = toDecimal(settings.transferMaxAmount).plus("0.01").toFixed(2);

const edgeCases = [
  {
    amount: belowMin,
    toAccountMode: "recipient",
    currency: "DOP",
    expectedStatus: 400,
  },
  {
    amount: aboveMax,
    toAccountMode: "recipient",
    currency: "DOP",
    expectedStatus: 400,
  },
  {
    amount: "100.00",
    toAccountMode: "same",
    currency: "DOP",
    expectedStatus: 400,
  },
  {
    amount: "100.00",
    toAccountMode: "recipient",
    currency: "USD",
    expectedStatus: 400,
  },
];

test.describe("Transferencias API + SQLite", () => {
  test(
    "happy path: fee Decimal y saldos persistidos en SQLite",
    { tag: "@smoke" },
    async ({ request, uniqueTransferActors }) => {
      const fromAccount = uniqueTransferActors.sender.accounts[0].accountId;
      const toAccount = uniqueTransferActors.recipient.accounts[0].accountId;
      const amount = toDecimal("250.50");
      const expectedFee = calculateTransferFee(
        amount,
        settings.transferFeeRate,
      );
      const expectedTotal = quantizeMoney(amount.plus(expectedFee));

      const sourceBefore = getBalanceCents(fromAccount);
      const destBefore = getBalanceCents(toAccount);
      const token = await loginAndGetToken(
        request,
        uniqueTransferActors.sender.username,
        uniqueTransferActors.sender.password,
      );

      const response = await postTransfer(
        request,
        token,
        fromAccount,
        toAccount,
        amount.toFixed(2),
        "DOP",
      );

      expect(response.status(), await response.text()).toBe(201);
      const body = await response.json();
      expect(toDecimal(body.amount).equals(amount)).toBe(true);
      expect(toDecimal(body.fee).equals(expectedFee)).toBe(true);
      expect(toDecimal(body.total_debited).equals(expectedTotal)).toBe(true);
      expect(body.status).toBe("COMPLETED");

      expect(getBalanceCents(fromAccount)).toBe(
        sourceBefore - decimalToCents(expectedTotal),
      );
      expect(getBalanceCents(toAccount)).toBe(
        destBefore + decimalToCents(amount),
      );
      expect(countTransfers(fromAccount)).toBe(1);

      const row = fetchLatestTransfer(fromAccount);
      expect(toDecimal(row.amount).equals(amount)).toBe(true);
      expect(toDecimal(row.fee).equals(expectedFee)).toBe(true);
      expect(toDecimal(row.total_debited).equals(expectedTotal)).toBe(true);
      expect(row.currency).toBe("DOP");
      expect(row.status).toBe("COMPLETED");
    },
  );

  for (const edge of edgeCases) {
    test(`borde: amount=${edge.amount} mode=${edge.toAccountMode} currency=${edge.currency} → ${edge.expectedStatus}`, async ({
      request,
      uniqueTransferActors,
    }) => {
      const fromAccount = uniqueTransferActors.sender.accounts[0].accountId;
      const recipientAccount =
        uniqueTransferActors.recipient.accounts[0].accountId;
      const toAccount =
        edge.toAccountMode === "same" ? fromAccount : recipientAccount;

      const sourceBefore = getBalanceCents(fromAccount);
      const destBefore = getBalanceCents(recipientAccount);
      const token = await loginAndGetToken(
        request,
        uniqueTransferActors.sender.username,
        uniqueTransferActors.sender.password,
      );

      const response = await postTransfer(
        request,
        token,
        fromAccount,
        toAccount,
        edge.amount,
        edge.currency,
      );

      expect(response.status(), await response.text()).toBe(
        edge.expectedStatus,
      );
      expect(getBalanceCents(fromAccount)).toBe(sourceBefore);
      expect(getBalanceCents(recipientAccount)).toBe(destBefore);
      expect(countTransfers(fromAccount)).toBe(0);
    });
  }

  test("idempotencia: replay y conflicto 409", async ({
    request,
    uniqueTransferActors,
  }) => {
    const fromAccount = uniqueTransferActors.sender.accounts[0].accountId;
    const toAccount = uniqueTransferActors.recipient.accounts[0].accountId;
    const amount = toDecimal("100.00");
    const expectedFee = calculateTransferFee(amount, settings.transferFeeRate);
    const expectedDebit = decimalToCents(
      quantizeMoney(amount.plus(expectedFee)),
    );
    const sourceBefore = getBalanceCents(fromAccount);
    const token = await loginAndGetToken(
      request,
      uniqueTransferActors.sender.username,
      uniqueTransferActors.sender.password,
    );
    const key = randomUUID();

    const first = await postTransfer(
      request,
      token,
      fromAccount,
      toAccount,
      amount.toFixed(2),
      "DOP",
      key,
    );
    const second = await postTransfer(
      request,
      token,
      fromAccount,
      toAccount,
      amount.toFixed(2),
      "DOP",
      key,
    );

    expect(first.status(), await first.text()).toBe(201);
    expect(second.status(), await second.text()).toBe(201);
    const firstBody = await first.json();
    const secondBody = await second.json();
    expect(firstBody.transfer_id).toBe(secondBody.transfer_id);
    expect(countTransfers(undefined, key)).toBe(1);
    expect(getBalanceCents(fromAccount)).toBe(sourceBefore - expectedDebit);

    const conflict = await postTransfer(
      request,
      token,
      fromAccount,
      toAccount,
      "101.00",
      "DOP",
      key,
    );
    expect(conflict.status(), await conflict.text()).toBe(409);
    expect(countTransfers(fromAccount)).toBe(1);
    expect(getBalanceCents(fromAccount)).toBe(sourceBefore - expectedDebit);
  });

  test("autorización: 401 sin/token inválido y 403 cuenta ajena", async ({
    request,
    uniqueTransferActors,
  }) => {
    const fromAccount = uniqueTransferActors.sender.accounts[0].accountId;
    const foreignAccount = uniqueTransferActors.recipient.accounts[0].accountId;
    const senderToken = await loginAndGetToken(
      request,
      uniqueTransferActors.sender.username,
      uniqueTransferActors.sender.password,
    );

    const noToken = await request.post("/api/v1/transfers", {
      headers: { "Idempotency-Key": randomUUID() },
      data: {
        from_account: fromAccount,
        to_account: foreignAccount,
        amount: "10.00",
        currency: "DOP",
      },
    });
    const badToken = await postTransfer(
      request,
      "not-a-valid.jwt.token",
      fromAccount,
      foreignAccount,
      "10.00",
      "DOP",
    );
    const forbidden = await postTransfer(
      request,
      senderToken,
      foreignAccount,
      fromAccount,
      "10.00",
      "DOP",
    );

    expect(noToken.status(), await noToken.text()).toBe(401);
    expect(badToken.status(), await badToken.text()).toBe(401);
    expect(forbidden.status(), await forbidden.text()).toBe(403);
  });

  test("concurrencia: dos POST simultáneos no dejan saldo negativo", async ({
    request,
    lowBalanceActors,
  }) => {
    const fromAccount = lowBalanceActors.sender.accounts[0].accountId;
    const toAccount = lowBalanceActors.recipient.accounts[0].accountId;
    const token = await loginAndGetToken(
      request,
      lowBalanceActors.sender.username,
      lowBalanceActors.sender.password,
    );

    const first = postTransfer(
      request,
      token,
      fromAccount,
      toAccount,
      "100.00",
      "DOP",
    );
    const second = postTransfer(
      request,
      token,
      fromAccount,
      toAccount,
      "100.00",
      "DOP",
    );
    const results = await Promise.all([first, second]);
    const statuses = results.map((r) => r.status()).sort((a, b) => a - b);

    expect(statuses).toEqual([201, 409]);
    const finalBalance = getBalanceCents(fromAccount);
    expect(finalBalance).toBeGreaterThanOrEqual(0);
    expect(centsToDecimal(finalBalance).equals(toDecimal("0.00"))).toBe(true);
    expect(countTransfers(fromAccount)).toBe(1);
  });
});
