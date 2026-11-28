"""Append-only, hash-chained audit trail. Each event commits to the previous event's hash."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from ..models import AuditEvent, utcnow

GENESIS = "0" * 64
_CHAIN_LOCK_KEY = 724_001  # arbitrary application-wide advisory-lock id for the audit chain


def _canonical(payload: Any) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)


def _digest(prev_hash: str, claim_id: str | None, actor: str, action: str, payload: dict, ts: str) -> str:
    body = _canonical({"c": claim_id, "a": actor, "x": action, "p": payload, "t": ts})
    return hashlib.sha256((prev_hash + body).encode()).hexdigest()


def record(
    db: Session, *, actor: str, action: str, claim_id: str | None = None, payload: dict | None = None
) -> AuditEvent:
    safe_payload = json.loads(_canonical(payload or {}))  # JSON-normalise so the hash survives a DB round trip
    if db.get_bind().dialect.name == "postgresql":
        # Two concurrent writers would otherwise both chain onto the same previous hash and fork the chain; the lock is
        # held until the surrounding transaction ends, so the next writer sees this event as the head.
        db.execute(text("select pg_advisory_xact_lock(:k)"), {"k": _CHAIN_LOCK_KEY})
    last = db.execute(select(AuditEvent).order_by(AuditEvent.seq.desc()).limit(1)).scalar_one_or_none()
    prev = last.hash if last else GENESIS
    now = utcnow()
    ev = AuditEvent(
        claim_id=claim_id,
        actor=actor,
        action=action,
        payload=safe_payload,
        prev_hash=prev,
        created_at=now,
        hash=_digest(prev, claim_id, actor, action, safe_payload, now.isoformat()),
    )
    db.add(ev)
    db.flush()
    return ev


def verify_chain(db: Session) -> dict[str, Any]:
    prev = GENESIS
    count = 0
    for ev in db.execute(select(AuditEvent).order_by(AuditEvent.seq)).scalars():
        expected = _digest(prev, ev.claim_id, ev.actor, ev.action, ev.payload, ev.created_at.isoformat())
        if ev.prev_hash != prev or ev.hash != expected:
            return {"valid": False, "checked": count, "broken_at_seq": ev.seq}
        prev = ev.hash
        count += 1
    return {"valid": True, "checked": count, "broken_at_seq": None, "head": prev}
