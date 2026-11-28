"""The agents' allow-listed tools and the action gate.

An agent can only *propose* one of a few registered tools. The gate (plain code, no model) checks the proposal against the claim
state, the parameters, disclosure and injection rules and the governance catalogue. Whether the proposal then runs on its own or
waits for a person is decided by the catalogue, never by the agent. Approving, rejecting, paying, changing amounts and
overriding coverage are not tools at all."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Annotated, Any

from pydantic import BaseModel, Field, StringConstraints, ValidationError, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from ...errors import DomainError, ErrorCode
from ...models import AgentAction, Claim, Task, User
from ...rules import get_rule
from .. import audit, comms, documents, orchestrator
from . import guardrails
from .schemas import ProposedAction

RULE = "IN-AGENTIC-GOVERNANCE-2026"
AGENT_ACTOR = "agent:evidence_reasoner"
ANNOTATABLE = {"survey", "siu_investigation", "human_review"}
CUSTOMER_DOCS = documents.DOC_TYPES - {"other"}

Q = Annotated[str, StringConstraints(min_length=8, max_length=200)]
P = Annotated[str, StringConstraints(min_length=5, max_length=200)]


class RequestInformation(BaseModel):
    questions: list[Q] = Field(default_factory=list, max_length=5)
    documents: list[str] = Field(default_factory=list, max_length=4)

    @model_validator(mode="after")
    def _something_and_known(self) -> RequestInformation:
        if not self.questions and not self.documents:
            raise ValueError("ask at least one question or request one document")
        if any(d not in CUSTOMER_DOCS for d in self.documents):
            raise ValueError("unknown document type")
        return self


class AnnotateTask(BaseModel):
    focus_points: list[P] = Field(min_length=1, max_length=6)


class RouteToSiu(BaseModel):
    reason: str = Field(min_length=10, max_length=300)


PARAMS: dict[str, type[BaseModel]] = {"request_information": RequestInformation, "annotate_task": AnnotateTask, "route_to_siu": RouteToSiu}


def _rules() -> dict[str, Any]:
    return get_rule(RULE)


def fingerprint(action: str, params: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps({"a": action, "p": params}, sort_keys=True, default=str).encode()).hexdigest()[:32]


def _texts(action: str, params: dict[str, Any]) -> list[str]:
    if action == "request_information":
        return [str(q) for q in params.get("questions", [])]
    if action == "annotate_task":
        return [str(x) for x in params.get("focus_points", [])]
    if action == "route_to_siu":
        return [str(params.get("reason", ""))]
    return []


def _open_tasks(db: Session, claim: Claim, kinds: set[str]) -> list[Task]:
    return list(db.execute(select(Task).where(Task.claim_id == claim.id, Task.status == "open", Task.kind.in_(kinds))).scalars())


def evaluate(db: Session, claim: Claim, action: str, params: Any) -> tuple[list[dict[str, Any]], BaseModel | None]:
    """The action gate. Returns every check with its result, and the validated parameters when they parse."""
    rules = _rules()
    checks: list[dict[str, Any]] = []

    def chk(code: str, ok: bool, text: str) -> None:
        checks.append({"code": code, "ok": bool(ok), "text": text})

    spec = rules["actions"].get(action)
    reserved = action in rules["reserved_for_humans_and_code"]
    chk("REGISTERED_TOOL", spec is not None and not reserved,
        f"'{action}' is reserved for people and code, not an agent tool" if reserved
        else f"'{action}' is not a registered tool" if spec is None else f"'{action}' is a registered tool")
    if spec is None or reserved:
        return checks, None
    parsed: BaseModel | None = None
    try:
        parsed = PARAMS[action].model_validate(params if isinstance(params, dict) else {})
        chk("PARAMS_VALID", True, "Parameters match the tool's schema")
    except ValidationError as exc:
        chk("PARAMS_VALID", False, "Invalid parameters: " + "; ".join(f"{'.'.join(map(str, e['loc']))} {e['msg']}" for e in exc.errors()[:2]))
    chk("STATE_PERMITTED", claim.status in spec["allowed_states"],
        f"Allowed while the claim is {', '.join(s.replace('_', ' ').lower() for s in spec['allowed_states'])}; it is {claim.status.replace('_', ' ').lower()}")
    texts = _texts(action, params if isinstance(params, dict) else {})
    chk("TEXT_CLEAN", guardrails.text_is_clean(*texts), "No instruction-like text in the parameters")
    if spec["customer_facing"]:
        leaked = guardrails.discloses_internal(*texts)
        chk("NO_INTERNAL_DISCLOSURE", not leaked, "Customer-facing text mentions internal matters: " + ", ".join(leaked) if leaked
            else "Customer-facing text does not mention fraud, investigation or scoring")
    if action == "request_information":
        used = len(db.execute(select(AgentAction).where(AgentAction.claim_id == claim.id, AgentAction.action == action,
                                                         AgentAction.status == "executed")).scalars().all())
        limit = int(rules["controls"]["max_agent_clarification_rounds"])
        chk("ROUND_LIMIT", used < limit, f"{used} of {limit} information request(s) already made on this claim")
    elif action == "annotate_task":
        chk("OPEN_TASK_EXISTS", bool(_open_tasks(db, claim, ANNOTATABLE)), "There is an open task to annotate")
    elif action == "route_to_siu":
        chk("NO_OPEN_SIU", not _open_tasks(db, claim, {"siu_investigation"}), "No specialist investigation is open yet")
    return checks, parsed


def _execute(db: Session, claim: Claim, action: str, parsed: BaseModel, actor: str) -> dict[str, Any]:
    if action == "request_information":
        assert isinstance(parsed, RequestInformation)
        parts = list(parsed.questions) + [f"a clear copy of your {orchestrator.DOC_LABELS.get(d, d)}" for d in parsed.documents]
        detail = "; ".join(parts)
        if claim.status == "HUMAN_REVIEW":
            for t in _open_tasks(db, claim, {"human_review"}):
                t.status, t.outcome, t.resolved_at = "cancelled", "information_requested", datetime.now(UTC)
        orchestrator.transition(db, claim, "CLARIFICATION_REQUESTED", actor, f"Information requested: {detail[:200]}")
        orchestrator.ensure_task(db, claim, "document_chase", "policyholder", detail)
        comms.notify(db, claim, "documents_required", detail[:200])
        return {"requested": detail}
    if action == "annotate_task":
        assert isinstance(parsed, AnnotateTask)
        n = 0
        for t in _open_tasks(db, claim, ANNOTATABLE):
            t.payload = {**(t.payload or {}), "agent_focus": {"points": list(parsed.focus_points), "by": actor, "at": datetime.now(UTC).isoformat()}}
            n += 1
        return {"tasks_annotated": n}
    if action == "route_to_siu":
        assert isinstance(parsed, RouteToSiu)
        task = orchestrator.ensure_task(db, claim, "siu_investigation", "siu_investigator",
                                        f"Referred on an AI recommendation accepted by claims staff: {parsed.reason}")
        comms.notify(db, claim, "additional_verification")
        return {"task_id": task.id}
    raise DomainError(ErrorCode.VALIDATION_ERROR, f"No executor for {action}", 400)  # unreachable: the gate registers tools first


def propose(db: Session, claim: Claim, pa: ProposedAction, *, run_no: int, provider: str) -> AgentAction | None:
    """Gate a proposal and store it. Runs it straight away only if the catalogue marks the tool autonomous AND every check passed."""
    fp = fingerprint(pa.action, pa.params)
    if db.execute(select(AgentAction.id).where(AgentAction.claim_id == claim.id, AgentAction.fingerprint == fp,
                                               AgentAction.status.in_(["dismissed", "executed"]))).first():
        return None  # a person already decided this exact step, or it already ran
    checks, parsed = evaluate(db, claim, pa.action, pa.params)
    passed = all(c["ok"] for c in checks)
    spec = _rules()["actions"].get(pa.action)
    row = AgentAction(claim_id=claim.id, run_no=run_no, agent="evidence_reasoner", action=pa.action[:40], params=pa.params,
                      rationale=pa.rationale, fingerprint=fp, autonomy=spec["autonomy"] if spec else "none",
                      status="proposed" if passed else "blocked", gate=checks, provider=provider[:60])
    db.add(row)
    db.flush()
    audit.record(db, actor=AGENT_ACTOR, action="agent.action.proposed" if passed else "agent.action.blocked", claim_id=claim.id,
                 payload={"action_id": row.id, "tool": pa.action, "failed": [c["code"] for c in checks if not c["ok"]]})
    if passed and spec and spec["autonomy"] == "auto" and parsed is not None:
        row.result = _execute(db, claim, pa.action, parsed, AGENT_ACTOR)
        row.status, row.decided_by, row.decided_at = "executed", AGENT_ACTOR, datetime.now(UTC)
        audit.record(db, actor=AGENT_ACTOR, action="agent.action.executed", claim_id=claim.id,
                     payload={"action_id": row.id, "tool": pa.action, "autonomy": "auto"})
    return row


def decide(db: Session, claim: Claim, row: AgentAction, user: User, decision: str, notes: str) -> AgentAction:
    """A person accepts or dismisses a proposal. Acceptance re-runs the gate against the claim as it is now."""
    if decision not in {"accept", "dismiss"}:
        raise DomainError(ErrorCode.VALIDATION_ERROR, "decision must be accept or dismiss", 400)
    if row.status != "proposed":
        raise DomainError(ErrorCode.STATE_CONFLICT, f"This suggestion is already {row.status}", 409)
    spec = _rules()["actions"].get(row.action)
    if not spec or (user.role not in spec["decider_roles"] and user.role != "admin"):
        raise DomainError(ErrorCode.NOT_AUTHORISED, f"Role '{user.role}' cannot decide a '{row.action}' suggestion", 403)
    if decision == "dismiss":
        if len(notes.strip()) < 10:
            raise DomainError(ErrorCode.VALIDATION_ERROR, "Say why you are dismissing it (10+ characters)", 400)
        row.status = "dismissed"
    else:
        checks, parsed = evaluate(db, claim, row.action, row.params)
        failed = [c for c in checks if not c["ok"]]
        if failed or parsed is None:
            raise DomainError(ErrorCode.STATE_CONFLICT, "No longer permitted: " + "; ".join(c["text"] for c in failed), 409,
                              {"failed": [c["code"] for c in failed]})
        row.result = _execute(db, claim, row.action, parsed, user.id)
        row.status = "executed"
    row.decided_by, row.decision_notes, row.decided_at = user.id, notes, datetime.now(UTC)
    audit.record(db, actor=user.id, action=f"agent.action.{'accepted' if decision == 'accept' else 'dismissed'}", claim_id=claim.id,
                 payload={"action_id": row.id, "tool": row.action, "notes": notes})
    return row
