"""Response shaping, including role-based redaction (policyholders never see fraud, agent traces or internal tasks)."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import (
    AgentAction,
    AgentRun,
    Approval,
    AuditEvent,
    Claim,
    DamageLine,
    Document,
    Estimate,
    FraudIndicator,
    Garage,
    Message,
    Payment,
    Settlement,
    Task,
    User,
)
from .security import PORTFOLIO_ROLES, Role
from .services import ratecard
from .services.authority import RANK
from .services.sla import compute_sla


def iso(dt) -> str | None:
    return dt.isoformat() if dt else None


def policy_out(p) -> dict[str, Any]:
    return {
        "id": p.id, "policy_number": p.policy_number, "holder_name": p.holder_name, "vehicle_reg": p.vehicle_reg,
        "make": p.make, "model": p.model, "segment": p.segment, "fuel": p.fuel, "cover_type": p.cover_type,
        "idv_inr": str(p.idv_inr), "period_start": iso(p.period_start), "period_end": iso(p.period_end),
        "first_registration": iso(p.first_registration), "addons": p.addons,
        "compulsory_deductible_inr": str(p.compulsory_deductible_inr),
        "voluntary_deductible_inr": str(p.voluntary_deductible_inr),
    }


def claim_brief(db: Session, c: Claim, internal: bool) -> dict[str, Any]:
    tasks = list(db.execute(select(Task).where(Task.claim_id == c.id)).scalars())
    sets = list(db.execute(select(Settlement).where(Settlement.claim_id == c.id)).scalars())
    sla = compute_sla(c, tasks, sets)
    latest = max((s for s in sets if s.status != "superseded"), key=lambda s: s.version, default=None)
    out = {
        "id": c.id, "claim_number": c.claim_number, "status": c.status, "loss_type": c.loss_type,
        "incident_at": iso(c.incident_at), "reported_at": iso(c.reported_at),
        "vehicle": f"{c.policy.make} {c.policy.model}", "vehicle_reg": c.policy.vehicle_reg,
        "policy_number": c.policy.policy_number, "holder_name": c.policy.holder_name,
        "estimated_loss_inr": str(c.estimated_loss_inr),
        "net_payable_inr": str(latest.net_payable_inr) if latest else None,
        "settlement_status": latest.status if latest else None,
        "sla": sla, "use_case": c.use_case, "use_case_group": c.use_case_group,
    }
    if internal:
        out.update({"risk_tier": c.risk_tier, "path_code": c.path_code, "fraud_score": str(c.fraud_score),
                    "required_role": latest.required_role if latest and latest.status == "pending_approval" else None})
    return out


def _can_scope(user: User, c: Claim) -> bool:
    if user.role == Role.POLICYHOLDER.value:
        return c.claimant_user_id == user.id
    if user.role == Role.GARAGE.value:
        return bool(user.garage_id) and c.garage_id == user.garage_id
    return user.role in {r.value for r in PORTFOLIO_ROLES}


def assert_claim_access(user: User, c: Claim) -> None:
    from .errors import DomainError, ErrorCode

    if not _can_scope(user, c):
        # 404 (not 403) so claim identifiers cannot be enumerated
        raise DomainError(ErrorCode.NOT_FOUND, "Claim not found", 404)


def available_actions(user: User, c: Claim, settlements: list[Settlement], tasks: list[Task], payments: list[Payment]) -> dict[str, Any]:
    pending = next((s for s in settlements if s.status == "pending_approval"), None)
    my_tasks = [t.id for t in tasks if t.status == "open" and (
        (t.kind == "survey" and user.role in {"surveyor", "admin"})
        or (t.kind == "siu_investigation" and user.role in {"siu_investigator", "admin"})
        or (t.kind == "human_review" and (user.role in {"claims_handler", "admin"} or (user.role == "claims_manager")))
    )]
    pay = next((p for p in payments if p.status == "initiated"), None)
    return {
        "can_process": c.status in {"SUBMITTED", "CLARIFICATION_REQUESTED"} and user.role in {"policyholder", "fnol_executive", "claims_handler", "admin"},
        "can_upload_documents": c.status in {"SUBMITTED", "CLARIFICATION_REQUESTED", "REGISTERED", "VALIDATION"} or user.role != "policyholder" and c.status not in {"CLOSED", "DECLINED"},
        "can_submit_estimate": user.role in {"garage", "admin"} and c.status in {"SURVEY_REQUIRED", "INVESTIGATION_REQUIRED", "HUMAN_REVIEW", "SUBMITTED"},
        "can_decide_settlement": bool(pending) and RANK.get(user.role, 0) >= RANK.get(pending.required_role, 9) and user.id != pending.maker_id,
        "can_adjust_settlement": bool(pending) and RANK.get(user.role, 0) >= 1 and user.role in {"claims_handler", "claims_manager", "admin"},
        "can_release_payment": c.status == "APPROVED" and user.role in {"finance_approver", "admin"},
        "can_reconcile_payment": bool(pay) and user.role in {"finance_approver", "admin"},
        "my_task_ids": my_tasks,
    }


def claim_360(db: Session, c: Claim, user: User) -> dict[str, Any]:
    internal = user.role not in {Role.POLICYHOLDER.value, Role.GARAGE.value}
    customer = user.role == Role.POLICYHOLDER.value
    docs = list(db.execute(select(Document).where(Document.claim_id == c.id).order_by(Document.created_at)).scalars())
    dmg = list(db.execute(select(DamageLine).where(DamageLine.claim_id == c.id)).scalars())
    ests = list(db.execute(select(Estimate).where(Estimate.claim_id == c.id, Estimate.superseded.is_(False)).order_by(Estimate.created_at)).scalars())
    tasks = list(db.execute(select(Task).where(Task.claim_id == c.id).order_by(Task.created_at)).scalars())
    sets = list(db.execute(select(Settlement).where(Settlement.claim_id == c.id).order_by(Settlement.version)).scalars())
    apps = list(db.execute(select(Approval).where(Approval.claim_id == c.id).order_by(Approval.created_at)).scalars())
    pays = list(db.execute(select(Payment).where(Payment.claim_id == c.id).order_by(Payment.created_at)).scalars())
    msgs = list(db.execute(select(Message).where(Message.claim_id == c.id).order_by(Message.created_at)).scalars())
    garage = db.get(Garage, c.garage_id) if c.garage_id else None

    out: dict[str, Any] = {
        **claim_brief(db, c, internal),
        "location": c.location, "description": c.description, "driver_name": c.driver_name,
        "licence_valid": c.licence_valid, "alcohol_involved": c.alcohol_involved if internal else None,
        "injury": c.injury, "third_party_involved": c.third_party_involved, "airbags_deployed": c.airbags_deployed,
        "fir_number": c.fir_number, "damaged_components": [
            {**d, "label": ratecard.component_label(d["component"])} for d in c.damaged_components
        ],
        "preferred_language": c.preferred_language,
        "garage": {"id": garage.id, "name": garage.name, "city": garage.city, "network": garage.network} if garage else None,
        "policy": policy_out(c.policy),
        "summary": c.summary,
        "documents": [
            {"id": d.id, "doc_type": d.doc_type, "filename": d.filename, "size_bytes": d.size_bytes,
             "extraction_status": d.extraction_status, "confidence": str(d.confidence),
             "extracted": {k: (v if k not in {"licence_number"} else "•" * max(len(v) - 4, 0) + v[-4:]) for k, v in d.extracted.items()},
             "created_at": iso(d.created_at)}
            for d in docs
        ],
        "damage": [
            {"component": x.component, "label": x.label, "severity": x.severity, "action": x.action,
             "category": x.part_category, "confidence": str(x.confidence), "part_inr": str(x.part_inr),
             "labour_inr": str(x.labour_inr), "paint_inr": str(x.paint_inr), "flags": x.flags}
            for x in dmg
        ],
        "estimates": [
            {"id": e.id, "source": e.source, "lines": e.lines, "total_claimed_inr": str(e.total_claimed_inr),
             "total_approved_inr": str(e.total_approved_inr), "anomalies": e.anomalies, "created_at": iso(e.created_at)}
            for e in ests
        ] if user.role != Role.POLICYHOLDER.value else [],
        "settlements": [
            {"id": s.id, "version": s.version, "status": s.status, "pathway": s.pathway,
             "gross_assessed_inr": str(s.gross_assessed_inr), "depreciation_inr": str(s.depreciation_inr),
             "addon_waiver_inr": str(s.addon_waiver_inr), "compulsory_excess_inr": str(s.compulsory_excess_inr),
             "voluntary_excess_inr": str(s.voluntary_excess_inr), "salvage_inr": str(s.salvage_inr),
             "manual_adjustment_inr": str(s.manual_adjustment_inr), "net_payable_inr": str(s.net_payable_inr),
             "is_total_loss": s.is_total_loss, "idv_inr": str(s.idv_inr), "scenarios": s.scenarios if internal else [],
             "trace": s.trace if internal else [], "citations": s.citations, "rule_versions": s.rule_versions,
             "maker_id": s.maker_id, "required_role": s.required_role, "escalation_reasons": s.escalation_reasons,
             "auto_approved": s.auto_approved, "created_at": iso(s.created_at)}
            for s in sets if (internal or s.status in {"approved"})
        ],
        "approvals": [
            {"id": a.id, "settlement_id": a.settlement_id, "checker_id": a.checker_id, "checker_role": a.checker_role,
             "decision": a.decision, "rationale": a.rationale, "doa_rule": a.doa_rule, "created_at": iso(a.created_at)}
            for a in apps
        ] if internal else [],
        "payments": [
            {"id": p.id, "amount_inr": str(p.amount_inr), "payee": p.payee, "mode": p.mode, "status": p.status,
             "utr": p.utr, "idempotency_key": p.idempotency_key if internal else None,
             "created_at": iso(p.created_at), "reconciled_at": iso(p.reconciled_at)}
            for p in pays
        ] if user.role != Role.GARAGE.value else [],
        "messages": [
            {"id": m.id, "event": m.event, "channel": m.channel, "language": m.language, "body": m.body, "created_at": iso(m.created_at)}
            for m in msgs
        ],
        "tasks": [
            {"id": t.id, "kind": t.kind, "assigned_role": t.assigned_role, "reason": t.reason, "status": t.status,
             "outcome": t.outcome, "notes": t.notes, "due_at": iso(t.due_at), "created_at": iso(t.created_at),
             "resolved_at": iso(t.resolved_at), "agent_focus": (t.payload or {}).get("agent_focus") if internal else None}
            for t in tasks if internal or (customer and t.kind == "document_chase")
        ],
        "actions": available_actions(user, c, sets, tasks, pays),
    }
    if internal:
        fraud = list(db.execute(select(FraudIndicator).where(FraudIndicator.claim_id == c.id)).scalars())
        runs = list(db.execute(select(AgentRun).where(AgentRun.claim_id == c.id).order_by(AgentRun.run_no, AgentRun.started_at)).scalars())
        events = list(db.execute(select(AuditEvent).where(AuditEvent.claim_id == c.id).order_by(AuditEvent.seq)).scalars())
        acts = list(db.execute(select(AgentAction).where(AgentAction.claim_id == c.id).order_by(AgentAction.created_at.desc())).scalars())
        reasoning = next((r for r in reversed(runs) if r.agent == "evidence_reasoner" and r.status != "error"), None)
        out.update({
            "agent_reasoning": ({**reasoning.output, "run_no": reasoning.run_no, "started_at": iso(reasoning.started_at)} if reasoning else None),
            "agent_actions": [
                {"id": a.id, "run_no": a.run_no, "action": a.action, "params": a.params, "rationale": a.rationale, "status": a.status,
                 "autonomy": a.autonomy, "gate": a.gate, "provider": a.provider, "decided_by": a.decided_by,
                 "decision_notes": a.decision_notes, "result": a.result, "created_at": iso(a.created_at), "decided_at": iso(a.decided_at)}
                for a in acts if a.status != "superseded"
            ],
            "risk_tier": c.risk_tier, "path_code": c.path_code, "risk_reasons": c.risk_reasons,
            "fraud_score": str(c.fraud_score), "coverage": c.coverage,
            "fraud_indicators": [
                {"id": f.id, "code": f.code, "title": f.title, "severity": f.severity, "weight": str(f.weight),
                 "evidence": f.evidence, "benign_explanation": f.benign_explanation,
                 "recommended_action": f.recommended_action, "status": f.status}
                for f in fraud
            ],
            "agent_runs": [
                {"id": r.id, "run_no": r.run_no, "agent": r.agent, "status": r.status, "summary": r.summary,
                 "output": r.output, "tools": r.tools, "model": r.model, "latency_ms": r.latency_ms,
                 "human_intervention": r.human_intervention, "started_at": iso(r.started_at)}
                for r in runs
            ],
            "audit": [
                {"seq": e.seq, "actor": e.actor, "action": e.action, "payload": e.payload, "hash": e.hash[:12],
                 "created_at": iso(e.created_at)}
                for e in events
            ],
        })
    else:
        out["coverage"] = {"decision": "COVERED" if c.coverage.get("decision", "").startswith("COVERED") else c.coverage.get("decision", "pending")}
    return out
