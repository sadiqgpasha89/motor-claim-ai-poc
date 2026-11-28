"""Human control over the agentic layer: re-run the reasoning agent, and accept or dismiss what it proposes."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..db import get_db
from ..errors import DomainError, ErrorCode
from ..models import AgentAction, User
from ..security import Role, require_roles
from ..serializers import claim_360
from ..services import audit
from ..services.agentic import actions
from ..services.agentic.reasoner import REVIEW_STATES, agentic_review
from .claims import get_claim

router = APIRouter(tags=["agentic"])
DECIDERS = (Role.CLAIMS_HANDLER, Role.CLAIMS_MANAGER)


class ActionDecisionIn(BaseModel):
    decision: Literal["accept", "dismiss"]
    notes: str = Field(default="", max_length=1000)


@router.post("/claims/{claim_id}/agent/review")
def rerun_review(claim_id: str, user: User = Depends(require_roles(*DECIDERS)), db: Session = Depends(get_db)):
    """Asks the evidence-reasoning agent to look at the claim again (for example after new evidence or a change of provider)."""
    c = get_claim(db, claim_id, user)
    if c.status not in REVIEW_STATES:
        raise DomainError(ErrorCode.STATE_CONFLICT, f"The reasoning agent reviews claims that are being worked by a person; this one is {c.status}", 409)
    c.pipeline_runs += 1
    audit.record(db, actor=user.id, action="agent.review.requested", claim_id=c.id, payload={})
    agentic_review(db, c, user.id, run_no=c.pipeline_runs)
    db.commit()
    return claim_360(db, c, user)


@router.post("/claims/{claim_id}/agent-actions/{action_id}/decision")
def decide_action(claim_id: str, action_id: str, body: ActionDecisionIn, user: User = Depends(require_roles(*DECIDERS)),
                  db: Session = Depends(get_db)):
    c = get_claim(db, claim_id, user)
    row = db.get(AgentAction, action_id)
    if not row or row.claim_id != c.id:
        raise DomainError(ErrorCode.NOT_FOUND, "Suggestion not found", 404)
    actions.decide(db, c, row, user, body.decision, body.notes)
    db.commit()
    return claim_360(db, c, user)
