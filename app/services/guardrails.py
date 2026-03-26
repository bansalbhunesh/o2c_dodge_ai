from __future__ import annotations

import re
from dataclasses import dataclass


DOMAIN_GUARDRAIL_MESSAGE = "This system is designed to answer questions related to the provided dataset only."
_BANNED_SQL = re.compile(r"\b(insert|update|delete|drop|alter|attach|detach|copy|call|install|load|pragma)\b", re.I)
_DOMAIN_TERMS = (
    "order",
    "sales order",
    "delivery",
    "billing",
    "invoice",
    "payment",
    "journal",
    "customer",
    "product",
    "material",
    "flow",
    "sap",
    "graph",
    "o2c",
    "company code",
)
_OFF_TOPIC_TERMS = (
    "poem",
    "story",
    "recipe",
    "weather",
    "movie",
    "capital of",
    "president",
    "sports",
    "dragon",
    "joke",
)


@dataclass
class GuardrailDecision:
    allowed: bool
    message: str | None = None


def check_question(question: str) -> GuardrailDecision:
    text = question.strip().lower()
    if not text:
        return GuardrailDecision(False, DOMAIN_GUARDRAIL_MESSAGE)

    if any(term in text for term in _OFF_TOPIC_TERMS):
        return GuardrailDecision(False, DOMAIN_GUARDRAIL_MESSAGE)

    if any(term in text for term in _DOMAIN_TERMS) or re.search(r"\b\d{8}\b", text):
        return GuardrailDecision(True)

    return GuardrailDecision(False, DOMAIN_GUARDRAIL_MESSAGE)


def enforce_safe_sql(sql: str, allowed_relations: set[str]) -> str:
    normalized = sql.strip().rstrip(";")
    lowered = normalized.lower()

    if not (lowered.startswith("select") or lowered.startswith("with")):
        raise ValueError("Only SELECT queries are allowed.")
    if _BANNED_SQL.search(lowered):
        raise ValueError("Unsafe SQL keywords are not allowed.")

    ctes = set(re.findall(r"\bwith\s+([a-z_][a-z0-9_]*)\s+as\b", lowered))
    ctes.update(re.findall(r",\s*([a-z_][a-z0-9_]*)\s+as\b", lowered))
    referenced = set(re.findall(r"\b(?:from|join)\s+([a-z_][a-z0-9_]*)\b", lowered))
    referenced -= ctes

    unknown = sorted(name for name in referenced if name not in allowed_relations)
    if unknown:
        raise ValueError(f"Query references non-whitelisted relations: {', '.join(unknown)}")

    return normalized
