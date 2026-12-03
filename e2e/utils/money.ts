import Decimal from "decimal.js";

/**
 * Aritmética monetaria exacta con Decimal.js.
 * Espejo de `app/money.py` (ROUND_HALF_EVEN a 2 decimales).
 * Prohibido usar `number` flotante para dinero.
 */

Decimal.set({ rounding: Decimal.ROUND_HALF_EVEN, precision: 40 });

const CENTS_SCALE = 2;

/**
 * Valida y convierte a Decimal finito sin cuantizar.
 *
 * @param value - Monto como string o Decimal.
 */
export function toDecimal(value: string | Decimal) {
  const amount = value instanceof Decimal ? value : new Decimal(value);
  if (!amount.isFinite()) {
    throw new Error(`monto no finito: ${String(value)}`);
  }
  return amount;
}

/**
 * Normaliza a 2 decimales con redondeo bancario.
 *
 * @param amount - Monto a cuantizar.
 */
export function quantizeMoney(amount: string | Decimal) {
  return toDecimal(amount).toDecimalPlaces(
    CENTS_SCALE,
    Decimal.ROUND_HALF_EVEN,
  );
}

/**
 * Convierte un monto a centavos enteros.
 *
 * @param amount - Monto en unidades monetarias.
 */
export function decimalToCents(amount: string | Decimal) {
  return quantizeMoney(amount).mul(100).toNumber();
}

/**
 * Convierte centavos enteros a Decimal con 2 decimales.
 *
 * @param cents - Cantidad en centavos enteros.
 */
export function centsToDecimal(cents: number) {
  if (!Number.isInteger(cents)) {
    throw new TypeError(`cents debe ser int, no ${typeof cents}`);
  }
  return quantizeMoney(new Decimal(cents).div(100));
}

/**
 * Calcula la comisión (`monto * tasa`) con redondeo bancario.
 *
 * @param amount - Monto de la transferencia.
 * @param rate - Tasa de comisión (ej. `"0.0015"`).
 */
export function calculateTransferFee(
  amount: string | Decimal,
  rate: string | Decimal,
) {
  const base = toDecimal(amount);
  const feeRate = toDecimal(rate);
  if (base.isNegative()) {
    throw new Error(`el monto no puede ser negativo: ${base.toString()}`);
  }
  if (feeRate.isNegative()) {
    throw new Error(`la tasa no puede ser negativa: ${feeRate.toString()}`);
  }
  return quantizeMoney(base.mul(feeRate));
}

/**
 * Formatea un monto como lo muestra la UI (miles con coma, 2 decimales).
 *
 * @param amount - Monto a formatear.
 */
export function formatUiAmount(amount: string | Decimal) {
  const cents = decimalToCents(amount);
  const sign = cents < 0 ? "-" : "";
  const abs = Math.abs(cents);
  const whole = Math.floor(abs / 100);
  const fraction = abs % 100;
  return `${sign}${whole.toLocaleString("en-US")}.${fraction.toString().padStart(2, "0")}`;
}
