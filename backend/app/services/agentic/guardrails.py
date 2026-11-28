"""Deterministic checks applied to everything a model returns. None of these call a model."""

from __future__ import annotations

import json
import re
from decimal import Decimal, InvalidOperation
from typing import Any

from ...security import detect_prompt_injection
from ..documents import _parse_date, normalise_reg

INDIAN_REG = re.compile(r"^[A-Z]{2}\d{1,2}[A-Z]{0,3}\d{1,4}$")
BH_REG = re.compile(r"^\d{2}BH\d{4}[A-Z]{1,2}$")

# Words that must never reach a customer: the fraud analysis and internal routing are for staff only.
INTERNAL_WORDS = re.compile(
    r"\b(fraud\w*|suspici\w*|siu|investigat\w*|scor(?:e|es|ed|ing)|scam\w*|forg\w*|repudiat\w*|reject\w*|declin\w*|den(?:y|ied|ial))\b", re.I)

# which fields an agent may read from which document type
ALLOWED_FIELDS: dict[str, set[str]] = {
    "rc": {"registration", "chassis"},
    "driving_licence": {"licence_number", "valid_until"},
    "fir": {"fir_number"},
}


def squash(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def quote_supported(quote: str, text: str) -> bool:
    """The quote must literally occur in the document (ignoring spacing, case and punctuation)."""
    q = squash(quote)
    return len(q) >= 4 and q in squash(text)


def validate_field(name: str, value: str, quote: str, text: str | None) -> tuple[str | None, str]:
    """Returns (clean value, "") if the field passes every deterministic check, else (None, reason).

    For text documents the value must be literally present in the document and the quote must back it; for images, where
    there is no text to compare with, only the format check applies (and the claim still goes to a person)."""
    v = (value or "").strip()
    if not v:
        return None, "empty value"
    if text is not None:
        if not quote_supported(quote, text):
            return None, "quote is not in the document"
        if name != "valid_until" and squash(v) not in squash(quote):
            return None, "quote does not contain the value"
    if name == "registration":
        reg = normalise_reg(v)
        if not (INDIAN_REG.match(reg) or BH_REG.match(reg)):
            return None, "not an Indian registration format"
        return reg, ""
    if name == "valid_until":
        d = _parse_date(v)
        return (d, "") if d else (None, "not a date")
    if name == "licence_number":
        n = re.sub(r"[^A-Z0-9]", "", v.upper())
        return (n, "") if 8 <= len(n) <= 20 else (None, "not a licence number length")
    if name == "chassis":
        n = re.sub(r"[^A-Z0-9]", "", v.upper())
        return (n, "") if 10 <= len(n) <= 20 else (None, "not a chassis number length")
    if name == "fir_number":
        return (v, "") if 3 <= len(v) <= 40 else (None, "not a FIR number length")
    return None, "field not allowed"


def _norm_num(raw: str) -> str | None:
    try:
        return format(Decimal(raw.replace(",", "")).normalize(), "f")
    except InvalidOperation:
        return None


def numbers_in(text: str) -> set[str]:
    out = set()
    for m in re.finditer(r"\d[\d,]*(?:\.\d+)?", text or ""):
        n = _norm_num(m.group(0).rstrip(",."))
        if n is not None:
            out.add(n)
    return out


def numbers_grounded(text: str, facts: Any) -> bool:
    """Every multi-digit number in model-written text must appear in the facts the model was given. Catches invented amounts."""
    allowed = numbers_in(json.dumps(facts, default=str))
    return all(n in allowed for n in numbers_in(text) if len(n.replace(".", "")) >= 2)


def text_is_clean(*texts: str) -> bool:
    return not any(detect_prompt_injection(t) for t in texts)


def discloses_internal(*texts: str) -> list[str]:
    return sorted({m.group(0).lower() for t in texts for m in INTERNAL_WORDS.finditer(t)})
