import { Page, Locator } from "@playwright/test";
import { BasePage } from "./base-page";

/**
 * Page Object de `/login`.
 * Solo locators; la lógica de alto nivel va en LoginUtils.
 */
export class LoginPage extends BasePage {
  readonly usernameInput: Locator;
  readonly passwordInput: Locator;
  readonly loginButton: Locator;
  readonly loginError: Locator;

  /**
   * @param page - Página de Playwright aislada por prueba.
   */
  constructor(page: Page) {
    super(page);
    this.usernameInput = page.getByTestId("username-input");
    this.passwordInput = page.getByTestId("password-input");
    this.loginButton = page.getByTestId("login-button");
    this.loginError = page.getByTestId("login-error");
  }
}
