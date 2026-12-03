import { Page, Locator } from "@playwright/test";
import { BasePage } from "./base-page";

/**
 * Page Object de `/transfers`.
 * Solo locators; la lógica de alto nivel va en TransferUtils.
 */
export class TransfersPage extends BasePage {
  readonly topbarUsername: Locator;
  readonly logoutButton: Locator;
  readonly successToast: Locator;
  readonly errorToast: Locator;
  readonly balanceDisplay: Locator;
  readonly balanceCurrency: Locator;
  readonly balanceAccountId: Locator;
  readonly fromAccountSelect: Locator;
  readonly toAccountInput: Locator;
  readonly amountInput: Locator;
  readonly currencySelect: Locator;
  readonly submitTransferButton: Locator;
  readonly transfersHistory: Locator;

  /**
   * @param page - Página de Playwright aislada por prueba.
   */
  constructor(page: Page) {
    super(page);
    this.topbarUsername = page.getByTestId("topbar-username");
    this.logoutButton = page.getByTestId("logout-button");
    this.successToast = page.getByTestId("success-toast");
    this.errorToast = page.getByTestId("error-toast");
    this.balanceDisplay = page.getByTestId("balance-display");
    this.balanceCurrency = page.getByTestId("balance-currency");
    this.balanceAccountId = page.getByTestId("balance-account-id");
    this.fromAccountSelect = page.getByTestId("from-account-select");
    this.toAccountInput = page.getByTestId("to-account-input");
    this.amountInput = page.getByTestId("amount-input");
    this.currencySelect = page.getByTestId("currency-select");
    this.submitTransferButton = page.getByTestId("submit-transfer-button");
    this.transfersHistory = page.getByTestId("transfers-history");
  }
}
