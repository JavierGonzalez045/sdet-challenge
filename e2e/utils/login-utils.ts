import { Page, expect } from "@playwright/test";
import { LoginPage } from "../pages/login-page";
import { TransfersPage } from "../pages/transfers-page";

/**
 * Acciones de alto nivel para autenticación.
 * Los specs usan esta clase; nunca llaman a `page.getByTestId` directamente.
 */
export class LoginUtils {
  readonly page: Page;
  readonly loginPage: LoginPage;
  readonly transfersPage: TransfersPage;

  /**
   * @param page - Página de Playwright aislada por prueba.
   */
  constructor(page: Page) {
    this.page = page;
    this.loginPage = new LoginPage(page);
    this.transfersPage = new TransfersPage(page);
  }

  /** Navega a `/login` y espera el DOM. */
  async navigateToLogin() {
    await this.loginPage.navigate("/login");
    await this.loginPage.waitForLoad();
  }

  /**
   * Completa el formulario y pulsa el botón de envío.
   *
   * @param username - Nombre de usuario.
   * @param password - Contraseña en texto plano.
   */
  async login(username: string, password: string) {
    await this.loginPage.usernameInput.fill(username);
    await this.loginPage.passwordInput.fill(password);
    await this.loginPage.loginButton.click();
  }

  /**
   * Autentica y espera a que el portal de transferencias esté visible.
   *
   * @param username - Nombre de usuario.
   * @param password - Contraseña en texto plano.
   */
  async loginAndWaitForPortal(username: string, password: string) {
    await this.login(username, password);
    await expect(this.transfersPage.fromAccountSelect).toBeVisible();
    await expect(this.transfersPage.topbarUsername).toContainText(username);
  }

  /** Verifica que el mensaje de error de login sea visible. */
  async expectLoginError() {
    await expect(this.loginPage.loginError).toBeVisible();
  }
}
