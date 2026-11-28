from __future__ import annotations

from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import AgentRun, AuditEvent, Claim, Payment, Settlement, Task, User
from ..security import Role, require_roles
from ..services import audit
from ..services.sla import compute_sla
from ..services.state_machine import CANONICAL_STATES

router = APIRouter(tags=["insights"])

INSIGHT_ROLES = (Role.CLAIMS_HANDLER, Role.CLAIMS_MANAGER, Role.FINANCE_APPROVER, Role.SIU_INVESTIGATOR, Role.AUDITOR, Role.FNOL_EXECUTIVE, Role.SURVEYOR)


@router.get("/dashboard/kpis")
def kpis(user: User = Depends(require_roles(*INSIGHT_ROLES)), db: Session = Depends(get_db)):
    claims = db.execute(select(Claim)).unique().scalars().all()
    tasks = db.execute(select(Task)).scalars().all()
    sets = db.execute(select(Settlement)).scalars().all()
    pays = db.execute(select(Payment)).scalars().all()
    runs = db.execute(select(AgentRun)).scalars().all()
    now = datetime.now(UTC)

    by_status = Counter(c.status for c in claims)
    status_rows = [{"status": s, "count": by_status.get(s, 0)} for s in CANONICAL_STATES + ["CLARIFICATION_REQUESTED", "DECLINED"] if by_status.get(s, 0)]
    tiers = Counter(c.risk_tier or "UNTRIAGED" for c in claims)

    open_claims = [c for c in claims if c.status not in {"CLOSED", "DECLINED"}]
    sla_counts: Counter[str] = Counter()
    for c in open_claims:
        s = compute_sla(c, [t for t in tasks if t.claim_id == c.id], [x for x in sets if x.claim_id == c.id], now)
        sla_counts[s["status"]] += 1

    approved = [s for s in sets if s.status == "approved"]
    auto = [s for s in approved if s.auto_approved]
    closed = [c for c in claims if c.status == "CLOSED" and c.closed_at]
    cycle = [(c.closed_at - c.reported_at).total_seconds() / 3600 for c in closed]
    pending = [s for s in sets if s.status == "pending_approval"]

    per_day: dict[str, int] = defaultdict(int)
    for c in claims:
        per_day[c.reported_at.date().isoformat()] += 1
    trend = [{"date": (now - timedelta(days=i)).date().isoformat(), "count": per_day.get((now - timedelta(days=i)).date().isoformat(), 0)} for i in range(13, -1, -1)]

    agents: dict[str, dict] = {}
    for r in runs:
        a = agents.setdefault(r.agent, {"agent": r.agent, "runs": 0, "latency_total": 0, "warn": 0, "human": 0, "errors": 0})
        a["runs"] += 1
        a["latency_total"] += r.latency_ms
        a["warn"] += r.status == "warn"
        a["errors"] += r.status == "error"
        a["human"] += r.human_intervention
    agent_rows = [
        {"agent": a["agent"], "runs": a["runs"], "avg_latency_ms": round(a["latency_total"] / a["runs"], 1),
         "warn_rate": round(a["warn"] / a["runs"], 3), "human_rate": round(a["human"] / a["runs"], 3), "errors": a["errors"]}
        for a in sorted(agents.values(), key=lambda x: -x["runs"])
    ]

    return {
        "totals": {
            "claims": len(claims), "open": len(open_claims), "closed": by_status.get("CLOSED", 0), "declined": by_status.get("DECLINED", 0),
            "fraud_watch": sum(1 for c in open_claims if c.fraud_score >= Decimal("0.30")),
            "open_siu": sum(1 for t in tasks if t.kind == "siu_investigation" and t.status == "open"),
            "awaiting_approval": len(pending),
        },
        "money": {
            "paid_inr": str(sum((p.amount_inr for p in pays if p.status == "reconciled"), Decimal("0"))),
            "in_flight_inr": str(sum((p.amount_inr for p in pays if p.status == "initiated"), Decimal("0"))),
            "pending_approval_inr": str(sum((s.net_payable_inr for s in pending), Decimal("0"))),
        },
        "stp_rate": round(len(auto) / len(approved), 3) if approved else None,
        "avg_cycle_hours": round(sum(cycle) / len(cycle), 1) if cycle else None,
        "by_status": status_rows,
        "by_tier": [{"tier": k, "count": v} for k, v in sorted(tiers.items())],
        "by_loss_type": [{"loss_type": k, "count": v} for k, v in Counter(c.loss_type for c in claims).most_common()],
        "sla": {k: sla_counts.get(k, 0) for k in ["on_track", "at_risk", "breached", "paused"]},
        "pending_by_authority": [{"role": k, "count": v} for k, v in Counter(s.required_role for s in pending).items()],
        "open_tasks": [{"kind": k, "count": v} for k, v in Counter(t.kind for t in tasks if t.status == "open").items()],
        "trend": trend,
        "agents": agent_rows,
    }


@router.get("/audit")
def audit_log(
    limit: int = Query(default=100, ge=1, le=500),
    claim_id: str | None = None,
    user: User = Depends(require_roles(Role.AUDITOR, Role.CLAIMS_MANAGER)),
    db: Session = Depends(get_db),
):
    stmt = select(AuditEvent).order_by(AuditEvent.seq.desc()).limit(limit)
    if claim_id:
        stmt = stmt.where(AuditEvent.claim_id == claim_id)
    return [
        {"seq": e.seq, "claim_id": e.claim_id, "actor": e.actor, "action": e.action, "payload": e.payload,
         "hash": e.hash, "prev_hash": e.prev_hash, "created_at": e.created_at.isoformat()}
        for e in db.execute(stmt).scalars()
    ]


@router.get("/audit/verify")
def audit_verify(user: User = Depends(require_roles(Role.AUDITOR, Role.CLAIMS_MANAGER)), db: Session = Depends(get_db)):
    return audit.verify_chain(db)
