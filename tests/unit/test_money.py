"""Pruebas unitarias de aritmética monetaria exacta (`app/money.py`)."""

from __future__ import annotations
from decimal import ROUND_HALF_EVEN, Decimal
import pytest
from app.money import (
    calculate_transfer_fee,
    cents_to_decimal,
    decimal_to_cents,
    quantize_money,
    to_decimal,
)

pytestmark = pytest.mark.unit


def test_to_decimal_accepts_str_int_and_decimal() -> None:
    """Acepta str, int y Decimal preservando exactitud."""
    assert to_decimal("10.55") == Decimal("10.55")
    assert to_decimal(10) == Decimal("10")
    assert to_decimal(Decimal("3.14")) == Decimal("3.14")


def test_to_decimal_rejects_float_and_bool() -> None:
    """Rechaza float y bool con TypeError."""
    with pytest.raises(TypeError, match="float"):
        to_decimal(10.5)  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="bool"):
        to_decimal(True)  # type: ignore[arg-type]


def test_to_decimal_rejects_nan_and_infinity() -> None:
    """Rechaza NaN e Infinity con ValueError."""
    with pytest.raises(ValueError, match="no finito"):
        to_decimal("NaN")
    with pytest.raises(ValueError, match="no finito"):
        to_decimal("Infinity")


def test_quantize_uses_round_half_even() -> None:
    """Cuantiza a 2 decimales con ROUND_HALF_EVEN."""
    assert quantize_money(Decimal("1.005")) == Decimal("1.00")
    assert quantize_money(Decimal("1.015")) == Decimal("1.02")
    assert quantize_money("1.005") == Decimal("1.00")
    assert Decimal("1.005").quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN) == Decimal("1.00")


def test_decimal_to_cents_and_back() -> None:
    """Convierte montos a centavos y de vuelta sin deriva."""
    assert decimal_to_cents(Decimal("250.50")) == 25050
    assert decimal_to_cents("250.50") == 25050
    assert cents_to_decimal(25050) == Decimal("250.50")
    assert cents_to_decimal(0) == Decimal("0.00")


def test_cents_to_decimal_rejects_bool_and_float() -> None:
    """Exige enteros estrictos; rechaza bool y float."""
    with pytest.raises(TypeError):
        cents_to_decimal(True)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        cents_to_decimal(1.5)  # type: ignore[arg-type]


def test_calculate_transfer_fee_bankers_rounding() -> None:
    """Calcula la comisión del 0.15 % con redondeo bancario."""
    fee = calculate_transfer_fee(Decimal("250.50"), Decimal("0.0015"))
    expected = (Decimal("250.50") * Decimal("0.0015")).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_EVEN
    )
    assert fee == Decimal("0.38") == expected
    assert calculate_transfer_fee("250.50", "0.0015") == Decimal("0.38")


def test_calculate_transfer_fee_rejects_float_and_negatives() -> None:
    """Rechaza float y montos/tasas negativas."""
    with pytest.raises(TypeError, match="float"):
        calculate_transfer_fee(10.0, Decimal("0.0015"))  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="negativo"):
        calculate_transfer_fee(Decimal("-1.00"), Decimal("0.0015"))
    with pytest.raises(ValueError, match="negativo"):
        calculate_transfer_fee(Decimal("1.00"), Decimal("-0.0015"))
