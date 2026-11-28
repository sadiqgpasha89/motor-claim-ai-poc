"""Regulatory SLA clocks derived from the IRDAI control catalogue (IN-IRDAI-MC-2024)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from ..models import Claim, Settlement, Task
from ..rules import get_rule


def compute_sla(claim: Claim, tasks: list[Task], settlements: list[Settlement], now: datetime | None = None) -> dict[str, Any]:
    now = now or datetime.now(UTC)
    c = get_rule("IN-IRDAI-MC-2024")["controls"]
    survey_days = int(c["survey_report_due_days"])
    decision_days = int(c["claim_decision_after_report_days"])

    if claim.status in {"CLOSED", "DECLINED"}:
        return {"status": "closed", "label": "Completed", "due_at": None, "hours_remaining": None}
    if claim.status == "CLARIFICATION_REQUESTED":
        return {"status": "paused", "label": "Clock paused — awaiting customer documents", "due_at": None, "hours_remaining": None}

    start = claim.reported_at
    open_survey = next((t for t in tasks if t.kind == "survey" and t.status == "open"), None)
    pending = next((s for s in settlements if s.status == "pending_approval"), None)
    if open_survey:
        due, label = open_survey.created_at + timedelta(days=survey_days), f"Survey report due ({survey_days} days)"
        start = open_survey.created_at
    elif pending:
        due, label = pending.created_at + timedelta(days=decision_days), f"Decision due ({decision_days} days after report)"
        start = pending.created_at
    elif claim.status in {"APPROVED", "PAYMENT_PENDING", "PAYMENT_RECONCILIATION"}:
        due, label = claim.updated_at + timedelta(days=3), "Payment reconciliation due (3 days)"
        start = claim.updated_at
    else:
        due, label = claim.reported_at + timedelta(days=decision_days), f"Assessment due ({decision_days} days)"

    total = (due - start).total_seconds() or 1
    remaining = (due - now).total_seconds()
    if remaining < 0:
        status = "breached"
    elif remaining / total < 0.25 or remaining < 24 * 3600:
        status = "at_risk"
    else:
        status = "on_track"
    return {"status": status, "label": label, "due_at": due.isoformat(), "hours_remaining": round(remaining / 3600, 1)}
