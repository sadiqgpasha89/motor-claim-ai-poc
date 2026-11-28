"""SLA escalation: turns an at-risk or breached regulatory clock into an accountable human task.

compute_sla only *reads* the clock. This module acts on it: one open `sla_escalation` task per claim, raised to
a claims manager, escalated in place when an at-risk claim later breaches. It is idempotent, so it can be called
as often as a scheduler likes. It never changes the claim's workflow state."""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Claim, Settlement, Task
from . import audit
from .orchestrator import SYSTEM_AGENT, ensure_task
from .sla import compute_sla

KIND = "sla_escalation"


def _reason(level: str, sla: dict[str, Any]) -> str:
    hours = sla.get("hours_remaining")
    when = "" if hours is None else (f"{abs(hours):.0f}h overdue" if hours < 0 else f"{hours:.0f}h remaining")
    return f"SLA {level.replace('_', ' ')}: {sla['label']}" + (f" ({when})" if when else "")


def run_sla_escalations(db: Session, actor: str = SYSTEM_AGENT, now: datetime | None = None) -> dict[str, int]:
    now = now or datetime.now(UTC)
    claims = db.execute(select(Claim).where(Claim.status.notin_(["CLOSED", "DECLINED"]))).unique().scalars().all()
    tasks: dict[str, list[Task]] = defaultdict(list)
    for t in db.execute(select(Task)).scalars():
        tasks[t.claim_id].append(t)
    sets: dict[str, list[Settlement]] = defaultdict(list)
    for s in db.execute(select(Settlement)).scalars():
        sets[s.claim_id].append(s)

    out = {"scanned": len(claims), "at_risk": 0, "breached": 0, "raised": 0, "escalated_up": 0}
    for c in claims:
        sla = compute_sla(c, tasks[c.id], sets[c.id], now)
        level = sla["status"]
        if level not in {"at_risk", "breached"}:
            continue
        out[level] += 1
        existing = next((t for t in tasks[c.id] if t.kind == KIND and t.status == "open"), None)
        payload = {"level": level, "label": sla["label"], "due_at": sla["due_at"]}
        if existing is None:
            task = ensure_task(db, c, KIND, "claims_manager", _reason(level, sla))
            task.payload = payload
            audit.record(db, actor=actor, action="sla.escalated", claim_id=c.id, payload={**payload, "task_id": task.id})
            out["raised"] += 1
        elif (existing.payload or {}).get("level") == "at_risk" and level == "breached":
            existing.reason, existing.payload = _reason(level, sla), payload
            audit.record(db, actor=actor, action="sla.escalated", claim_id=c.id, payload={**payload, "task_id": existing.id, "from": "at_risk"})
            out["escalated_up"] += 1
    return out
