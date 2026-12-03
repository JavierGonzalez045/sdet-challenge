import { Page, expect } from "@playwright/test";

/**
 * Clase base con métodos genéricos reutilizables por todos los Page Objects.
 * Los hijos solo exponen locators; la lógica de alto nivel vive en Utils.
 */
export class BasePage {
  readonly page: Page;

  /**
   * @param page - Página de Playwright aislada por prueba.
   */
  constructor(page: Page) {
    this.page = page;
  }

  /**
   * Navega a una ruta relativa respecto a `baseURL`.
   *
   * @param path - Ruta destino (ej. `"/login"`).
   */
  async navigate(path = "") {
    await this.page.goto(path);
  }

  /** Espera a que el DOM esté listo. Preferir `expect` sobre esperas fijas. */
  async waitForLoad() {
    await this.page.waitForLoadState("domcontentloaded");
  }

  /**
   * Verifica que la URL actual contenga el fragmento indicado.
   *
   * @param fragment - Subcadena esperada (ej. `"/transfers"`).
   */
  async expectUrlContains(fragment: string) {
    await expect(this.page).toHaveURL(new RegExp(fragment));
  }
}
