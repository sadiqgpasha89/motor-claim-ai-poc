from __future__ import annotations

from ..errors import DomainError, ErrorCode

CANONICAL_STATES = [
    "SUBMITTED",
    "REGISTERED",
    "VALIDATION",
    "TRIAGE",
    "FAST_TRACK",
    "SURVEY_REQUIRED",
    "INVESTIGATION_REQUIRED",
    "HUMAN_REVIEW",
    "ASSESSMENT",
    "ESTIMATE_VALIDATION",
    "SETTLEMENT_PENDING_APPROVAL",
    "APPROVED",
    "PAYMENT_PENDING",
    "PAYMENT_RECONCILIATION",
    "CLOSED",
]

TERMINAL = {"CLOSED", "DECLINED"}

ALLOWED: dict[str, set[str]] = {
    "SUBMITTED": {"REGISTERED"},
    "REGISTERED": {"VALIDATION"},
    "VALIDATION": {"TRIAGE", "CLARIFICATION_REQUESTED", "HUMAN_REVIEW"},
    "CLARIFICATION_REQUESTED": {"VALIDATION"},
    "TRIAGE": {"FAST_TRACK", "SURVEY_REQUIRED", "INVESTIGATION_REQUIRED", "HUMAN_REVIEW"},
    "FAST_TRACK": {"ASSESSMENT"},
    "SURVEY_REQUIRED": {"ASSESSMENT", "HUMAN_REVIEW", "CLARIFICATION_REQUESTED"},
    "INVESTIGATION_REQUIRED": {"ASSESSMENT", "HUMAN_REVIEW", "CLARIFICATION_REQUESTED"},
    "HUMAN_REVIEW": {"VALIDATION", "ASSESSMENT", "CLARIFICATION_REQUESTED", "DECLINED"},
    "ASSESSMENT": {"ESTIMATE_VALIDATION"},
    "ESTIMATE_VALIDATION": {"SETTLEMENT_PENDING_APPROVAL"},
    "SETTLEMENT_PENDING_APPROVAL": {"APPROVED", "DECLINED", "HUMAN_REVIEW"},
    "APPROVED": {"PAYMENT_PENDING"},
    "PAYMENT_PENDING": {"PAYMENT_RECONCILIATION"},
    "PAYMENT_RECONCILIATION": {"CLOSED"},
    "CLOSED": set(),
    "DECLINED": set(),
}


def validate_transition(current: str, target: str) -> str:
    if current == target:
        return target
    if target not in ALLOWED.get(current, set()):
        raise DomainError(
            ErrorCode.STATE_CONFLICT,
            f"Invalid claim state transition {current} -> {target}",
            409,
            {"current": current, "target": target, "allowed": sorted(ALLOWED.get(current, set()))},
        )
    return target
