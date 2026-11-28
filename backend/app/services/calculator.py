"""Deterministic settlement calculator. Decimal arithmetic only — no float, no LLM.

Ported from the motor-claim-ai blueprint (services/settlement/calculator.py) and decoupled from the DB."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from ..rules import get_rule, rule_version

TWO_DP = Decimal("0.01")
ZERO = Decimal("0.00")

# rate-card component categories -> depreciation catalogue keys
_CATEGORY_TO_RULE = {
    "plastic": "rubber_nylon_plastic_tyres_tubes_batteries_airbags",
    "rubber": "rubber_nylon_plastic_tyres_tubes_batteries_airbags",
    "battery": "rubber_nylon_plastic_tyres_tubes_batteries_airbags",
    "airbag": "rubber_nylon_plastic_tyres_tubes_batteries_airbags",
    "fibreglass": "fibreglass",
    "glass": "glass",
}


def q(v: Decimal) -> Decimal:
    return v.quantize(TWO_DP, rounding=ROUND_HALF_UP)


@dataclass
class SettlementLine:
    part_code: str
    description: str
    part_category: str
    line_type: str  # part | labour | paint | consumable
    approved_amount_inr: Decimal


@dataclass
class SettlementResult:
    pathway: str
    gross_assessed_inr: Decimal
    depreciation_deduction_inr: Decimal
    addon_waiver_inr: Decimal
    compulsory_excess_inr: Decimal
    voluntary_excess_inr: Decimal
    salvage_deduction_inr: Decimal
    net_payable_inr: Decimal
    is_total_loss: bool
    idv_inr: Decimal
    ctl_threshold_inr: Decimal
    trace: list[dict[str, Any]] = field(default_factory=list)
    rule_versions: dict[str, str] = field(default_factory=dict)
    citations: list[str] = field(default_factory=list)


def vehicle_age_months(first_reg: datetime, incident_at: datetime) -> int:
    if first_reg.tzinfo is None:
        first_reg = first_reg.replace(tzinfo=UTC)
    if incident_at.tzinfo is None:
        incident_at = incident_at.replace(tzinfo=UTC)
    return int(max((incident_at - first_reg).days, 0) // 30)


def _metal_rate(age_months: int, schedule: list[dict[str, Any]]) -> Decimal:
    for band in schedule:
        if age_months <= int(band["max_months"]):
            return Decimal(str(band["rate"]))
    return Decimal("0.50")


def calculate(
    *,
    lines: list[SettlementLine],
    first_registration: datetime,
    incident_at: datetime,
    idv_inr: Decimal,
    compulsory_deductible_inr: Decimal,
    voluntary_deductible_inr: Decimal,
    addons: dict[str, Any],
    salvage_value_inr: Decimal = ZERO,
    requested_pathway: str = "cashless",
) -> SettlementResult:
    dep = get_rule("IN-MOTOR-DEPRECIATION-2024")
    part_rates = dep["part_category_rates"]
    schedule = dep["metal_wood_age_schedule"]
    age = vehicle_age_months(first_registration, incident_at)

    zero_dep = bool(addons.get("zero_depreciation")) and bool(dep.get("zero_depreciation_addon_waives_part_depreciation", True))
    consumables_cover = bool(addons.get("consumables")) and bool(dep.get("consumables_addon_covers_consumables", True))

    gross = dep_total = waiver_total = ZERO
    trace: list[dict[str, Any]] = []

    for ln in lines:
        amt = q(ln.approved_amount_inr)
        gross += amt
        if ln.line_type == "labour":
            rate, note = Decimal("0.00"), "Labour carries 0% depreciation"
        elif ln.line_type == "paint":
            ratio = Decimal(str(part_rates["painting_material_component_ratio"]))
            rate, note = Decimal("0.50") * ratio, "Painting material component (50% of paint cost at 50% = 25%)"
        elif ln.line_type == "consumable":
            if consumables_cover:
                rate, note = Decimal("0.00"), "Covered under Consumables add-on (ADDON-CONS-01)"
            else:
                rate, note = Decimal("1.00"), "Consumables not payable without add-on (100% deducted)"
        elif ln.part_category == "metal":
            rate, note = _metal_rate(age, schedule), f"Metal age-graded depreciation ({age} months old)"
        else:
            key = _CATEGORY_TO_RULE.get(ln.part_category, ln.part_category)
            rate = Decimal(str(part_rates.get(key, "0.00")))
            note = f"Category '{ln.part_category}' standard rate"

        raw = q(amt * rate)
        if zero_dep and ln.line_type in {"part", "paint"} and raw > ZERO:
            waiver_total += raw
            applied = ZERO
            note += " → waived by Zero Depreciation add-on (ADDON-ZD-01)"
        else:
            applied = raw
        dep_total += applied
        trace.append(
            {
                "part_code": ln.part_code,
                "description": ln.description,
                "line_type": ln.line_type,
                "approved_amount_inr": str(amt),
                "depreciation_rate": str(rate),
                "raw_depreciation_inr": str(raw),
                "applied_depreciation_inr": str(applied),
                "net_line_inr": str(q(amt - applied)),
                "note": note,
            }
        )

    gross, dep_total, waiver_total = q(gross), q(dep_total), q(waiver_total)
    comp, vol, salvage = q(compulsory_deductible_inr), q(voluntary_deductible_inr), q(salvage_value_inr)
    idv = q(idv_inr)

    ctl_ratio = Decimal(str(dep["constructive_total_loss_idv_ratio_threshold"]))
    ctl_threshold = q(idv * ctl_ratio)
    net_repair = gross - dep_total
    is_total_loss = net_repair >= ctl_threshold or requested_pathway == "total_loss"

    if is_total_loss:
        pathway = "total_loss"
        net = q(idv - comp - vol - salvage)
        trace.append(
            {
                "step": "CTL evaluation",
                "note": f"Net repair {net_repair} vs {ctl_ratio * 100:.0f}% of IDV ({ctl_threshold}). Settled on IDV less deductibles and salvage (SEC-1-4).",
                "idv_inr": str(idv),
                "salvage_deduction_inr": str(salvage),
            }
        )
    else:
        pathway = requested_pathway
        net = q(gross - dep_total - comp - vol - salvage)

    net = max(net, ZERO)
    if not is_total_loss:
        net = min(net, idv)

    cites = ["SEC-1-1", "SEC-1-2", "SEC-1-3"]
    if zero_dep:
        cites.append("ADDON-ZD-01")
    if consumables_cover:
        cites.append("ADDON-CONS-01")
    if is_total_loss:
        cites.append("SEC-1-4")

    return SettlementResult(
        pathway=pathway,
        gross_assessed_inr=gross,
        depreciation_deduction_inr=dep_total,
        addon_waiver_inr=waiver_total,
        compulsory_excess_inr=comp,
        voluntary_excess_inr=vol,
        salvage_deduction_inr=salvage,
        net_payable_inr=net,
        is_total_loss=is_total_loss,
        idv_inr=idv,
        ctl_threshold_inr=ctl_threshold,
        trace=trace,
        rule_versions={"depreciation": rule_version("IN-MOTOR-DEPRECIATION-2024")},
        citations=cites,
    )


def scenarios(primary: SettlementResult, **kwargs: Any) -> list[dict[str, Any]]:
    """Comparative outcomes shown to the approver: reimbursement, no add-ons, constructive total loss."""
    reimb = calculate(**{**kwargs, "requested_pathway": "reimbursement"})
    bare = calculate(**{**kwargs, "addons": {"zero_depreciation": False, "consumables": False}})
    idv = primary.idv_inr
    est_salvage = kwargs.get("salvage_value_inr") or q(idv * Decimal("0.12"))
    ctl = calculate(**{**kwargs, "salvage_value_inr": est_salvage, "requested_pathway": "total_loss"})

    def row(code: str, label: str, r: SettlementResult, recommended: bool, note: str) -> dict[str, Any]:
        return {
            "code": code,
            "label": label,
            "pathway": r.pathway,
            "recommended": recommended,
            "gross_assessed_inr": str(r.gross_assessed_inr),
            "depreciation_inr": str(r.depreciation_deduction_inr),
            "net_payable_inr": str(r.net_payable_inr),
            "note": note,
        }

    return [
        row("primary", f"Recommended ({primary.pathway.replace('_', ' ')})", primary, True,
            "Policy terms, add-ons, depreciation, deductibles and IDV cap applied."),
        row("reimbursement", "Reimbursement alternative", reimb, False, "If repaired at a non-network workshop."),
        row("no_addons", "Standard tariff (no add-ons)", bare, False,
            f"Add-ons are worth INR {q(primary.net_payable_inr - bare.net_payable_inr)} to the customer on this claim."),
        row("ctl", "Constructive total loss (IDV − salvage)", ctl, primary.is_total_loss,
            f"CTL threshold is 75% of IDV = INR {primary.ctl_threshold_inr}."),
    ]
