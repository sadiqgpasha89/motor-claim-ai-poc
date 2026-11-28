"""Rate-card pricing: the benchmark every garage estimate and AI assessment is compared against."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from ..rules import knowledge
from .calculator import q

SEVERITIES = ("minor", "moderate", "severe")


def card() -> dict[str, Any]:
    return knowledge("rate_card")


def catalog(segment: str) -> list[dict[str, Any]]:
    out = []
    for key, c in card()["components"].items():
        if Decimal(c["part_price"][segment]) <= 0:
            continue  # not applicable to this vehicle segment (e.g. HV battery on a petrol car)
        out.append(
            {
                "key": key,
                "label": c["label"],
                "category": c["category"],
                "high_risk": bool(c.get("high_risk")),
                "ev_only": bool(c.get("ev_only")),
            }
        )
    return out


def component_label(key: str) -> str:
    return card()["components"].get(key, {}).get("label", key.replace("_", " ").title())


def price_component(key: str, severity: str, segment: str) -> dict[str, Any] | None:
    rc = card()
    comp = rc["components"].get(key)
    if not comp or severity not in SEVERITIES:
        return None
    part_price = Decimal(comp["part_price"][segment])
    if part_price <= 0:
        return None
    category = comp["category"]
    action = rc["actions"][category][severity]
    rate = Decimal(rc["labour_rate_inr_per_hour"][segment])
    hours = Decimal(str(comp["labour_hours"]))
    if action == "replace":
        part, labour = part_price, hours * rate
    else:
        part = part_price * Decimal(rc["repair_part_fraction"])
        labour = hours * rate * Decimal(rc["severity_labour_factor"][severity])
    paint = Decimal(rc["paint_rate_inr_per_panel"][segment]) if comp["painted"] else Decimal("0")
    return {
        "component": key,
        "label": comp["label"],
        "category": category,
        "action": action,
        "severity": severity,
        "part": q(part),
        "labour": q(labour),
        "paint": q(paint),
        "high_risk": bool(comp.get("high_risk")),
    }


def consumables(labour_total: Decimal, paint_total: Decimal) -> Decimal:
    return q((labour_total + paint_total) * Decimal(card()["consumables_pct_of_labour_and_paint"]))
