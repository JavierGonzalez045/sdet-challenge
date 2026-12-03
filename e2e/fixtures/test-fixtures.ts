import { test as base, expect } from "@playwright/test";
import {
  cleanupActors,
  createLowBalanceActors,
  createUniqueTransferActors,
  TransferActors,
} from "../utils/db";
import { LoginUtils } from "../utils/login-utils";
import { TransferUtils } from "../utils/transfer-utils";

export { expect };

/**
 * Extiende el `test` de Playwright con fixtures aislados por prueba.
 * Cero estado compartido: cada test recibe actores UUID y Utils propios.
 *
 * @see https://playwright.dev/docs/test-fixtures
 */
export const test = base.extend<{
  loginUtils: LoginUtils;
  transferUtils: TransferUtils;
  uniqueTransferActors: TransferActors;
  lowBalanceActors: TransferActors;
  authenticatedTransferUtils: TransferUtils;
}>({
  loginUtils: async ({ page }, use) => {
    await use(new LoginUtils(page));
  },

  transferUtils: async ({ page }, use) => {
    await use(new TransferUtils(page));
  },

  uniqueTransferActors: async ({}, use) => {
    const actors = createUniqueTransferActors();
    try {
      await use(actors);
    } finally {
      cleanupActors(actors);
    }
  },

  lowBalanceActors: async ({}, use) => {
    const actors = createLowBalanceActors();
    try {
      await use(actors);
    } finally {
      cleanupActors(actors);
    }
  },

  authenticatedTransferUtils: async ({ page, uniqueTransferActors }, use) => {
    const loginUtils = new LoginUtils(page);
    await loginUtils.navigateToLogin();
    await loginUtils.loginAndWaitForPortal(
      uniqueTransferActors.sender.username,
      uniqueTransferActors.sender.password,
    );
    const transferUtils = new TransferUtils(page);
    await transferUtils.waitUntilReady();
    await use(transferUtils);
  },
});
