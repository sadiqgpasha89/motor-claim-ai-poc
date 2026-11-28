"""Document-reading agent: reads RC, licence and FIR files the rule-based parser could not.

The agent extracts blindly (it is never told the expected value). Its output is then checked deterministically: every field must
be present in the document text, quoted verbatim, and of a valid format. What survives is stored as 'agent_read', which is
weaker than a rule-based 'extracted' read: only an RC whose registration independently equals the policy's counts as verified."""

from __future__ import annotations

import logging
from decimal import Decimal
from pathlib import Path
from typing import Any

from ...config import get_settings
from ...rules import get_rule
from ...security import detect_prompt_injection
from .. import documents
from . import guardrails, runtime
from .schemas import DocRead

log = logging.getLogger("motorclaim.agentic")
RULE = "IN-AGENTIC-GOVERNANCE-2026"
IMAGE_MEDIA = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}


def read_unreadable(doc_type: str, filename: str, data: bytes) -> dict[str, Any] | None:
    """Returns {fields, status, confidence, meta, rejected} or None when the agent does not apply or has nothing to read."""
    if not get_settings().agentic_enabled or doc_type not in guardrails.ALLOWED_FIELDS:
        return None
    ctl = get_rule(RULE)["controls"]
    ext = Path(filename).suffix.lower()
    text: str | None = documents.text_of(filename, data)[: int(ctl["max_text_chars_to_model"])] if ext in {".txt", ".pdf"} else None
    image: tuple[str, bytes] | None = None
    prov = runtime.get_provider()
    if not (text and text.strip()):
        text = None
        if ext in IMAGE_MEDIA and ctl["image_read_enabled"] and prov.supports_vision and len(data) <= int(ctl["max_image_bytes"]):
            image = (IMAGE_MEDIA[ext], data)
    if text is None and image is None:
        return None
    if text and detect_prompt_injection(text):
        return {"fields": {}, "status": "unread", "confidence": Decimal("0.00"), "meta": {"provider": "none"},
                "rejected": {"document": "instruction-like text in the document; not sent to a model"}}

    parsed, meta = runtime.call("read_document", lambda p: p.read_document(doc_type, text, image), DocRead)
    allowed = guardrails.ALLOWED_FIELDS[doc_type]
    fields: dict[str, str] = {}
    rejected: dict[str, str] = {}
    if not parsed.document_matches_type:
        rejected["document"] = "does not look like the declared document type"
    else:
        for name, fr in parsed.fields.items():
            if name not in allowed:
                rejected[name] = "field not allowed for this document type"
                continue
            clean, why = guardrails.validate_field(name, fr.value, fr.quote, text)
            if clean is None:
                rejected[name] = why
            else:
                fields[name] = clean
    lo, hi = Decimal(ctl["agent_read_min_confidence"]), Decimal(ctl["agent_read_max_confidence"])
    conf = min(max(Decimal(str(round(parsed.confidence, 2))), Decimal("0.00")), hi)
    if conf < lo:  # the model itself is unsure: keep nothing
        fields, rejected["document"] = {}, rejected.get("document", f"model confidence below {lo}")
    meta["rejected"] = rejected
    return {"fields": fields, "status": "agent_read" if fields else "unread", "confidence": conf if fields else Decimal("0.00"),
            "meta": meta, "rejected": rejected}
