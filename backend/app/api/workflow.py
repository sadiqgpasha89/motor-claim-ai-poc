from __future__ import annotations

from decimal import Decimal

from fastapi import APIRouter, Depends, Header
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..errors import DomainError, ErrorCode
from ..models import Claim, Payment, Settlement, Task, User
from ..schemas import AdjustIn, DecisionIn, TaskResolveIn
from ..security import Role, current_user, require_roles
from ..serializers import claim_360
from ..services import escalation, orchestrator
from ..services.authority import RANK

router = APIRouter(tags=["workflow"])

APPROVER_ROLES = (Role.CLAIMS_HANDLER, Role.CLAIMS_MANAGER, Role.FINANCE_APPROVER)


@router.post("/tasks/{task_id}/resolve")
def resolve_task(task_id: str, body: TaskResolveIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    task = db.get(Task, task_id)
    if not task:
        raise DomainError(ErrorCode.NOT_FOUND, "Task not found", 404)
    claim = orchestrator.resolve_task(
        db, task, user, body.outcome, body.notes, {"severity_overrides": body.severity_overrides} if body.severity_overrides else {}
    )
    db.commit()
    return claim_360(db, claim, user)


@router.get("/approvals/queue")
def approval_queue(user: User = Depends(require_roles(*APPROVER_ROLES)), db: Session = Depends(get_db)):
    rank = RANK.get(user.role, 4 if user.role == "admin" else 0)
    rows = db.execute(select(Settlement).where(Settlement.status == "pending_approval").order_by(Settlement.created_at)).scalars().all()
    out = []
    for s in rows:
        c = db.get(Claim, s.claim_id)
        out.append({
            "settlement_id": s.id, "claim_id": c.id, "claim_number": c.claim_number,
            "vehicle": f"{c.policy.make} {c.policy.model}", "holder_name": c.policy.holder_name,
            "net_payable_inr": str(s.net_payable_inr), "pathway": s.pathway, "required_role": s.required_role,
            "risk_tier": c.risk_tier, "fraud_score": str(c.fraud_score), "is_total_loss": s.is_total_loss,
            "created_at": s.created_at.isoformat(), "maker_id": s.maker_id,
            "escalation_reasons": s.escalation_reasons,
            "can_decide": rank >= RANK.get(s.required_role, 9) and user.id != s.maker_id,
            "blocked_reason": (
                "You prepared this settlement (maker-checker)" if user.id == s.maker_id
                else f"Needs {s.required_role.replace('_', ' ')} authority" if rank < RANK.get(s.required_role, 9) else None
            ),
        })
    return out


def _settlement(db: Session, settlement_id: str) -> Settlement:
    s = db.get(Settlement, settlement_id)
    if not s:
        raise DomainError(ErrorCode.NOT_FOUND, "Settlement not found", 404)
    return s


@router.post("/settlements/{settlement_id}/decision")
def decide(settlement_id: str, body: DecisionIn, user: User = Depends(require_roles(*APPROVER_ROLES)), db: Session = Depends(get_db)):
    claim = orchestrator.decide_settlement(db, _settlement(db, settlement_id), user, body.decision, body.rationale)
    db.commit()
    return claim_360(db, claim, user)


@router.post("/settlements/{settlement_id}/adjust")
def adjust(settlement_id: str, body: AdjustIn, user: User = Depends(require_roles(Role.CLAIMS_HANDLER, Role.CLAIMS_MANAGER)),
           db: Session = Depends(get_db)):
    s = orchestrator.adjust_settlement(db, _settlement(db, settlement_id), user, Decimal(body.adjustment_inr), body.reason)
    claim = db.get(Claim, s.claim_id)
    db.commit()
    return claim_360(db, claim, user)


@router.post("/claims/{claim_id}/payments", status_code=201)
def release_payment(
    claim_id: str,
    idempotency_key: str = Header(alias="Idempotency-Key", min_length=8, max_length=80),
    user: User = Depends(require_roles(Role.FINANCE_APPROVER)),
    db: Session = Depends(get_db),
):
    claim = db.get(Claim, claim_id)
    if not claim:
        raise DomainError(ErrorCode.NOT_FOUND, "Claim not found", 404)
    s = db.execute(select(Settlement).where(Settlement.claim_id == claim.id, Settlement.status == "approved")).scalars().first()
    if not s:
        raise DomainError(ErrorCode.STATE_CONFLICT, "No approved settlement for this claim", 409)
    orchestrator.release_payment(db, claim, s, actor=user.id, idempotency_key=idempotency_key)
    db.commit()
    return claim_360(db, claim, user)


@router.post("/payments/{payment_id}/reconcile")
def reconcile(payment_id: str, user: User = Depends(require_roles(Role.FINANCE_APPROVER)), db: Session = Depends(get_db)):
    pay = db.get(Payment, payment_id)
    if not pay:
        raise DomainError(ErrorCode.NOT_FOUND, "Payment not found", 404)
    orchestrator.reconcile_payment(db, pay, user)
    claim = db.get(Claim, pay.claim_id)
    db.commit()
    return claim_360(db, claim, user)


@router.get("/payments")
def payments(user: User = Depends(require_roles(Role.FINANCE_APPROVER, Role.AUDITOR, Role.CLAIMS_MANAGER)), db: Session = Depends(get_db)):
    out = []
    for p in db.execute(select(Payment).order_by(Payment.created_at.desc()).limit(100)).scalars():
        c = db.get(Claim, p.claim_id)
        out.append({"id": p.id, "claim_id": c.id, "claim_number": c.claim_number, "amount_inr": str(p.amount_inr),
                    "payee": p.payee, "mode": p.mode, "status": p.status, "utr": p.utr,
                    "created_at": p.created_at.isoformat(), "reconciled_at": p.reconciled_at.isoformat() if p.reconciled_at else None})
    # claims waiting for a finance release
    waiting = []
    for c in db.execute(select(Claim).where(Claim.status == "APPROVED")).scalars():
        s = db.execute(select(Settlement).where(Settlement.claim_id == c.id, Settlement.status == "approved")).scalars().first()
        waiting.append({"claim_id": c.id, "claim_number": c.claim_number, "net_payable_inr": str(s.net_payable_inr) if s else None,
                        "holder_name": c.policy.holder_name})
    return {"payments": out, "awaiting_release": waiting}


@router.post("/sla/escalations/run")
def run_sla_escalations(user: User = Depends(require_roles(Role.CLAIMS_MANAGER)), db: Session = Depends(get_db)):
    """Raises a manager task for every open claim whose SLA clock is at risk or breached. Safe to call repeatedly."""
    result = escalation.run_sla_escalations(db, actor=user.id)
    db.commit()
    return result
