"""The only view of a claim an agent gets: minimised, redacted, and stripped of instruction-like text.

Names, contact details, policy numbers and bank details are never included. Free text is neutralised and PII-masked."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ...models import AgentAction, Claim, DamageLine, Document, Estimate, FraudIndicator, Settlement, Task
from ...rules import get_rule
from ...security import neutralise_injection, redact_pii
from .. import ratecard
from ..agents import IST, _aware, compute_doc_findings, days_to_intimate, unverified_documents

RULE = "IN-AGENTIC-GOVERNANCE-2026"
RESPONSE_DOC = "other"


def safe_text(s: str, limit: int = 1200) -> str:
    return redact_pii(neutralise_injection(s or ""))[:limit]


def executed_rounds(db: Session, claim: Claim) -> int:
    return len(db.execute(select(AgentAction).where(
        AgentAction.claim_id == claim.id, AgentAction.action == "request_information", AgentAction.status == "executed")).scalars().all())


def build_facts(db: Session, claim: Claim) -> dict[str, Any]:
    rules = get_rule(RULE)
    p = claim.policy
    labels = {k["key"]: k["label"] for k in ratecard.catalog(p.segment)}
    tasks = db.execute(select(Task).where(Task.claim_id == claim.id, Task.status == "open")).scalars().all()
    sets = db.execute(select(Settlement).where(Settlement.claim_id == claim.id, Settlement.status != "superseded")
                      .order_by(Settlement.version.desc())).scalars().all()
    fraud = db.execute(select(FraudIndicator).where(FraudIndicator.claim_id == claim.id)).scalars().all()
    lines = db.execute(select(DamageLine).where(DamageLine.claim_id == claim.id)).scalars().all()
    est = db.execute(select(Estimate).where(Estimate.claim_id == claim.id, Estimate.source == "garage", Estimate.superseded.is_(False))
                     .order_by(Estimate.created_at.desc())).scalars().first()
    responses = [d for d in db.execute(select(Document).where(Document.claim_id == claim.id, Document.doc_type == RESPONSE_DOC)
                                       .order_by(Document.created_at.desc())).scalars() if d.filename.startswith("customer-response")][:3]
    s = sets[0] if sets else None
    allowed_now = {
        name: {"allowed_now": claim.status in spec["allowed_states"], "customer_facing": spec["customer_facing"]}
        for name, spec in rules["actions"].items()
    }
    return {
        "status": claim.status,
        "loss_type": claim.loss_type,
        "description": safe_text(claim.description),
        "days_to_intimate": days_to_intimate(claim),
        "incident_hour_ist": _aware(claim.incident_at).astimezone(IST).hour,
        "third_party_involved": bool(claim.third_party_involved),
        "injury": bool(claim.injury),
        "alcohol_involved": bool(claim.alcohol_involved),
        "components": [{"component": d["component"], "label": labels.get(d["component"], d["component"]), "severity": d["severity"]}
                       for d in claim.damaged_components],
        "low_confidence_components": [ln.label for ln in lines if ln.confidence < 0.6],
        "policy": {"cover_type": p.cover_type, "segment": p.segment, "fuel": p.fuel, "addons": sorted(k for k, v in p.addons.items() if v)},
        "estimated_loss_inr": str(claim.estimated_loss_inr),
        "coverage": {"decision": claim.coverage.get("decision", ""), "blockers": claim.coverage.get("blockers", [])},
        "doc_findings": [{"code": f["code"], "text": f["text"]} for f in compute_doc_findings(db, claim)],
        "unverified_documents": unverified_documents(db, claim),
        "estimate_anomalies": [{"code": a["code"], "message": a["message"]} for a in (est.anomalies if est else [])][:6],
        "fraud": {"score": str(claim.fraud_score),
                  "indicators": [{"code": f.code, "title": f.title, "severity": f.severity, "status": f.status} for f in fraud]},
        "risk": {"tier": claim.risk_tier, "reasons": [r["code"] for r in claim.risk_reasons]},
        "open_tasks": [{"kind": t.kind, "assigned_role": t.assigned_role} for t in tasks],
        "settlement": ({"net_payable_inr": str(s.net_payable_inr), "pathway": s.pathway, "required_role": s.required_role,
                        "is_total_loss": s.is_total_loss} if s else None),
        "customer_responses": [safe_text((d.content or b"").decode("utf-8", errors="ignore"), 500) for d in responses],
        "permitted_actions": allowed_now,
        "clarification_rounds_used": executed_rounds(db, claim),
        "max_clarification_rounds": int(rules["controls"]["max_agent_clarification_rounds"]),
    }
