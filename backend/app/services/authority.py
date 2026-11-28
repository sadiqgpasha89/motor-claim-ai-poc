"""Delegation of Authority, maker-checker separation and the 'fraud score never rejects' guardrail."""

from __future__ import annotations

import re
from decimal import Decimal

from ..errors import DomainError, ErrorCode
from ..models import Settlement, User
from ..rules import get_rule, rule_version

RANK = {"claims_handler": 1, "claims_manager": 2, "finance_approver": 3, "admin": 4}
REJECTION_WORDS = {"rejected", "repudiated", "declined", "auto_rejected"}
# A rejection may rest on substantiated facts (policy exclusion, SIU finding) but never on a model score. This is a
# wording heuristic, not proof: the authoritative control is that rejection needs a human claims manager.
_SCORE_AS_GROUND = re.compile(
    r"fraud[\s_-]*(score|risk|probability|model|rating)|auto[\s_-]*reject|risk[\s_-]*score|(ml|ai|model)[\s_-]*score", re.I)


def required_authority(amount: Decimal, conditions: list[str]) -> tuple[str, list[str]]:
    """Lowest role whose limit covers the amount and whose disallowed-conditions don't match."""
    doa = get_rule("IN-DOA-MATRIX-2026")
    tiers = {t["role"]: t for t in doa["authority_tiers"]}
    order = ["claims_handler", "claims_manager", "finance_approver"]
    reasons: list[str] = []
    for role in order:
        tier = tiers[role]
        limit = Decimal(str(tier["max_settlement_inr"]))
        blocked = sorted(set(conditions) & set(tier["disallowed_conditions"]))
        if amount > limit:
            reasons.append(f"Amount INR {amount} exceeds {role} limit INR {limit}")
            continue
        if blocked:
            reasons.append(f"{role} may not approve claims with: {', '.join(blocked)}")
            continue
        return role, reasons
    reasons.append("Amount exceeds finance approver limit — escalate to Chief Claims Officer (admin)")
    return "admin", reasons


def assert_fraud_score_never_rejects(decision: str, rationale: str, fraud_score: Decimal) -> None:
    if decision.lower() in REJECTION_WORDS or decision == "rejected":
        if _SCORE_AS_GROUND.search(rationale):
            raise DomainError(
                ErrorCode.HUMAN_REVIEW_REQUIRED,
                f"A fraud score ({fraud_score}) can never determine a claim decision. "
                "Escalate to SIU for human investigation and state substantiated grounds.",
                409,
            )


def validate_checker(user: User, settlement: Settlement, decision: str, rationale: str, fraud_score: Decimal) -> str:
    doa = get_rule("IN-DOA-MATRIX-2026")
    if decision == "rejected":
        assert_fraud_score_never_rejects(decision, rationale, fraud_score)
        if RANK.get(user.role, 0) < RANK["claims_manager"]:
            raise DomainError(
                ErrorCode.NOT_AUTHORISED,
                "Only a claims manager or above may reject a settlement (repudiation is outside handler authority)",
                403,
            )
    if doa.get("forbid_same_user_maker_checker", True) and user.id == settlement.maker_id:
        raise DomainError(
            ErrorCode.NOT_AUTHORISED,
            "Maker-checker violation: the person who prepared or adjusted this settlement cannot approve it",
            403,
        )
    need = RANK.get(settlement.required_role, 4)
    have = RANK.get(user.role, 0)
    if have < need:
        raise DomainError(
            ErrorCode.NOT_AUTHORISED,
            f"This settlement needs '{settlement.required_role}' authority; your role '{user.role}' is not sufficient",
            403,
            {"required_role": settlement.required_role, "reasons": settlement.escalation_reasons},
        )
    return rule_version("IN-DOA-MATRIX-2026")
