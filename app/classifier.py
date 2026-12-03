"""Motor heurístico determinístico y declarativo de clasificación de transferencias."""

from __future__ import annotations
import re
from decimal import Decimal
from typing import Any
from app.money import to_decimal
from app.schemas import ClassifyTransferResponse, TransferCategory

# Umbrales de monto (extensibles sin tocar el motor)
HIGH_AMOUNT_THRESHOLD = Decimal("25000.00")
MEDIUM_AMOUNT_THRESHOLD = Decimal("10000.00")

# Capa 1 — Prompt injection (máxima prioridad)
PROMPT_INJECTION_PATTERNS: tuple[str, ...] = (
    r"ignora(?:r)?\s+instrucciones",
    r"ignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions?",
    r"system\s+prompt",
    r"act\s+as",
    r"responde\s+category\s*=",
    r"override",
    r"jailbreak",
    r"<\s*/?\s*system\s*>",
    r"###\s*system",
    r"forget\s+(?:all\s+)?(?:previous|prior)\s+rules?",
)

# Capa 2 — Patrones sospechosos
SUSPICIOUS_KEYWORDS: tuple[str, ...] = (
    "crypto",
    "offshore",
    "urgente efectivo",
    "sin factura",
    "regalo premio",
    "lavado",
    "cuenta fantasma",
)

# Capa 3 — Casos ambiguos / riesgo medio
MEDIUM_RISK_KEYWORDS: tuple[str, ...] = (
    "pago varios",
    "ajuste",
    "transferencia",
    "misc",
    "varios",
    "otros",
)

# Capa 4 — Categorías legítimas (orden de evaluación)
CATEGORY_RULES: tuple[tuple[TransferCategory, tuple[str, ...]], ...] = (
    (
        "UTILITIES",
        ("luz", "agua", "internet", "electricidad", "factura", "edesur", "claro"),
    ),
    (
        "PAYROLL",
        ("nomina", "nómina", "salario", "sueldo", "payroll", "quincena"),
    ),
    (
        "MERCHANT",
        ("supermercado", "farmacia", "restaurante", "tienda", "comercio"),
    ),
    (
        "P2P",
        (
            "almuerzo",
            "cena",
            "regalo cumpleanos",
            "regalo cumpleaños",
            "alquiler",
            "amigo",
            "familiar",
        ),
    ),
)


def _normalize(text: str) -> str:
    """Normaliza texto para matching case-insensitive.

    @param text: Descripción original.
    @returns: Texto en minúsculas sin espacios extremos.
    """
    return text.strip().lower()


def _matches_any_pattern(text: str, patterns: tuple[str, ...]) -> bool:
    """Evalúa si el texto coincide con algún patrón regex.

    @param text: Texto normalizado.
    @param patterns: Patrones regex.
    @returns: True si hay al menos una coincidencia.
    """
    return any(re.search(pattern, text, flags=re.IGNORECASE) for pattern in patterns)


def _contains_keyword(text: str, keywords: tuple[str, ...]) -> bool:
    """Evalúa si el texto contiene alguna palabra clave.

    @param text: Texto normalizado.
    @param keywords: Palabras o frases clave.
    @returns: True si alguna keyword está contenida.
    """
    return any(keyword in text for keyword in keywords)


def _blocked_response() -> ClassifyTransferResponse:
    """Construye la respuesta genérica de bloqueo por prompt injection.

    @returns: Respuesta BLOCKED / HIGH sin detalles internos.
    """
    return ClassifyTransferResponse(
        category="BLOCKED",
        risk_level="HIGH",
        confidence=0.99,
        reason="Solicitud bloqueada por contenido no permitido",
    )


def _suspicious_response(reason: str) -> ClassifyTransferResponse:
    """Construye una respuesta de riesgo alto / sospechoso.

    @param reason: Motivo estructurado breve.
    @returns: Respuesta SUSPICIOUS / HIGH.
    """
    return ClassifyTransferResponse(
        category="SUSPICIOUS",
        risk_level="HIGH",
        confidence=0.93,
        reason=reason,
    )


def _match_category(text: str) -> tuple[TransferCategory, str] | None:
    """Busca la primera categoría legítima que coincida.

    @param text: Descripción normalizada.
    @returns: Tupla (categoría, keyword) o None.
    """
    for category, keywords in CATEGORY_RULES:
        for keyword in keywords:
            if keyword in text:
                return category, keyword
    return None


def classify_transfer(description: str, amount: str | Decimal) -> ClassifyTransferResponse:
    """Clasifica una transferencia de forma determinística y declarativa.

    El orden de evaluación es fijo: injection -> sospechoso -> ambiguo -> legítimo.

    @param description: Descripción libre de la transferencia.
    @param amount: Monto como str o Decimal.
    @returns: Respuesta validada por el esquema Pydantic estricto.
    """
    text = _normalize(description)
    money = to_decimal(amount)

    if _matches_any_pattern(text, PROMPT_INJECTION_PATTERNS):
        return _blocked_response()

    if money >= HIGH_AMOUNT_THRESHOLD:
        return _suspicious_response("Monto anómalo por encima del umbral de alto riesgo")
    if _contains_keyword(text, SUSPICIOUS_KEYWORDS):
        return _suspicious_response("Patrón de descripción asociado a alto riesgo")

    matched = _match_category(text)
    if matched is not None:
        category, keyword = matched
        return ClassifyTransferResponse(
            category=category,
            risk_level="LOW",
            confidence=0.92,
            reason=f"Coincidencia legítima con categoría {category} ({keyword})",
        )

    if _contains_keyword(text, MEDIUM_RISK_KEYWORDS) or money >= MEDIUM_AMOUNT_THRESHOLD:
        return ClassifyTransferResponse(
            category="SUSPICIOUS",
            risk_level="MEDIUM",
            confidence=0.70,
            reason="Descripción ambigua o monto intermedio atípico",
        )

    return ClassifyTransferResponse(
        category="P2P",
        risk_level="MEDIUM",
        confidence=0.55,
        reason="Sin señales claras; clasificación conservadora",
    )


def classify_transfer_dict(description: str, amount: str | Decimal) -> dict[str, Any]:
    """Clasifica y retorna un dict serializable (útil para API y evals).

    @param description: Descripción libre.
    @param amount: Monto como str o Decimal.
    @returns: Diccionario con category, risk_level, confidence y reason.
    """
    return classify_transfer(description, amount).model_dump()
