import { randomUUID } from "node:crypto";
import { APIRequestContext } from "@playwright/test";

/**
 * Construye cabeceras Bearer e Idempotency-Key opcional.
 *
 * @param token - JWT obtenido vía login en runtime.
 * @param idempotencyKey - Clave de idempotencia; si se omite, no se envía.
 */
export function authHeaders(token: string, idempotencyKey?: string) {
  const headers = {
    Authorization: `Bearer ${token}`,
  } as Record<string, string>;

  if (idempotencyKey !== undefined) {
    headers["Idempotency-Key"] = idempotencyKey;
  }
  return headers;
}

/**
 * Autentica vía `POST /api/v1/auth/login` y retorna un JWT válido.
 *
 * @param request - Contexto HTTP de Playwright (TLS activo por defecto).
 * @param username - Usuario sembrado.
 * @param password - Contraseña en texto plano.
 */
export async function loginAndGetToken(
  request: APIRequestContext,
  username: string,
  password: string,
) {
  const response = await request.post("/api/v1/auth/login", {
    data: { username, password },
  });
  if (response.status() !== 200) {
    throw new Error(
      `login falló: ${response.status()} ${await response.text()}`,
    );
  }
  const body = await response.json();
  if (!body.access_token) {
    throw new Error("login no retornó access_token");
  }
  return body.access_token as string;
}

/**
 * Envía `POST /api/v1/transfers` con Bearer + Idempotency-Key.
 *
 * @param request - Contexto HTTP de Playwright.
 * @param token - JWT del emisor.
 * @param fromAccount - Cuenta origen.
 * @param toAccount - Cuenta destino.
 * @param amount - Monto como string decimal.
 * @param currency - Moneda ISO-4217.
 * @param idempotencyKey - Clave opcional; se genera UUID si no se pasa.
 */
export async function postTransfer(
  request: APIRequestContext,
  token: string,
  fromAccount: string,
  toAccount: string,
  amount: string,
  currency: string,
  idempotencyKey?: string,
) {
  const key = idempotencyKey ?? randomUUID();
  return request.post("/api/v1/transfers", {
    headers: authHeaders(token, key),
    data: {
      from_account: fromAccount,
      to_account: toAccount,
      amount,
      currency,
    },
  });
}
