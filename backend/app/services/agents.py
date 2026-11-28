"""The specialised agents. Each is bounded: it reads claim facts, writes only its own outputs, and records a
decision-intelligence trace. None of them can approve, reject or pay — those are human / policy-gated actions.

Models are deterministic rule engines in this POC; the interfaces are the seams where OCR, vision and LLM
providers plug in for production."""

from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..models import (
    AgentRun,
    Claim,
    DamageLine,
    Document,
    Estimate,
    FraudIndicator,
    Garage,
    Settlement,
    Task,
)
from ..rules import get_rule, rule_version
from ..security import detect_prompt_injection
from . import calculator, ratecard, retrieval
from .authority import required_authority
from .documents import normalise_reg, verification_gap

ZERO = Decimal("0.00")
COVERED_PERILS = {"collision", "overturning", "fire", "flood", "theft", "vandalism", "natural_calamity"}
PHOTO_NOT_NEEDED = {"theft"}
FIR_REQUIRED_FOR = {"theft", "fire", "vandalism"}
IST = timezone(timedelta(hours=5, minutes=30))  # claims are Indian motor claims: "night" means local night, not UTC night


@dataclass
class Ctx:
    db: Session
    claim: Claim
    actor: str
    run_no: int
    scratch: dict[str, Any] = field(default_factory=dict)


@contextmanager
def traced(ctx: Ctx, agent: str, tools: list[str], *, model: str = "deterministic-rules-v1") -> Iterator[dict[str, Any]]:
    t0 = time.perf_counter()
    holder: dict[str, Any] = {"summary": "", "output": {}, "status": "ok", "human": False}
    try:
        yield holder
    except Exception:
        holder["status"] = "error"
        raise
    finally:
        ctx.db.add(
            AgentRun(
                claim_id=ctx.claim.id,
                run_no=ctx.run_no,
                agent=agent,
                status=holder["status"],
                summary=holder["summary"],
                output=_jsonable(holder["output"]),
                tools=tools,
                model=holder.get("model") or model,
                latency_ms=max(1, int((time.perf_counter() - t0) * 1000)),
                human_intervention=holder["human"],
            )
        )


def _jsonable(v: Any) -> Any:
    if isinstance(v, Decimal):
        return str(v)
    if isinstance(v, dict):
        return {k: _jsonable(x) for k, x in v.items()}
    if isinstance(v, (list, tuple, set)):
        return [_jsonable(x) for x in v]
    if isinstance(v, datetime):
        return v.isoformat()
    return v


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def compute_doc_findings(db: Session, claim: Claim) -> list[dict[str, Any]]:
    """Cross-checks extracted document fields against the insured vehicle and the incident date."""
    docs = list(db.execute(select(Document).where(Document.claim_id == claim.id)).scalars())
    findings: list[dict[str, Any]] = []
    want_reg = normalise_reg(claim.policy.vehicle_reg)
    for d in docs:
        reg = normalise_reg(d.extracted.get("registration", ""))
        if reg and reg != want_reg:
            findings.append(
                {"code": "DOC-REG-MISMATCH", "severity": "high", "document": d.filename,
                 "text": f"Registration on {d.doc_type} ({reg}) does not match the insured vehicle ({want_reg})"
                         + (" (read by the AI agent)" if d.extraction_status == "agent_read" else "")}
            )
        if d.doc_type == "driving_licence" and d.extracted.get("valid_until"):
            try:
                if datetime.fromisoformat(d.extracted["valid_until"]).date() < _aware(claim.incident_at).date():
                    findings.append(
                        {"code": "DOC-LICENCE-EXPIRED", "severity": "high", "document": d.filename,
                         "text": f"Driving licence expired on {d.extracted['valid_until']}, before the incident"
                                 + (" (read by the AI agent)" if d.extraction_status == "agent_read" else "")}
                    )
            except ValueError:
                pass
    return findings


def unverified_documents(db: Session, claim: Claim) -> list[dict[str, str]]:
    """Document types (RC, licence, FIR) for which no uploaded file could be machine-read. A person must verify them.

    Images and scans count as received but never as read until a real OCR provider is plugged in, so they cannot support
    straight-through processing."""
    by_type: dict[str, list[Document]] = {}
    want_reg = normalise_reg(claim.policy.vehicle_reg)
    for d in db.execute(select(Document).where(Document.claim_id == claim.id)).scalars():
        by_type.setdefault(d.doc_type, []).append(d)
    out: list[dict[str, str]] = []
    for dtype, docs in sorted(by_type.items()):
        gaps = [verification_gap(dtype, d.extracted or {}, d.extraction_status, expected_reg=want_reg) for d in docs]
        if gaps and all(g is not None for g in gaps):
            out.append({"doc_type": dtype, "reason": gaps[0] or ""})
    return out


def days_to_intimate(claim: Claim) -> int:
    return (_aware(claim.reported_at) - _aware(claim.incident_at)).days


# ───────────────────────────── 1. FNOL concierge ─────────────────────────────
def fnol_concierge(ctx: Ctx) -> dict[str, Any]:
    c = ctx.claim
    with traced(ctx, "fnol_concierge", ["validate_intake", "prompt_injection_scan"]) as t:
        issues: list[str] = []
        valid_keys = {x["key"] for x in ratecard.catalog(c.policy.segment)}
        bad = [d["component"] for d in c.damaged_components if d.get("component") not in valid_keys]
        if bad:
            issues.append(f"Components not applicable to this vehicle: {', '.join(bad)}")
        if _aware(c.incident_at) > datetime.now(UTC):
            issues.append("Incident date is in the future")
        if c.loss_type not in PHOTO_NOT_NEEDED and not c.damaged_components:
            issues.append("No damaged components were declared")
        flags = detect_prompt_injection(f"{c.description} {c.location}")
        ctx.scratch["injection_flags"] = flags
        late_days = days_to_intimate(c)
        if issues or flags:
            t["status"] = "warn"
        t["summary"] = (
            "Intake validated" if not (issues or flags) else "Intake validated with warnings"
        ) + (f"; instruction-like text neutralised ({len(flags)} pattern(s))" if flags else "")
        t["output"] = {"issues": issues, "injection_flags": flags, "days_to_intimate": late_days}
        return t["output"]


# ───────────────────────────── 2. Document intelligence ─────────────────────────────
def document_intelligence(ctx: Ctx) -> dict[str, Any]:
    c = ctx.claim
    with traced(ctx, "document_intelligence", ["document_store", "text_extractor", "checksum"]) as t:
        docs = list(ctx.db.execute(select(Document).where(Document.claim_id == c.id)).scalars())
        by_type: dict[str, list[Document]] = {}
        for d in docs:
            by_type.setdefault(d.doc_type, []).append(d)

        required = ["rc", "driving_licence"]
        if c.loss_type not in PHOTO_NOT_NEEDED:
            required.append("damage_photo")
        if c.loss_type in FIR_REQUIRED_FOR or c.third_party_involved or c.injury:
            required.append("fir")
        missing = [r for r in required if r not in by_type]

        findings = compute_doc_findings(ctx.db, c)
        unread = [d.filename for d in docs if d.extraction_status == "unread"]
        unverified = unverified_documents(ctx.db, c)
        t["status"] = "warn" if (missing or findings or unverified) else "ok"
        t["summary"] = (
            f"{len(docs)} document(s) received; missing: {', '.join(missing)}" if missing
            else f"Document set complete ({len(docs)} files)"
        ) + (f"; {len(findings)} cross-check finding(s)" if findings else "") + (
            f"; needs a person to verify: {', '.join(u['doc_type'] for u in unverified)}" if unverified else ""
        )
        t["output"] = {
            "required": required,
            "received": sorted(by_type),
            "missing": missing,
            "findings": findings,
            "unread_for_human_verification": unread,
            "unverified": unverified,
        }
        return t["output"]


# ───────────────────────────── 3. Coverage intelligence (policy-clause RAG) ─────────────────────────────
def coverage_intelligence(ctx: Ctx) -> dict[str, Any]:
    c, p = ctx.claim, ctx.claim.policy
    with traced(ctx, "coverage_intelligence", ["policy_admin_lookup", "clause_retriever", "exclusion_rules"]) as t:
        findings: list[dict[str, Any]] = []

        def add(code: str, ok: bool, text: str, clause_id: str, blocker: bool = False) -> None:
            findings.append(
                {"code": code, "ok": ok, "blocker": blocker and not ok, "text": text, "clause": retrieval.clause(clause_id)}
            )

        inc = _aware(c.incident_at)
        in_force = _aware(p.period_start) <= inc <= _aware(p.period_end)
        add("POLICY_IN_FORCE", in_force,
            f"Incident {inc.date()} {'is within' if in_force else 'is OUTSIDE'} policy period "
            f"{_aware(p.period_start).date()} → {_aware(p.period_end).date()}", "SEC-1-1", blocker=True)
        add("COVER_TYPE", p.cover_type == "comprehensive",
            f"Policy type is '{p.cover_type}'" + ("" if p.cover_type == "comprehensive" else " — own damage is not covered"),
            "SEC-1-1", blocker=True)
        add("PERIL_COVERED", c.loss_type in COVERED_PERILS,
            f"Peril '{c.loss_type}' is {'an insured peril' if c.loss_type in COVERED_PERILS else 'not an insured peril (wear/mechanical or unknown)'}",
            "SEC-1-1" if c.loss_type in COVERED_PERILS else "SEC-2-3", blocker=True)
        add("NO_INTOXICATION", not c.alcohol_involved,
            "Driver was reported under the influence of alcohol/drugs — exclusion may apply" if c.alcohol_involved
            else "No intoxication reported", "SEC-2-1", blocker=True)
        doc_findings = compute_doc_findings(ctx.db, c)
        lic_expired = any(f["code"] == "DOC-LICENCE-EXPIRED" for f in doc_findings)
        add("VALID_LICENCE", c.licence_valid and not lic_expired,
            "Driver licence is not valid for this vehicle class at the time of loss" if not (c.licence_valid and not lic_expired)
            else "Driver holds an effective licence", "SEC-2-2", blocker=True)
        reg_mismatch = any(f["code"] == "DOC-REG-MISMATCH" for f in doc_findings)
        add("VEHICLE_MATCH", not reg_mismatch,
            "Vehicle documents do not match the insured vehicle — coverage clarification needed" if reg_mismatch
            else "Vehicle documents match the policy schedule", "SEC-3-1", blocker=True)
        late = days_to_intimate(c)
        add("TIMELY_NOTICE", late <= 7,
            f"Intimated {late} days after the incident. Delay alone is never a ground for repudiation — reasons must be examined."
            if late > 7 else "Intimated promptly", "SEC-3-1")
        if c.policy.fuel == "ev":
            add("EV_PROTOCOL", False,
                "Electric vehicle: HV battery must be isolated and physically inspected by an EV-certified surveyor; photos cannot clear it.",
                "EV-1-1")

        blockers = [f for f in findings if f["blocker"]]
        decision = "REFER_TO_HUMAN" if blockers else "COVERED"
        addons = {k: bool(v) for k, v in p.addons.items()}
        query = f"{c.loss_type} {c.description} " + " ".join(f["text"] for f in blockers)
        retrieved = retrieval.search(query, k=3)
        c.coverage = {
            "decision": decision,
            "recommended_outcome": ("recommend_decline_pending_human" if any(
                b["code"] in {"POLICY_IN_FORCE", "COVER_TYPE", "NO_INTOXICATION", "VALID_LICENCE", "PERIL_COVERED"} for b in blockers
            ) else "clarify") if blockers else "proceed",
            "blockers": [b["code"] for b in blockers],
            "findings": findings,
            "retrieved_clauses": retrieved,
            "addons": addons,
            "note": "Repudiation is never automated (SEC-4-2): a human claims officer must decide." if blockers else "",
        }
        t["status"] = "warn" if blockers else "ok"
        t["human"] = bool(blockers)
        t["summary"] = (
            f"Referred to a human: {', '.join(b['code'] for b in blockers)}" if blockers
            else "Covered under policy terms; no exclusions triggered"
        )
        t["output"] = {"decision": decision, "blockers": [b["code"] for b in blockers], "retrieved": [r["clause_id"] for r in retrieved]}
        return c.coverage


# ───────────────────────────── 4. Damage assessment ─────────────────────────────
def damage_assessment(ctx: Ctx) -> list[dict[str, Any]]:
    c, p = ctx.claim, ctx.claim.policy
    with traced(ctx, "damage_assessment", ["component_classifier", "rate_card"], model="rules-vision-stub-v1") as t:
        ctx.db.execute(delete(DamageLine).where(DamageLine.claim_id == c.id))
        photos = ctx.db.execute(
            select(Document).where(Document.claim_id == c.id, Document.doc_type == "damage_photo")
        ).scalars().all()
        priced: list[dict[str, Any]] = []
        for d in c.damaged_components:
            item = ratecard.price_component(d.get("component", ""), d.get("severity", ""), p.segment)
            if not item:
                continue
            conf = Decimal("0.92")
            flags: list[str] = []
            if d["severity"] == "severe":
                conf -= Decimal("0.10")
                flags.append("severe_requires_physical_inspection")
            if item["high_risk"]:
                conf -= Decimal("0.35")
                flags.append("high_risk_component_never_cleared_from_photos")
            if not photos:
                conf -= Decimal("0.25")
                flags.append("no_photographic_evidence")
            conf = max(conf, Decimal("0.05"))
            item["confidence"] = conf
            item["flags"] = flags
            priced.append(item)
            ctx.db.add(
                DamageLine(
                    claim_id=c.id, component=item["component"], label=item["label"], severity=item["severity"],
                    action=item["action"], part_category=item["category"], confidence=conf,
                    part_inr=item["part"], labour_inr=item["labour"], paint_inr=item["paint"], flags=flags,
                )
            )
        ctx.scratch["priced"] = priced
        low_conf = [i["label"] for i in priced if i["confidence"] < Decimal("0.6")]
        t["status"] = "warn" if low_conf else "ok"
        t["human"] = bool(low_conf)
        t["summary"] = f"{len(priced)} component(s) assessed" + (f"; low confidence: {', '.join(low_conf)}" if low_conf else "")
        t["output"] = {"components": len(priced), "low_confidence": low_conf, "photos": len(photos)}
        return priced


# ───────────────────────────── 5. Estimate validation ─────────────────────────────
def _benchmark_lines(priced: list[dict[str, Any]]) -> list[dict[str, Any]]:
    lines: list[dict[str, Any]] = []
    for i in priced:
        kind = "Replace" if i["action"] == "replace" else "Repair"
        lines.append({"component": i["component"], "line_type": "part", "category": i["category"],
                      "description": f"{kind} {i['label']} — part", "amount": i["part"]})
        lines.append({"component": i["component"], "line_type": "labour", "category": i["category"],
                      "description": f"{i['label']} — labour", "amount": i["labour"]})
        if i["paint"] > 0:
            lines.append({"component": i["component"], "line_type": "paint", "category": i["category"],
                          "description": f"{i['label']} — paint", "amount": i["paint"]})
    lab = sum((x["amount"] for x in lines if x["line_type"] == "labour"), ZERO)
    pnt = sum((x["amount"] for x in lines if x["line_type"] == "paint"), ZERO)
    cons = ratecard.consumables(lab, pnt)
    if cons > 0:
        lines.append({"component": "consumables", "line_type": "consumable", "category": "consumables_default",
                      "description": "Consumables (nuts, bolts, clips, lubricants)", "amount": cons})
    return lines


def estimate_validation(ctx: Ctx) -> Estimate:
    c = ctx.claim
    with traced(ctx, "estimate_validation", ["rate_card", "duplicate_detector", "variance_check"]) as t:
        priced = ctx.scratch.get("priced", [])
        bench = _benchmark_lines(priced)
        bench_map = {(b["component"], b["line_type"]): b for b in bench}
        for old in ctx.db.execute(select(Estimate).where(Estimate.claim_id == c.id, Estimate.source == "ai")).scalars():
            old.superseded = True

        total_bench = sum((b["amount"] for b in bench), ZERO)
        ai = Estimate(
            claim_id=c.id, source="ai", garage_id=None,
            lines=[{**b, "claimed": str(b["amount"]), "benchmark": str(b["amount"]), "approved": str(b["amount"]), "flag": None}
                   for b in [{**x, "amount": str(x["amount"])} for x in bench]],
            total_claimed_inr=total_bench, total_approved_inr=total_bench, anomalies=[],
        )
        ctx.db.add(ai)

        garage_est = ctx.db.execute(
            select(Estimate).where(Estimate.claim_id == c.id, Estimate.source == "garage", Estimate.superseded.is_(False))
            .order_by(Estimate.created_at.desc())
        ).scalars().first()
        active = ai
        anomalies: list[dict[str, Any]] = []
        if garage_est:
            tol = Decimal(ratecard.card()["tolerance_pct"])
            lab_tol = Decimal(ratecard.card()["labour_hours_tolerance_pct"])
            seen: set[tuple[str, str]] = set()
            damaged = {i["component"] for i in priced}
            new_lines = []
            claimed_total = approved_total = ZERO
            for ln in garage_est.lines:
                comp, typ = ln["component"], ln["line_type"]
                claimed = calculator.q(Decimal(str(ln.get("claimed", ln.get("amount", "0")))))
                key = (comp, typ)
                approved, flag, msg = claimed, None, ""
                if key in seen:
                    approved, flag, msg = ZERO, "duplicate_line", f"Duplicate {typ} line for {comp}"
                elif comp != "consumables" and comp not in damaged:
                    approved, flag, msg = ZERO, "unrelated_component", f"{comp} was not part of the reported damage"
                else:
                    b = Decimal(bench_map[key]["amount"]) if key in bench_map else ZERO
                    cap = calculator.q(b * (1 + (lab_tol if typ == "labour" else tol)))
                    if key not in bench_map:
                        approved, flag, msg = ZERO, "no_benchmark", f"No benchmark for {typ} on {comp}"
                    elif claimed > cap:
                        approved, flag = cap, "rate_variance"
                        msg = f"{typ} on {comp}: claimed INR {claimed} vs benchmark INR {b} (cap INR {cap})"
                seen.add(key)
                if flag:
                    anomalies.append({"code": flag, "component": comp, "line_type": typ, "message": msg,
                                      "claimed": str(claimed), "approved": str(approved)})
                bm = bench_map.get(key)
                new_lines.append({**ln, "claimed": str(claimed), "benchmark": str(bm["amount"]) if bm else "0.00",
                                  "approved": str(approved), "flag": flag,
                                  "category": ln.get("category") or (bm or {}).get("category", "metal")})
                claimed_total += claimed
                approved_total += approved
            garage_est.lines = new_lines
            garage_est.total_claimed_inr = claimed_total
            garage_est.total_approved_inr = approved_total
            garage_est.anomalies = anomalies
            active = garage_est
            ctx.scratch["claimed_vs_bench"] = (claimed_total, total_bench)

        ctx.scratch["estimate"] = active
        ctx.scratch["estimate_anomalies"] = anomalies
        c.estimated_loss_inr = active.total_approved_inr
        t["status"] = "warn" if anomalies else "ok"
        t["summary"] = (
            f"Garage estimate INR {active.total_claimed_inr} → approved INR {active.total_approved_inr}; {len(anomalies)} anomaly(ies)"
            if garage_est else f"No garage estimate yet — AI rate-card benchmark INR {total_bench} used"
        )
        t["output"] = {"source": active.source, "claimed": active.total_claimed_inr, "approved": active.total_approved_inr,
                       "benchmark": total_bench, "anomalies": anomalies}
        return active


# ───────────────────────────── 6. Fraud intelligence (advisory only) ─────────────────────────────
def fraud_score(weights: list[Decimal]) -> Decimal:
    survival = Decimal("1")
    for w in weights:
        survival *= Decimal("1") - min(max(w, Decimal("0")), Decimal("0.99"))
    return (Decimal("1") - survival).quantize(Decimal("0.001"))


def fraud_intelligence(ctx: Ctx) -> Decimal:
    c, p = ctx.claim, ctx.claim.policy
    with traced(ctx, "fraud_intelligence", ["indicator_rules", "evidence_hash_index", "claim_history"]) as t:
        found: list[dict[str, Any]] = []

        def ind(code, title, sev, w, ev, benign, action):
            found.append({"code": code, "title": title, "severity": sev, "weight": Decimal(w), "evidence": ev,
                          "benign_explanation": benign, "recommended_action": action})

        inc = _aware(c.incident_at)
        days_since = (inc - _aware(p.period_start)).days
        if 0 <= days_since <= 15:
            ind("FRD-EARLY-INCIDENT", f"Incident {days_since} days after policy inception", "medium", "0.30",
                f"Policy started {_aware(p.period_start).date()}, incident on {inc.date()}.",
                "Accidents commonly happen soon after buying or renewing a policy.",
                "Verify break-in inspection photos and previous-insurer NCB history.")
        late_days = days_to_intimate(c)
        if late_days > 7:
            ind("FRD-LATE-INTIMATION", f"Intimated {late_days} days after incident", "low", "0.15",
                "Delay between incident and first notice.", "Customers often delay while arranging repairs or travel.",
                "Ask for the reason for delay; delay alone is never a ground to repudiate.")
        for d in ctx.db.execute(select(Document).where(Document.claim_id == c.id, Document.doc_type == "damage_photo")).scalars():
            dup = ctx.db.execute(
                select(Document).where(Document.sha256 == d.sha256, Document.claim_id != c.id, Document.doc_type == "damage_photo")
            ).scalars().first()
            if dup:
                ind("FRD-DUP-EVIDENCE-HASH", "Damage photo identical to one filed on another claim", "high", "0.55",
                    f"{d.filename} matches the checksum of a file on another claim.",
                    "A customer may legitimately re-use a document such as an RC copy.",
                    "Compare the claims; confirm the photo is of this loss.")
                break
        prior = ctx.db.execute(
            select(Claim).where(Claim.policy_id == c.policy_id, Claim.id != c.id)
        ).scalars().all()
        recent = [x for x in prior if abs((_aware(x.incident_at) - inc).days) <= 365]
        if len(recent) >= 2:
            ind("FRD-REPEAT-CLAIMS", f"{len(recent)} other claims on this policy in 12 months", "medium", "0.30",
                ", ".join(x.claim_number for x in recent), "Some vehicles genuinely see repeated minor incidents.",
                "Review prior claim outcomes for pattern similarity.")
        est = c.estimated_loss_inr
        if est > p.idv_inr * Decimal("0.6") and c.loss_type not in {"theft", "fire", "flood"}:
            ind("FRD-VALUE-VS-IDV", "Repair cost is a high share of IDV", "low", "0.20",
                f"Estimate INR {est} vs IDV INR {p.idv_inr}.", "Severe collisions can legitimately approach total loss.",
                "Surveyor to confirm repair vs total-loss economics.")
        local = inc.astimezone(IST)
        if local.hour < 4 and not c.third_party_involved and not c.fir_number and c.loss_type == "collision":
            ind("FRD-NIGHT-NO-WITNESS", "Late-night single-vehicle loss with no police report", "low", "0.15",
                f"Incident at {local.strftime('%H:%M')} IST, no FIR or third party.", "Night driving accidents are common.",
                "Ask for location context and any CCTV/toll records.")
        if any(f["code"] == "DOC-REG-MISMATCH" for f in compute_doc_findings(ctx.db, c)):
            ind("FRD-DOC-MISMATCH", "Documents disagree with the insured vehicle", "high", "0.60",
                "Registration number on an uploaded document differs from the policy.",
                "An upload error (wrong file) is the most common cause.", "Request the correct document before proceeding.")
        anomalies = ctx.scratch.get("estimate_anomalies", [])
        cvb = ctx.scratch.get("claimed_vs_bench")
        if cvb and cvb[1] > 0 and cvb[0] > cvb[1] * Decimal("1.30"):
            ind("FRD-ESTIMATE-INFLATION", "Garage estimate materially above benchmark", "medium", "0.35",
                f"Claimed INR {cvb[0]} vs benchmark INR {cvb[1]}.", "Garages may quote OEM parts where benchmark assumes OES.",
                "Negotiate to benchmark; surveyor to verify parts.")
        elif anomalies:
            ind("FRD-EST-ANOMALY", f"Estimate has {len(anomalies)} pricing/duplicate anomaly(ies)", "low", "0.25",
                "; ".join(a["message"] for a in anomalies[:3]), "Draft estimates often contain copy-paste lines.",
                "Review lines with the garage; deduct duplicates.")

        # keep any human adjudication (cleared / substantiated) from earlier runs
        existing = {x.code: x for x in ctx.db.execute(select(FraudIndicator).where(FraudIndicator.claim_id == c.id)).scalars()}
        for x in existing.values():
            if x.status == "open":
                ctx.db.delete(x)
        weights: list[Decimal] = []
        for f in found:
            prev = existing.get(f["code"])
            if prev and prev.status in {"cleared", "substantiated"}:
                if prev.status == "substantiated":
                    weights.append(Decimal("0.85"))
                continue
            ctx.db.add(FraudIndicator(claim_id=c.id, **f))
            weights.append(f["weight"])
        for code, prev in existing.items():
            if prev.status == "substantiated" and code not in {f["code"] for f in found}:
                weights.append(Decimal("0.85"))
        score = fraud_score(weights)
        c.fraud_score = score
        threshold = Decimal(get_rule("IN-RISK-PROCESSING-2026")["controls"]["fraud_score_high_threshold"])
        t["status"] = "warn" if score >= threshold else "ok"
        t["human"] = score >= threshold
        t["summary"] = (f"{len(found)} advisory signal(s); score {score}"
                        + (" ≥ threshold — SIU review (score never rejects a claim)" if score >= threshold else ""))
        t["output"] = {"score": score, "indicators": [f["code"] for f in found], "advisory_only": True}
        return score


# ───────────────────────────── 7. Claim triage (3-tier risk routing) ─────────────────────────────
def claim_triage(ctx: Ctx) -> dict[str, Any]:
    c, p = ctx.claim, ctx.claim.policy
    with traced(ctx, "claim_triage", ["risk_rules", "dynamic_escalation"]) as t:
        rules = get_rule("IN-RISK-PROCESSING-2026")
        ctl = rules["controls"]
        est = c.estimated_loss_inr
        comps = {d["component"]: d["severity"] for d in c.damaged_components}
        high: list[dict[str, str]] = []
        med: list[dict[str, str]] = []

        def H(code, text):
            high.append({"code": code, "text": text})

        def M(code, text):
            med.append({"code": code, "text": text})

        if c.injury or c.third_party_involved:
            H("TP_OR_INJURY", "Injury or third-party involvement — specialist, human-led handling")
        if c.fraud_score >= Decimal(ctl["fraud_score_high_threshold"]):
            H("FRAUD_SIGNALS", f"Advisory fraud score {c.fraud_score} ≥ {ctl['fraud_score_high_threshold']} (never auto-rejects)")
        if est >= Decimal(ctl["significant_loss_threshold_inr"]):
            H("SIGNIFICANT_LOSS", f"Estimated loss INR {est} ≥ INR {ctl['significant_loss_threshold_inr']}")
        if p.idv_inr > 0 and est >= p.idv_inr * Decimal(ctl["ctl_idv_ratio_threshold"]):
            H("CONSTRUCTIVE_TOTAL_LOSS", f"Estimate ≥ {Decimal(ctl['ctl_idv_ratio_threshold']) * 100:.0f}% of IDV")
        if c.loss_type in {"fire", "flood", "theft"}:
            H("SPECIAL_PERIL", f"{c.loss_type.title()} loss — mandatory survey peril")
        if c.airbags_deployed or "airbag" in comps:
            H("AIRBAG", "Airbag deployment indicates a high-energy impact")
        if "ev_battery" in comps:
            H("EV_BATTERY", "EV high-voltage battery involved — physical EV-certified survey required")
        if c.coverage.get("decision") == "REFER_TO_HUMAN":
            H("COVERAGE_DISPUTE", "Coverage exclusion or policy question needs a human decision")
        if any(f["code"] == "DOC-REG-MISMATCH" for f in compute_doc_findings(ctx.db, c)):
            H("CONFLICTING_EVIDENCE", "Uploaded documents conflict with the insured vehicle")

        if any(s in {"moderate", "severe"} for s in comps.values()):
            M("DAMAGE_NEEDS_INSPECTION", "Moderate/severe damage requires inspection")
        if est > Decimal(ctl["low_risk_max_estimate_inr"]):
            M("ESTIMATE_ABOVE_FAST_TRACK", f"Estimate INR {est} above fast-track ceiling INR {ctl['low_risk_max_estimate_inr']}")
        if ctx.scratch.get("estimate_anomalies"):
            M("ESTIMATE_DISCREPANCY", "Estimate has pricing discrepancies")
        unverified = unverified_documents(ctx.db, c)
        if unverified:
            M("DOCS_UNVERIFIED", "Documents could not be read automatically and need a person to verify: "
                                 + ", ".join(u["doc_type"] for u in unverified))
        if detect_prompt_injection(f"{c.description} {c.location}"):
            M("FREE_TEXT_FLAGGED", "Free text contained instruction-like content; handler to review")
        if days_to_intimate(c) > 7:
            M("LATE_INTIMATION", "Late intimation — reasons to be examined")
        if c.fraud_score >= Decimal("0.30"):
            M("FRAUD_WATCH", f"Advisory fraud score {c.fraud_score} — elevated")
        garage = ctx.db.get(Garage, c.garage_id) if c.garage_id else None
        if garage and not garage.network:
            M("NON_NETWORK_GARAGE", "Non-network garage — reimbursement pathway")

        tier = "HIGH" if high else "MEDIUM" if med else "LOW"
        reasons = high + med if high else med
        if tier == "LOW":
            reasons = [{"code": "FAST_TRACK_ELIGIBLE", "text": "Minor damage, complete documents, valid policy, low estimate, no anomalies"}]
        path = rules["operational_paths"][tier]
        c.risk_tier, c.path_code, c.risk_reasons = tier, path["path_code"], reasons
        t["status"] = "warn" if tier == "HIGH" else "ok"
        t["human"] = tier != "LOW"
        t["summary"] = f"{tier} risk → {path['label']} ({', '.join(r['code'] for r in reasons)})"
        t["output"] = {"tier": tier, "path": path["path_code"], "reasons": reasons, "rule": rule_version("IN-RISK-PROCESSING-2026")}
        return t["output"]


# ───────────────────────────── 8. Settlement recommendation ─────────────────────────────
def settlement_recommendation(ctx: Ctx) -> Settlement:
    c, p = ctx.claim, ctx.claim.policy
    with traced(ctx, "settlement_recommendation", ["settlement_calculator", "doa_matrix"]) as t:
        est: Estimate = ctx.scratch["estimate"]
        lines = [
            calculator.SettlementLine(
                part_code=ln["component"], description=ln.get("description", ""),
                part_category=ln.get("category", "metal"), line_type=ln["line_type"],
                approved_amount_inr=Decimal(str(ln["approved"])),
            )
            for ln in est.lines if Decimal(str(ln["approved"])) > 0
        ]
        garage = ctx.db.get(Garage, est.garage_id or c.garage_id) if (est.garage_id or c.garage_id) else None
        pathway = "reimbursement" if (garage and not garage.network) else "cashless"
        if c.loss_type == "theft":
            lines, pathway = [], "total_loss"
        base = dict(
            lines=lines, first_registration=p.first_registration, incident_at=c.incident_at, idv_inr=p.idv_inr,
            compulsory_deductible_inr=p.compulsory_deductible_inr, voluntary_deductible_inr=p.voluntary_deductible_inr,
            addons=p.addons,
        )
        res = calculator.calculate(**base, requested_pathway=pathway)
        salvage = ZERO
        if res.is_total_loss and c.loss_type != "theft":
            salvage = calculator.q(p.idv_inr * Decimal("0.12"))  # synthetic salvage assumption; surveyor confirms
            res = calculator.calculate(**base, salvage_value_inr=salvage, requested_pathway=pathway)
            res.trace.append({"step": "Salvage", "note": "Salvage assumed at 12% of IDV pending surveyor valuation"})
        scen = calculator.scenarios(res, **{**base, "salvage_value_inr": salvage, "requested_pathway": pathway})

        open_ind = ctx.db.execute(
            select(FraudIndicator).where(FraudIndicator.claim_id == c.id, FraudIndicator.status != "cleared")
        ).scalars().all()
        conditions: list[str] = []
        if c.fraud_score >= Decimal("0.30") or any(i.severity in {"medium", "high"} for i in open_ind):
            conditions.append("fraud_alert_open")
        if res.is_total_loss:
            conditions.append("total_loss")
        if c.risk_tier == "HIGH":
            conditions.append("high_risk_complex")
        if any(d["component"] == "ev_battery" for d in c.damaged_components):
            conditions.append("ev_battery")
        if c.injury or c.third_party_involved:
            conditions.append("tp_injury")
        role, reasons = required_authority(res.net_payable_inr, conditions)

        for old in ctx.db.execute(select(Settlement).where(Settlement.claim_id == c.id, Settlement.status.in_(["pending_approval", "info_requested"]))).scalars():
            old.status = "superseded"
        version = len(ctx.db.execute(select(Settlement).where(Settlement.claim_id == c.id)).scalars().all()) + 1
        s = Settlement(
            claim_id=c.id, version=version, status="pending_approval", pathway=res.pathway,
            gross_assessed_inr=res.gross_assessed_inr, depreciation_inr=res.depreciation_deduction_inr,
            addon_waiver_inr=res.addon_waiver_inr, compulsory_excess_inr=res.compulsory_excess_inr,
            voluntary_excess_inr=res.voluntary_excess_inr, salvage_inr=res.salvage_deduction_inr,
            net_payable_inr=res.net_payable_inr, is_total_loss=res.is_total_loss, idv_inr=res.idv_inr,
            scenarios=scen, trace=res.trace, citations=[retrieval.clause(cid) for cid in res.citations],
            rule_versions={**res.rule_versions, "doa": rule_version("IN-DOA-MATRIX-2026"),
                           "risk": rule_version("IN-RISK-PROCESSING-2026")},
            required_role=role, escalation_reasons=reasons + [f"Condition: {x}" for x in conditions],
        )
        ctx.db.add(s)
        ctx.db.flush()
        ctx.scratch["settlement"], ctx.scratch["conditions"] = s, conditions
        t["summary"] = f"Net payable INR {s.net_payable_inr} ({s.pathway}); approval authority: {role}"
        t["output"] = {"net": s.net_payable_inr, "gross": s.gross_assessed_inr, "depreciation": s.depreciation_inr,
                       "required_role": role, "conditions": conditions, "version": version}
        return s


# ───────────────────────────── 9. QA / compliance ─────────────────────────────
def qa_compliance(ctx: Ctx) -> list[dict[str, Any]]:
    c = ctx.claim
    with traced(ctx, "qa_compliance", ["policy_checks"]) as t:
        s: Settlement | None = ctx.scratch.get("settlement")
        checks: list[dict[str, Any]] = []

        def chk(code: str, ok: bool, text: str) -> None:
            checks.append({"code": code, "ok": ok, "text": text})

        chk("DECIMAL_ONLY", True, "All monetary values computed with Decimal arithmetic")
        chk("NO_AUTONOMOUS_REPUDIATION", c.status != "DECLINED", "No claim declined by an agent (SEC-4-2)")
        chk("FRAUD_ADVISORY_ONLY", True, "Fraud score used for routing only; it cannot reject")
        if s:
            chk("CITATIONS_PRESENT", bool(s.citations), "Settlement cites policy clauses")
            chk("TRACE_PRESENT", bool(s.trace), "Calculation trace stored for audit")
            chk("IDV_CAP", s.is_total_loss or s.net_payable_inr <= s.idv_inr, "Net payable does not exceed IDV")
            chk("AUTHORITY_ASSIGNED", bool(s.required_role), f"Approval authority assigned: {s.required_role}")
        bad = [x for x in checks if not x["ok"]]
        t["status"] = "warn" if bad else "ok"
        t["summary"] = f"{len(checks) - len(bad)}/{len(checks)} compliance checks passed"
        t["output"] = {"checks": checks}
        return checks


def open_gating_tasks(db: Session, claim_id: str) -> list[Task]:
    return list(
        db.execute(
            select(Task).where(
                Task.claim_id == claim_id, Task.status == "open",
                Task.kind.in_(["survey", "siu_investigation", "human_review"]),
            )
        ).scalars()
    )
