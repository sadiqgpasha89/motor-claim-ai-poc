"""Document intelligence: secure storage + field extraction.

Text and text-based PDF files are really parsed. Images use a clearly-labelled stub (no OCR engine in the POC):
they count as *received* but are marked 'unread' so a human must verify them."""

from __future__ import annotations

import hashlib
import io
import re
import uuid
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from ..config import get_settings
from ..errors import DomainError, ErrorCode

DOC_TYPES = {"rc", "driving_licence", "damage_photo", "fir", "repair_estimate", "other"}
ALLOWED_EXT = {".txt", ".pdf", ".png", ".jpg", ".jpeg", ".webp"}
MAGIC = {
    ".pdf": [b"%PDF"],
    ".png": [b"\x89PNG"],
    ".jpg": [b"\xff\xd8\xff"],
    ".jpeg": [b"\xff\xd8\xff"],
    ".webp": [b"RIFF"],
}

_KEYS = {
    "registration": ["registration", "registration number", "registration_number", "reg no", "reg_no", "vehicle no"],
    "valid_until": ["valid until", "valid_until", "valid upto", "valid up to", "valid till", "expiry", "expires"],
    "holder_name": ["name", "holder", "holder name", "owner", "owner name"],
    "licence_number": ["licence number", "license number", "dl number", "dl no", "licence no"],
    "fir_number": ["fir number", "fir no"],
    "chassis": ["chassis", "chassis number", "chassis no"],
}


def normalise_reg(value: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (value or "").upper())


def _parse_date(raw: str) -> str | None:
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d %b %Y", "%d %B %Y"):
        try:
            return datetime.strptime(raw.strip(), fmt).date().isoformat()
        except ValueError:
            continue
    return None


def _parse_text(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in text.splitlines():
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        k, v = k.strip().lower(), v.strip()
        for field, aliases in _KEYS.items():
            if k in aliases and v:
                out[field] = _parse_date(v) or v if field == "valid_until" else v
    if "registration" in out:
        out["registration"] = normalise_reg(out["registration"])
    return out


def mask(value: str) -> str:
    return "•" * max(len(value) - 4, 0) + value[-4:] if value else value


def extract(filename: str, data: bytes) -> tuple[dict, str, Decimal]:
    ext = Path(filename).suffix.lower()
    text = ""
    if ext == ".txt":
        text = data.decode("utf-8", errors="ignore")
    elif ext == ".pdf":
        try:
            from pypdf import PdfReader

            text = "\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(data)).pages)
        except Exception:  # noqa: BLE001 - corrupt PDF: treat as unreadable, never crash intake
            text = ""
    if text.strip():
        fields = _parse_text(text)
        if fields:
            return fields, "extracted", Decimal("0.92")
        return {}, "unread", Decimal("0.30")
    return {}, "unread", Decimal("0.00")


def store(claim_id: str, filename: str, data: bytes) -> tuple[str, str]:
    """Validates and writes the upload. Returns (sha256, relative storage path)."""
    s = get_settings()
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXT:
        raise DomainError(ErrorCode.VALIDATION_ERROR, f"File type '{ext}' not allowed", 400)
    if len(data) == 0:
        raise DomainError(ErrorCode.VALIDATION_ERROR, "Empty file", 400)
    if len(data) > s.max_upload_bytes:
        raise DomainError(ErrorCode.VALIDATION_ERROR, f"File exceeds {s.max_upload_bytes // (1024 * 1024)} MB limit", 413)
    if ext in MAGIC and not any(data.startswith(m) for m in MAGIC[ext]):
        raise DomainError(ErrorCode.VALIDATION_ERROR, "File content does not match its extension", 400)
    if ext == ".txt" and b"\x00" in data[:1024]:
        raise DomainError(ErrorCode.VALIDATION_ERROR, "Binary content in a text file", 400)
    sha = hashlib.sha256(data).hexdigest()
    rel = f"{claim_id}/{uuid.uuid4().hex}{ext}"
    path = Path(s.upload_dir) / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return sha, rel
