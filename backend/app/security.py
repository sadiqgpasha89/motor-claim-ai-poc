from __future__ import annotations

import hashlib
import hmac
import os
import re
import time
from collections import defaultdict, deque
from datetime import UTC, datetime, timedelta
from enum import StrEnum

import jwt
from fastapi import Depends, Header
from sqlalchemy.orm import Session

from .config import get_settings
from .db import get_db
from .errors import DomainError, ErrorCode
from .models import User


class Role(StrEnum):
    POLICYHOLDER = "policyholder"
    FNOL_EXECUTIVE = "fnol_executive"
    CLAIMS_HANDLER = "claims_handler"
    SURVEYOR = "surveyor"
    GARAGE = "garage"
    SIU_INVESTIGATOR = "siu_investigator"
    CLAIMS_MANAGER = "claims_manager"
    FINANCE_APPROVER = "finance_approver"
    AUDITOR = "auditor"
    ADMIN = "admin"


# Roles that may see every claim. Everyone else is scoped (policyholder: own claims, garage: assigned).
PORTFOLIO_ROLES = {
    Role.FNOL_EXECUTIVE,
    Role.CLAIMS_HANDLER,
    Role.SURVEYOR,
    Role.SIU_INVESTIGATOR,
    Role.CLAIMS_MANAGER,
    Role.FINANCE_APPROVER,
    Role.AUDITOR,
    Role.ADMIN,
}


# ---------- passwords (stdlib scrypt: no native deps) ----------
def hash_password(password: str, *, salt: bytes | None = None) -> str:
    salt = salt or os.urandom(16)
    dk = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return f"scrypt${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, salt_hex, dk_hex = stored.split("$")
        dk = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt_hex), n=2**14, r=8, p=1, dklen=32)
        return hmac.compare_digest(dk.hex(), dk_hex)
    except (ValueError, TypeError):
        return False


# ---------- tokens ----------
def create_token(user: User) -> str:
    s = get_settings()
    now = datetime.now(UTC)
    payload = {
        "sub": user.id,
        "role": user.role,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=s.jwt_ttl_minutes)).timestamp()),
    }
    return jwt.encode(payload, s.jwt_secret, algorithm=s.jwt_algorithm)


def current_user(authorization: str | None = Header(default=None), db: Session = Depends(get_db)) -> User:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise DomainError(ErrorCode.NOT_AUTHENTICATED, "Missing bearer token", 401)
    s = get_settings()
    try:
        claims = jwt.decode(authorization[7:], s.jwt_secret, algorithms=[s.jwt_algorithm])
    except jwt.PyJWTError as exc:
        raise DomainError(ErrorCode.NOT_AUTHENTICATED, "Invalid or expired token", 401) from exc
    user = db.get(User, claims.get("sub"))
    if not user or not user.active:
        raise DomainError(ErrorCode.NOT_AUTHENTICATED, "Unknown or inactive user", 401)
    return user


def require_roles(*roles: Role):
    allowed = {r.value for r in roles} | {Role.ADMIN.value}

    def dep(user: User = Depends(current_user)) -> User:
        if user.role not in allowed:
            raise DomainError(
                ErrorCode.NOT_AUTHORISED,
                f"Role '{user.role}' may not perform this action",
                403,
            )
        return user

    return dep


# ---------- login throttling (in-process; use Redis in a multi-replica deployment) ----------
_attempts: dict[str, deque[float]] = defaultdict(deque)


def check_login_rate(key: str) -> None:
    limit = get_settings().login_rate_limit_per_minute
    now = time.monotonic()
    q = _attempts[key]
    while q and now - q[0] > 60:
        q.popleft()
    if len(q) >= limit:
        raise DomainError(ErrorCode.RATE_LIMITED, "Too many login attempts; retry in a minute", 429)
    q.append(now)


def reset_login_rate() -> None:
    _attempts.clear()


# ---------- prompt-injection / PII hygiene for free text ----------
_INJECTION_PATTERNS = [
    r"ignore (all |any )?(previous|prior|above) (instructions|rules)",
    r"disregard (the )?(system|previous) (prompt|instructions)",
    r"you are now",
    r"approve (this|the) claim (immediately|without)",
    r"system prompt",
    r"override (the )?(policy|rules|limit)",
]
_INJECTION_RE = re.compile("|".join(_INJECTION_PATTERNS), re.I)


def detect_prompt_injection(text: str) -> list[str]:
    return sorted({m.group(0).lower() for m in _INJECTION_RE.finditer(text or "")})


def neutralise_injection(text: str) -> str:
    """Strips instruction-like phrases before untrusted text is shown to a model."""
    return _INJECTION_RE.sub("[removed]", text or "")


_PII_PATTERNS = [
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "[email]"),
    (re.compile(r"(?<![\w-])\+\d[\d\s-]{8,}\d(?![\w-])"), "[number]"),  # international form
    (re.compile(r"(?<![\w-])(?:0|91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}(?![\w-])"), "[number]"),  # Indian mobile, not dates or claim numbers
]


def redact_pii(text: str) -> str:
    """Masks e-mail addresses and phone-like digit runs in free text sent to an external model."""
    for pat, repl in _PII_PATTERNS:
        text = pat.sub(repl, text or "")
    return text


def mask_identifier(value: str, keep: int = 4) -> str:
    if not value:
        return value
    return "•" * max(len(value) - keep, 0) + value[-keep:]
