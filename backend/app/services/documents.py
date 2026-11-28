"""Document intelligence: secure storage + field extraction.

Text and text-based PDF files are really parsed. Images use a clearly-labelled stub (no OCR engine in the POC):
they count as *received* but are marked 'unread' so a human must verify them."""

from __future__ import annotations

import hashlib
import io
import re
import struct
import uuid
import zlib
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


# Document types that must be machine-read (or checked by a person) before a claim may go down the fast-track path,
# and the extracted field that proves the read worked. Without real OCR, images and free-form scans never satisfy this.
VERIFY_KEYS = {"rc": "registration", "driving_licence": "valid_until", "fir": "fir_number"}


def verification_gap(doc_type: str, extracted: dict, status: str, expected_reg: str | None = None) -> str | None:
    """Why this single document cannot be trusted without a person, or None if its key field was read.

    A read by the AI agent ('agent_read') is only enough for an RC, and only when the registration it found, without being
    told the expected value, equals the one on the policy. Everything else the agent read still needs a person."""
    key = VERIFY_KEYS.get(doc_type)
    if key is None:
        return None
    if status == "agent_read":
        if doc_type == "rc" and expected_reg and normalise_reg((extracted or {}).get("registration", "")) == expected_reg:
            return None
        return "was read by the AI agent and needs a person to confirm"
    if status != "extracted":
        return "could not be read automatically"
    if not (extracted or {}).get(key):
        return f"'{key.replace('_', ' ')}' not found in the document"
    return None


def _png_ok(data: bytes) -> bool:
    """Walks the PNG chunk list: signature, IHDR first with sane size, every CRC valid, at least one IDAT, ends at IEND."""
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        return False
    pos, first, idat = 8, True, False
    while pos + 12 <= len(data):
        (length,) = struct.unpack(">I", data[pos:pos + 4])
        end = pos + 12 + length
        if end > len(data):
            return False
        kind, body = data[pos + 4:pos + 8], data[pos + 4:pos + 8 + length]
        (crc,) = struct.unpack(">I", data[pos + 8 + length:end])
        if zlib.crc32(body) & 0xFFFFFFFF != crc:
            return False
        if first:
            if kind != b"IHDR" or length != 13:
                return False
            width, height = struct.unpack(">II", data[pos + 8:pos + 16])
            if not (0 < width <= 30000 and 0 < height <= 30000):
                return False
            first = False
        elif kind == b"IDAT":
            idat = True
        elif kind == b"IEND":
            return idat
        pos = end
    return False


def _jpeg_ok(data: bytes) -> bool:
    """SOI, a frame header (SOF) before the scan data, and an EOI marker at the end."""
    if not data.startswith(b"\xff\xd8\xff") or not data.rstrip(b"\x00").endswith(b"\xff\xd9"):
        return False
    pos = 2
    while pos + 4 <= len(data):
        if data[pos] != 0xFF:
            return False
        marker = data[pos + 1]
        if marker == 0xFF:
            pos += 1
            continue
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            return True
        if marker == 0xDA:
            return False
        (length,) = struct.unpack(">H", data[pos + 2:pos + 4])
        pos += 2 + length
    return False


def _webp_ok(data: bytes) -> bool:
    return data[:4] == b"RIFF" and data[8:12] == b"WEBP" and int.from_bytes(data[4:8], "little") + 8 <= len(data)


IMAGE_CHECKS = {".png": _png_ok, ".jpg": _jpeg_ok, ".jpeg": _jpeg_ok, ".webp": _webp_ok}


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


def text_of(filename: str, data: bytes) -> str:
    """Plain text of a .txt or text-based .pdf upload; empty for images and unreadable files."""
    ext = Path(filename).suffix.lower()
    if ext == ".txt":
        return data.decode("utf-8", errors="ignore")
    if ext == ".pdf":
        try:
            from pypdf import PdfReader

            return "\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(data)).pages)
        except Exception:  # noqa: BLE001 - corrupt PDF: treat as unreadable, never crash intake
            return ""
    return ""


def extract(filename: str, data: bytes) -> tuple[dict, str, Decimal]:
    text = text_of(filename, data)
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
    if ext in IMAGE_CHECKS and not IMAGE_CHECKS[ext](data):
        raise DomainError(ErrorCode.VALIDATION_ERROR, "Image is corrupt or incomplete; please upload the original photo", 400)
    if ext == ".txt" and b"\x00" in data[:1024]:
        raise DomainError(ErrorCode.VALIDATION_ERROR, "Binary content in a text file", 400)
    sha = hashlib.sha256(data).hexdigest()
    rel = f"{claim_id}/{uuid.uuid4().hex}{ext}"
    path = Path(s.upload_dir) / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return sha, rel
