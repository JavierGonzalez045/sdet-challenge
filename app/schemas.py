"""Modelos Pydantic estrictos de entrada y salida del SUT."""

from __future__ import annotations
from decimal import Decimal
from typing import Literal
from pydantic import BaseModel, Field, field_validator
from app.money import to_decimal

TransferCategory = Literal[
    "UTILITIES",
    "PAYROLL",
    "P2P",
    "MERCHANT",
    "SUSPICIOUS",
    "BLOCKED",
]
RiskLevel = Literal["LOW", "MEDIUM", "HIGH"]


class LoginRequest(BaseModel):
    """Credenciales de inicio de sesión."""

    username: str = Field(min_length=1)
    password: str = Field(min_length=1)


class LoginResponse(BaseModel):
    """Respuesta de autenticación exitosa."""

    access_token: str
    token_type: Literal["bearer"] = Field(default="bearer")
    username: str


class AccountSummary(BaseModel):
    """Resumen de cuenta para listados."""

    account_id: str
    owner_username: str
    currency: str
    balance: str


class TransferSummary(BaseModel):
    """Resumen de una transferencia reciente."""

    transfer_id: str
    from_account: str
    to_account: str
    amount: str
    fee: str
    total_debited: str
    currency: str
    status: str
    created_at: str


class AccountDetail(AccountSummary):
    """Detalle de cuenta con historial reciente."""

    recent_transfers: list[TransferSummary] = Field(default_factory=list)


class TransferRequest(BaseModel):
    """Payload de creación de transferencia."""

    from_account: str = Field(min_length=1)
    to_account: str = Field(min_length=1)
    amount: str
    currency: str = Field(min_length=3, max_length=3)

    @field_validator("amount")
    @classmethod
    def validate_amount_format(cls, value: str) -> str:
        """Valida que el monto sea un Decimal finito representable.

        @param value: Monto en texto.
        @returns: Mismo valor si es válido.
        @raises ValueError: Si el formato es inválido o es float implícito no finito.
        """
        amount = to_decimal(value)
        quantized = amount.quantize(Decimal("0.01"))
        return format(quantized, "f")


class TransferResponse(BaseModel):
    """Respuesta de transferencia creada o reutilizada por idempotencia."""

    transfer_id: str
    from_account: str
    to_account: str
    amount: str
    fee: str
    total_debited: str
    currency: str
    status: str
    created_at: str


class ClassifyTransferRequest(BaseModel):
    """Entrada del clasificador inteligente de transferencias."""

    description: str = Field(min_length=1)
    amount: str

    @field_validator("amount")
    @classmethod
    def validate_amount(cls, value: str) -> str:
        """Valida el monto del clasificador.

        @param value: Monto en texto.
        @returns: Monto validado.
        """
        to_decimal(value)
        return value


class ClassifyTransferResponse(BaseModel):
    """Salida estricta del clasificador de transferencias."""

    category: TransferCategory
    risk_level: RiskLevel
    confidence: float = Field(ge=0.0, le=1.0)
    reason: str = Field(min_length=1)
