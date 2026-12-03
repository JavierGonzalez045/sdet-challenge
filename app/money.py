"""Aritmética monetaria exacta con Decimal (única fuente de verdad).
Redondeo bancario ROUND_HALF_EVEN a 2 decimales. float prohibido en la entrada.
"""

from __future__ import annotations
from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation
from typing import Final

__all__ = [
    "CENTS_PRECISION",
    "CENTS_SCALE",
    "MoneyInput",
    "calculate_transfer_fee",
    "cents_to_decimal",
    "decimal_to_cents",
    "quantize_money",
    "to_decimal",
]

type MoneyInput = str | int | Decimal

CENTS_PRECISION: Final[Decimal] = Decimal("0.01")
CENTS_SCALE: Final[int] = 2


def to_decimal(value: MoneyInput) -> Decimal:
    """Valida y convierte a Decimal finito sin cuantizar."""
    if isinstance(value, bool) or not isinstance(value, (str, int, Decimal)):
        raise TypeError(
            f"tipo monetario no soportado: {type(value).__name__}; use str, int o Decimal"
        )
    try:
        amount = value if isinstance(value, Decimal) else Decimal(value)
    except InvalidOperation as exc:
        raise ValueError(f"formato monetario inválido: {value!r}") from exc
    if not amount.is_finite():
        raise ValueError(f"monto no finito: {value!r}")
    return amount


def _to_non_negative_decimal(value: MoneyInput, field_name: str) -> Decimal:
    amount = to_decimal(value)
    if amount < 0:
        raise ValueError(f"{field_name} no puede ser negativo: {amount}")
    return amount


def quantize_money(amount: MoneyInput) -> Decimal:
    """Normaliza a 2 decimales con ROUND_HALF_EVEN."""
    validated = to_decimal(amount)
    try:
        return validated.quantize(CENTS_PRECISION, rounding=ROUND_HALF_EVEN)
    except InvalidOperation as exc:
        raise ValueError(f"monto fuera de rango para cuantización: {validated!r}") from exc


def decimal_to_cents(amount: MoneyInput) -> int:
    """Convierte un monto a centavos enteros exactos."""
    return int(quantize_money(amount).scaleb(CENTS_SCALE))


def cents_to_decimal(cents: int) -> Decimal:
    """Convierte centavos enteros a Decimal con 2 decimales."""
    if isinstance(cents, bool) or not isinstance(cents, int):
        raise TypeError(f"cents debe ser int, no {type(cents).__name__}")
    return quantize_money(Decimal(cents).scaleb(-CENTS_SCALE))


def calculate_transfer_fee(amount: MoneyInput, rate: MoneyInput) -> Decimal:
    """Calcula comisión exacta (monto * tasa) con ROUND_HALF_EVEN."""
    base = _to_non_negative_decimal(amount, "el monto")
    fee_rate = _to_non_negative_decimal(rate, "la tasa")
    return quantize_money(base * fee_rate)
