"""Claim orchestrator: a deterministic state machine that sequences the agents, creates human tasks and
enforces every human gate (survey, SIU, maker-checker approval, payment release)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..errors import DomainError, ErrorCode
from ..models import (
    AgentAction,
    Approval,
    Claim,
    Estimate,
    FraudIndicator,
    Garage,
    Payment,
    Settlement,
    Task,
    User,
)
from ..rules import get_rule
from ..security import detect_prompt_injection
from . import audit, comms, llm
from .agents import (
    Ctx,
    claim_triage,
    coverage_intelligence,
    damage_assessment,
    document_intelligence,
    estimate_validation,
    fnol_concierge,
    fraud_intelligence,
    open_gating_tasks,
    qa_compliance,
    settlement_recommendation,
    unverified_documents,
)
from .authority import RANK, validate_checker
from .calculator import q
from .state_machine import TERMINAL, validate_transition

SYSTEM_AGENT = "system:orchestrator"
# States in which a person is working the claim and the evidence-reasoning agent may advise. Leaving them voids open suggestions.
AGENT_REVIEW_STATES = {"HUMAN_REVIEW", "SURVEY_REQUIRED", "INVESTIGATION_REQUIRED", "SETTLEMENT_PENDING_APPROVAL"}
DOC_LABELS = {"rc": "Registration Certificate", "driving_licence": "Driving licence", "damage_photo": "Photos of the damage", "fir": "FIR copy"}
FRAUD_WATCH = Decimal("0.30")


# ───────────────────────── helpers ─────────────────────────
def transition(db: Session, claim: Claim, target: str, actor: str, reason: str = "") -> None:
    if claim.status == target:
        return
    validate_transition(claim.status, target)
    old, claim.status = claim.status, target
    if target in TERMINAL or target == "CLOSED":
        claim.closed_at = datetime.now(UTC)
    audit.record(db, actor=actor, action="claim.transition", claim_id=claim.id,
                 payload={"from": old, "to": target, "reason": reason})
    if target not in AGENT_REVIEW_STATES:
        for a in db.execute(select(AgentAction).where(AgentAction.claim_id == claim.id, AgentAction.status == "proposed")).scalars():
            a.status = "superseded"


def ensure_task(db: Session, claim: Claim, kind: str, role: str, reason: str, days: int | None = None) -> Task:
    existing = db.execute(
        select(Task).where(Task.claim_id == claim.id, Task.kind == kind, Task.status == "open")
    ).scalars().first()
    if existing:
        existing.reason = reason
        return existing
    task = Task(claim_id=claim.id, kind=kind, assigned_role=role, reason=reason,
                due_at=datetime.now(UTC) + timedelta(days=days) if days else None)
    db.add(task)
    db.flush()
    audit.record(db, actor=SYSTEM_AGENT, action="task.created", claim_id=claim.id,
                 payload={"task_id": task.id, "kind": kind, "role": role, "reason": reason})
    return task


def _agentic_review(db: Session, claim: Claim, actor: str) -> None:
    """Hands the claim to the evidence-reasoning agent. Advisory only: it can annotate a task and propose steps, nothing more."""
    from .agentic.reasoner import agentic_review

    agentic_review(db, claim, actor)


def refresh_summary(db: Session, claim: Claim) -> None:
    s = db.execute(
        select(Settlement).where(Settlement.claim_id == claim.id, Settlement.status != "superseded")
        .order_by(Settlement.version.desc())
    ).scalars().first()
    open_ind = db.execute(select(FraudIndicator).where(FraudIndicator.claim_id == claim.id, FraudIndicator.status == "open")).scalars().all()
    text, _ = llm.adjuster_brief({
        "loss_type": claim.loss_type, "vehicle": f"{claim.policy.make} {claim.policy.model} {claim.policy.vehicle_reg}",
        "policy_number": claim.policy.policy_number, "coverage": claim.coverage.get("decision", "pending"),
        "tier": claim.risk_tier, "path": claim.path_code, "estimated": str(claim.estimated_loss_inr),
        "fraud_signals": len(open_ind), "fraud_score": str(claim.fraud_score),
        "net": str(s.net_payable_inr) if s else "", "pathway": s.pathway if s else "", "status": claim.status,
    })
    claim.summary = text


# ───────────────────────── intake pipeline ─────────────────────────
def register_claim(db: Session, claim: Claim, actor: str) -> None:
    audit.record(db, actor=actor, action="claim.created", claim_id=claim.id,
                 payload={"claim_number": claim.claim_number, "loss_type": claim.loss_type})


def process_claim(db: Session, claim: Claim, actor: str) -> Claim:
    if claim.status not in {"SUBMITTED", "REGISTERED", "CLARIFICATION_REQUESTED", "VALIDATION"}:
        raise DomainError(ErrorCode.STATE_CONFLICT, f"Claim in {claim.status} cannot be (re)processed from intake", 409)
    claim.pipeline_runs += 1
    ctx = Ctx(db=db, claim=claim, actor=actor, run_no=claim.pipeline_runs)
    if claim.status == "SUBMITTED":
        transition(db, claim, "REGISTERED", actor)
        comms.notify(db, claim, "claim_registered")
    transition(db, claim, "VALIDATION", actor)

    fnol_concierge(ctx)
    docs = document_intelligence(ctx)
    if docs["missing"]:
        transition(db, claim, "CLARIFICATION_REQUESTED", actor, "Mandatory documents missing")
        missing_txt = ", ".join(DOC_LABELS.get(m, m) for m in docs["missing"])
        ensure_task(db, claim, "document_chase", "policyholder", f"Please upload: {missing_txt}")
        comms.notify(db, claim, "documents_required", missing_txt)
        refresh_summary(db, claim)
        return claim
    for t in db.execute(select(Task).where(Task.claim_id == claim.id, Task.kind == "document_chase", Task.status == "open")).scalars():
        t.status, t.outcome, t.resolved_at = "done", "documents_received", datetime.now(UTC)

    coverage_intelligence(ctx)
    damage_assessment(ctx)
    estimate_validation(ctx)
    fraud_intelligence(ctx)
    claim_triage(ctx)
    transition(db, claim, "TRIAGE", actor, f"{claim.risk_tier} risk")
    _route(ctx)
    _agentic_review(db, claim, actor)
    refresh_summary(db, claim)
    return claim


def _route(ctx: Ctx) -> None:
    db, claim = ctx.db, ctx.claim
    codes = {r["code"] for r in claim.risk_reasons}
    if claim.coverage.get("decision") == "REFER_TO_HUMAN":
        transition(db, claim, "HUMAN_REVIEW", ctx.actor, "Coverage question")
        blockers = ", ".join(claim.coverage.get("blockers", []))
        ensure_task(db, claim, "human_review", "claims_handler",
                    f"Coverage needs a human decision: {blockers}. Repudiation is never automated.")
        comms.notify(db, claim, "additional_verification")
    elif claim.risk_tier == "HIGH":
        transition(db, claim, "INVESTIGATION_REQUIRED", ctx.actor, "High-risk path")
        ensure_task(db, claim, "survey", "surveyor",
                    "Mandatory physical survey (high-risk path): " + "; ".join(r["text"] for r in claim.risk_reasons), days=15)
        if claim.fraud_score >= FRAUD_WATCH or codes & {"FRAUD_SIGNALS", "CONFLICTING_EVIDENCE"}:
            ensure_task(db, claim, "siu_investigation", "siu_investigator",
                        f"Advisory fraud score {claim.fraud_score}. Evidence preserved; investigate indicators.")
            comms.notify(db, claim, "additional_verification")
        else:
            comms.notify(db, claim, "survey_assigned")
    elif claim.risk_tier == "MEDIUM":
        transition(db, claim, "SURVEY_REQUIRED", ctx.actor, "Standard path")
        ensure_task(db, claim, "survey", "surveyor",
                    "Inspection and estimate validation: " + "; ".join(r["text"] for r in claim.risk_reasons), days=15)
        comms.notify(db, claim, "survey_assigned")
    else:
        transition(db, claim, "FAST_TRACK", ctx.actor, "Fast-track eligible")
        continue_to_settlement(ctx)


def continue_to_settlement(ctx: Ctx) -> Settlement:
    db, claim = ctx.db, ctx.claim
    transition(db, claim, "ASSESSMENT", ctx.actor)
    if "priced" not in ctx.scratch:
        damage_assessment(ctx)
        estimate_validation(ctx)
    transition(db, claim, "ESTIMATE_VALIDATION", ctx.actor)
    s = settlement_recommendation(ctx)
    qa_compliance(ctx)
    transition(db, claim, "SETTLEMENT_PENDING_APPROVAL", ctx.actor, f"Settlement v{s.version} INR {s.net_payable_inr}")
    audit.record(db, actor=ctx.actor, action="settlement.recommended", claim_id=claim.id,
                 payload={"settlement_id": s.id, "net": str(s.net_payable_inr), "required_role": s.required_role})
    _maybe_auto_approve(ctx, s)
    refresh_summary(db, claim)
    return s


def _maybe_auto_approve(ctx: Ctx, s: Settlement) -> None:
    """Fast-track straight-through processing: only LOW risk, covered, clean claims within the auto-limit."""
    db, claim = ctx.db, ctx.claim
    ctl = get_rule("IN-RISK-PROCESSING-2026")["controls"]
    limit = Decimal(ctl["fast_track_auto_approval_limit_inr"])
    eligible = (
        claim.risk_tier == "LOW"
        and claim.coverage.get("decision") == "COVERED"
        and not s.is_total_loss
        and claim.fraud_score < FRAUD_WATCH
        and not ctx.scratch.get("estimate_anomalies")
        and not detect_prompt_injection(f"{claim.description} {claim.location}")
        and not unverified_documents(db, claim)
        and s.net_payable_inr <= limit
        and s.net_payable_inr > 0
    )
    if not eligible:
        return
    checker = "system:fast-track-policy"
    s.status, s.auto_approved = "approved", True
    db.add(Approval(settlement_id=s.id, claim_id=claim.id, checker_id=checker, checker_role="system",
                    decision="approved", rationale=f"Auto-approved: LOW risk, net INR {s.net_payable_inr} ≤ auto-limit INR {limit}",
                    doa_rule=s.rule_versions.get("risk", "")))
    transition(db, claim, "APPROVED", checker, "Fast-track auto-approval")
    audit.record(db, actor=checker, action="settlement.approved", claim_id=claim.id,
                 payload={"settlement_id": s.id, "net": str(s.net_payable_inr), "auto": True})
    comms.notify(db, claim, "settlement_approved", str(s.net_payable_inr))
    # Approval may be automatic; releasing money stays a finance action unless the rule catalogue explicitly allows otherwise.
    if ctl.get("fast_track_auto_release_payment", False):
        release_payment(db, claim, s, actor=checker, idempotency_key=f"auto-{s.id}")


# ───────────────────────── human tasks ─────────────────────────
_TASK_ROLES = {
    "survey": {"surveyor"},
    "siu_investigation": {"siu_investigator"},
    "human_review": {"claims_handler", "claims_manager"},
    "sla_escalation": {"claims_manager"},
}


def resolve_task(db: Session, task: Task, user: User, outcome: str, notes: str, payload: dict | None = None) -> Claim:
    claim = _resolve_task(db, task, user, outcome, notes, payload)
    if task.kind != "sla_escalation":
        _agentic_review(db, claim, user.id)
    return claim


def _resolve_task(db: Session, task: Task, user: User, outcome: str, notes: str, payload: dict | None = None) -> Claim:
    claim = db.get(Claim, task.claim_id)
    assert claim is not None
    payload = payload or {}
    if task.status != "open":
        raise DomainError(ErrorCode.STATE_CONFLICT, "Task is already resolved", 409)
    allowed = _TASK_ROLES.get(task.kind, set()) | {"admin"}
    if user.role not in allowed or (task.assigned_role == "claims_manager" and RANK.get(user.role, 0) < RANK["claims_manager"]):
        raise DomainError(ErrorCode.NOT_AUTHORISED, f"Role '{user.role}' cannot resolve a {task.kind} task", 403)
    if len(notes.strip()) < 10:
        raise DomainError(ErrorCode.VALIDATION_ERROR, "Please record notes (at least 10 characters)", 400)

    valid = {"survey": {"completed"}, "siu_investigation": {"cleared", "substantiated"},
             "human_review": {"proceed", "decline", "request_documents"}, "sla_escalation": {"acknowledged"}}
    if outcome not in valid.get(task.kind, set()):
        raise DomainError(ErrorCode.VALIDATION_ERROR, f"Outcome must be one of {sorted(valid.get(task.kind, []))}", 400)

    actor = user.id
    claim.pipeline_runs += 1
    ctx = Ctx(db=db, claim=claim, actor=actor, run_no=claim.pipeline_runs)
    task.status, task.outcome, task.notes, task.payload = "done", outcome, notes, payload
    task.resolved_by, task.resolved_at = user.id, datetime.now(UTC)
    audit.record(db, actor=actor, action="task.resolved", claim_id=claim.id,
                 payload={"task_id": task.id, "kind": task.kind, "outcome": outcome, "notes": notes})

    if task.kind == "sla_escalation":  # an acknowledgement only: it must never move the claim through the workflow
        return claim
    if task.kind == "survey":
        overrides = payload.get("severity_overrides") or {}
        if overrides:
            comps = [dict(d) for d in claim.damaged_components]
            for d in comps:
                if d["component"] in overrides and overrides[d["component"]] in {"minor", "moderate", "severe"}:
                    d["severity"] = overrides[d["component"]]
            claim.damaged_components = comps
            audit.record(db, actor=actor, action="survey.severity_overrides", claim_id=claim.id, payload={"overrides": overrides})
    elif task.kind == "siu_investigation":
        for ind in db.execute(select(FraudIndicator).where(FraudIndicator.claim_id == claim.id, FraudIndicator.status == "open")).scalars():
            ind.status = outcome
        if outcome == "cleared":
            claim.fraud_score = Decimal("0.00")
        else:
            claim.fraud_score = max(claim.fraud_score, Decimal("0.850"))
            transition(db, claim, "HUMAN_REVIEW", actor, "SIU substantiated indicators")
            ensure_task(db, claim, "human_review", "claims_manager",
                        "SIU substantiated indicators. A claims manager must decide — fraud signals never trigger automatic rejection.")
            comms.notify(db, claim, "additional_verification")
            refresh_summary(db, claim)
            return claim
    elif task.kind == "human_review":
        if outcome == "decline":
            if RANK.get(user.role, 0) < RANK["claims_manager"]:
                raise DomainError(ErrorCode.NOT_AUTHORISED, "Only a claims manager can decline a claim", 403)
            if len(notes.strip()) < 20:
                raise DomainError(ErrorCode.VALIDATION_ERROR, "Declining needs written reasons (at least 20 characters)", 400)
            transition(db, claim, "DECLINED", actor, notes)
            for t in db.execute(select(Task).where(Task.claim_id == claim.id, Task.status == "open")).scalars():
                t.status = "cancelled"
            comms.notify(db, claim, "claim_declined", notes[:120])
            refresh_summary(db, claim)
            return claim
        if outcome == "request_documents":
            transition(db, claim, "CLARIFICATION_REQUESTED", actor, notes)
            ensure_task(db, claim, "document_chase", "policyholder", notes)
            comms.notify(db, claim, "documents_required", notes[:120])
            refresh_summary(db, claim)
            return claim
        if claim.coverage.get("decision") == "REFER_TO_HUMAN":
            if RANK.get(user.role, 0) < RANK["claims_manager"] and user.role != "admin":
                raise DomainError(ErrorCode.NOT_AUTHORISED, "Overriding a coverage exclusion needs a claims manager", 403)
            claim.coverage = {**claim.coverage, "decision": "COVERED_BY_OVERRIDE",
                              "human_override": {"by": user.id, "notes": notes, "at": datetime.now(UTC).isoformat()}}

    if not open_gating_tasks(db, claim.id) and claim.status in {"SURVEY_REQUIRED", "INVESTIGATION_REQUIRED", "HUMAN_REVIEW"}:
        continue_to_settlement(ctx)
    else:
        refresh_summary(db, claim)
    return claim


# ───────────────────────── approvals (maker-checker) ─────────────────────────
def decide_settlement(db: Session, s: Settlement, user: User, decision: str, rationale: str) -> Claim:
    claim = db.get(Claim, s.claim_id)
    assert claim is not None
    if decision not in {"approved", "rejected", "send_back"}:
        raise DomainError(ErrorCode.VALIDATION_ERROR, "decision must be approved, rejected or send_back", 400)
    if s.status != "pending_approval" or claim.status != "SETTLEMENT_PENDING_APPROVAL":
        raise DomainError(ErrorCode.STATE_CONFLICT, "Settlement is not awaiting approval", 409)
    if decision != "approved" and len(rationale.strip()) < 10:
        raise DomainError(ErrorCode.VALIDATION_ERROR, "A written rationale (10+ characters) is required", 400)
    doa = validate_checker(user, s, decision, rationale, claim.fraud_score)
    db.add(Approval(settlement_id=s.id, claim_id=claim.id, checker_id=user.id, checker_role=user.role,
                    decision=decision, rationale=rationale, doa_rule=doa))
    audit.record(db, actor=user.id, action=f"settlement.{decision}", claim_id=claim.id,
                 payload={"settlement_id": s.id, "net": str(s.net_payable_inr), "rationale": rationale, "role": user.role})
    if decision == "approved":
        s.status = "approved"
        transition(db, claim, "APPROVED", user.id, "Maker-checker approval")
        comms.notify(db, claim, "settlement_approved", str(s.net_payable_inr))
    elif decision == "rejected":
        s.status = "rejected"
        transition(db, claim, "DECLINED", user.id, rationale)
        comms.notify(db, claim, "claim_declined", rationale[:120])
    else:
        s.status = "info_requested"
        transition(db, claim, "HUMAN_REVIEW", user.id, rationale)
        ensure_task(db, claim, "human_review", "claims_handler", f"Sent back by approver: {rationale}")
    refresh_summary(db, claim)
    return claim


def adjust_settlement(db: Session, s: Settlement, user: User, adjustment: Decimal, reason: str) -> Settlement:
    """A handler may nudge the net payable by up to ±10%. They become the *maker*, so they cannot also approve."""
    claim = db.get(Claim, s.claim_id)
    assert claim is not None
    if s.status != "pending_approval":
        raise DomainError(ErrorCode.STATE_CONFLICT, "Only a pending settlement can be adjusted", 409)
    if len(reason.strip()) < 10:
        raise DomainError(ErrorCode.VALIDATION_ERROR, "Adjustment needs a written reason (10+ characters)", 400)
    base = q(s.net_payable_inr - s.manual_adjustment_inr)
    adjustment = q(adjustment)
    if abs(adjustment) > q(base * Decimal("0.10")):
        raise DomainError(ErrorCode.NOT_AUTHORISED, "Manual adjustments are limited to ±10% of the calculated net payable", 403)
    s.manual_adjustment_inr = adjustment
    s.net_payable_inr = max(q(base + adjustment), Decimal("0.00"))
    s.maker_id = user.id
    from .authority import required_authority

    s.required_role, reasons = required_authority(s.net_payable_inr, [c.split(": ", 1)[1] for c in s.escalation_reasons if c.startswith("Condition: ")])
    s.escalation_reasons = reasons + [c for c in s.escalation_reasons if c.startswith("Condition: ")]
    audit.record(db, actor=user.id, action="settlement.adjusted", claim_id=claim.id,
                 payload={"settlement_id": s.id, "adjustment": str(adjustment), "reason": reason, "net": str(s.net_payable_inr)})
    return s


# ───────────────────────── payments ─────────────────────────
def release_payment(db: Session, claim: Claim, s: Settlement, *, actor: str, idempotency_key: str) -> Payment:
    existing = db.execute(select(Payment).where(Payment.idempotency_key == idempotency_key)).scalars().first()
    if existing:
        if existing.claim_id != claim.id:
            raise DomainError(ErrorCode.STATE_CONFLICT, "Idempotency key already used for a different claim", 409)
        return existing  # safe retry: same response, no second payment
    if s.status != "approved" or claim.status != "APPROVED":
        raise DomainError(ErrorCode.STATE_CONFLICT, "Payment can only be released for an approved settlement", 409)
    # Serialise concurrent releases for one settlement (row lock on Postgres; SQLite already has a single writer).
    db.execute(select(Settlement.id).where(Settlement.id == s.id).with_for_update())
    dup = db.execute(select(Payment).where(Payment.settlement_id == s.id, Payment.status.in_(["initiated", "reconciled"]))).scalars().first()
    if dup:
        raise DomainError(ErrorCode.STATE_CONFLICT, "A payment already exists for this settlement (double-payment guard)", 409)
    garage = db.get(Garage, claim.garage_id) if claim.garage_id else None
    payee = garage.name if (garage and s.pathway == "cashless") else claim.policy.holder_name
    pay = Payment(claim_id=claim.id, settlement_id=s.id, amount_inr=s.net_payable_inr, payee=payee,
                  mode="NEFT" if s.net_payable_inr < Decimal("200000") else "RTGS",
                  idempotency_key=idempotency_key, initiated_by=actor)
    db.add(pay)
    db.flush()
    transition(db, claim, "PAYMENT_PENDING", actor, f"Payment INR {pay.amount_inr} to {payee}")
    audit.record(db, actor=actor, action="payment.initiated", claim_id=claim.id,
                 payload={"payment_id": pay.id, "amount": str(pay.amount_inr), "payee": payee, "idempotency_key": idempotency_key})
    comms.notify(db, claim, "payment_initiated", str(pay.amount_inr))
    refresh_summary(db, claim)
    return pay


def reconcile_payment(db: Session, pay: Payment, user: User) -> Payment:
    claim = db.get(Claim, pay.claim_id)
    assert claim is not None
    if pay.status != "initiated":
        raise DomainError(ErrorCode.STATE_CONFLICT, f"Payment is already {pay.status}", 409)
    pay.status, pay.reconciled_at = "reconciled", datetime.now(UTC)
    pay.utr = f"UTR{uuid.uuid4().hex[:12].upper()}"
    transition(db, claim, "PAYMENT_RECONCILIATION", user.id, f"Bank confirmation {pay.utr}")
    transition(db, claim, "CLOSED", user.id, "Payment reconciled")
    audit.record(db, actor=user.id, action="payment.reconciled", claim_id=claim.id, payload={"payment_id": pay.id, "utr": pay.utr})
    comms.notify(db, claim, "claim_closed")
    refresh_summary(db, claim)
    return pay


def new_claim_number(db: Session) -> str:
    n = len(db.execute(select(Claim.id)).all()) + 1
    return f"CLM-{datetime.now(UTC).year}-{n:05d}"


def submit_garage_estimate(db: Session, claim: Claim, user: User, lines: list[dict]) -> Estimate:
    """Stores the garage's estimate (superseding any earlier one) and re-validates it against the rate card."""
    from . import ratecard

    cats = {k: v["category"] for k, v in ratecard.card()["components"].items()}
    for old in db.execute(select(Estimate).where(Estimate.claim_id == claim.id, Estimate.source == "garage")).scalars():
        old.superseded = True
    norm = [
        {"component": ln["component"], "line_type": ln["line_type"],
         "description": ln.get("description") or f"{ln['component']} {ln['line_type']}",
         "claimed": str(q(Decimal(str(ln["amount"])))), "category": cats.get(ln["component"], "consumables_default")}
        for ln in lines
    ]
    total = sum((Decimal(x["claimed"]) for x in norm), Decimal("0"))
    claim.garage_id = claim.garage_id or user.garage_id
    est = Estimate(claim_id=claim.id, source="garage", garage_id=user.garage_id, lines=norm,
                   total_claimed_inr=total, total_approved_inr=total)
    db.add(est)
    db.flush()
    claim.pipeline_runs += 1
    ctx = Ctx(db=db, claim=claim, actor=user.id, run_no=claim.pipeline_runs)
    damage_assessment(ctx)
    active = estimate_validation(ctx)
    fraud_intelligence(ctx)  # estimate inflation / anomaly signals feed the advisory score
    audit.record(db, actor=user.id, action="estimate.submitted", claim_id=claim.id,
                 payload={"claimed": str(total), "approved": str(active.total_approved_inr), "lines": len(norm)})
    refresh_summary(db, claim)
    return est
