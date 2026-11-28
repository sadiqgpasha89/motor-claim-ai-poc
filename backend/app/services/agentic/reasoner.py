"""Evidence-reasoning agent.

Reads the minimised facts, finds inconsistencies across the evidence, says what is missing, proposes next steps from the allow-list
and explains the position. Everything it says is then checked: invented numbers are discarded, and every proposed step goes through
the action gate. It never touches money, coverage, fraud scores or the claim's decision."""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ...config import get_settings
from ...models import AgentAction, Claim
from ...rules import get_rule
from ..agents import Ctx, traced
from ..orchestrator import AGENT_REVIEW_STATES as REVIEW_STATES
from . import actions, guardrails, runtime
from .facts import build_facts
from .providers import explain_from_facts
from .schemas import Reasoning

log = logging.getLogger("motorclaim.agentic")


def agentic_review(db: Session, claim: Claim, actor: str, run_no: int | None = None) -> dict[str, Any] | None:
    """Entry point used by the orchestrator. Returns None when the agent does not apply; never raises on a model problem."""
    if not get_settings().agentic_enabled or claim.status not in REVIEW_STATES:
        return None
    ctx = Ctx(db=db, claim=claim, actor=actor, run_no=run_no or claim.pipeline_runs or 1)
    return evidence_reasoner(ctx)


def evidence_reasoner(ctx: Ctx) -> dict[str, Any] | None:
    db, claim = ctx.db, ctx.claim
    facts = build_facts(db, claim)
    ctl = get_rule(actions.RULE)["controls"]
    with traced(ctx, "evidence_reasoner", ["claim_facts", "reasoning_provider", "numeric_grounding", "action_gate"]) as t:
        try:
            r, meta = runtime.call("reason", lambda p: p.reason(facts), Reasoning)
        except Exception as exc:  # noqa: BLE001 - even the offline provider failing must not stop the claim
            log.exception("evidence reasoner unavailable")
            t["status"], t["summary"] = "error", f"Reasoning unavailable ({type(exc).__name__}); rule-based agents are unaffected"
            return None
        t["model"] = f"{meta['provider']}:{meta['model']}"[:60]

        # numbers the agent writes must exist in the facts it was given
        dropped = 0
        explanation = r.explanation if guardrails.numbers_grounded(r.explanation, facts) else explain_from_facts(facts)
        explanation_replaced = explanation != r.explanation
        incons = [i for i in r.inconsistencies if guardrails.numbers_grounded(i.text, facts)]
        missing = [m for m in r.missing_information if guardrails.numbers_grounded(m.text, facts)]
        dropped = (len(r.inconsistencies) - len(incons)) + (len(r.missing_information) - len(missing))
        summary = r.summary if guardrails.numbers_grounded(r.summary, facts) else f"{len(incons)} inconsistency(ies), {len(missing)} open item(s)."

        for old in db.execute(select(AgentAction).where(AgentAction.claim_id == claim.id, AgentAction.status == "proposed")).scalars():
            old.status = "superseded"
        rows = []
        for pa in r.actions[: int(ctl["max_actions_per_review"])]:
            row = actions.propose(db, claim, pa, run_no=ctx.run_no, provider=t["model"])
            if row is not None:
                rows.append(row)
        blocked = [x for x in rows if x.status == "blocked"]
        waiting = [x for x in rows if x.status == "proposed"]
        t["human"] = bool(waiting)
        t["status"] = "warn" if (blocked or meta["fallback"] or explanation_replaced or dropped) else "ok"
        t["summary"] = (f"{summary} {len(waiting)} step(s) await a person; {len(blocked)} blocked by the gate."
                        + (" Model unavailable: offline provider used." if meta["fallback"] else ""))
        t["output"] = {
            "summary": summary, "explanation": explanation, "inconsistencies": [i.model_dump() for i in incons],
            "missing_information": [m.model_dump() for m in missing], "confidence": r.confidence,
            "provider": meta["provider"], "model": meta["model"], "fallback": meta["fallback"], "error": meta["error"],
            "guardrails": {"explanation_replaced": explanation_replaced, "ungrounded_items_dropped": dropped,
                           "actions_proposed": len(r.actions), "actions_blocked": len(blocked)},
            "actions": [{"id": x.id, "action": x.action, "status": x.status} for x in rows],
        }
        return t["output"]
