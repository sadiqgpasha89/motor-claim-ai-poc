"""Synthetic demo dataset. Every claim is pushed through the real orchestrator so the seeded state is exactly
what the pipeline would produce — nothing is hand-written into result tables."""

from __future__ import annotations

import contextlib
import io
import logging
import random
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from .config import get_settings
from .models import Claim, Document, Garage, Policy, Task, User
from .scenarios import HOLDERS, POLICIES, SCENARIOS
from .security import hash_password
from .services import audit, documents, orchestrator, samples
from .services.agents import IST

log = logging.getLogger("motorclaim.seed")
NOW = lambda: datetime.now(UTC)  # noqa: E731


def _months(n: int) -> datetime:
    return NOW() - timedelta(days=30 * n)


def seed_if_empty(db: Session) -> bool:
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        # Several serverless instances can start together against one shared database: only one may seed.
        db.execute(text("select pg_advisory_xact_lock(7270011)"))
    if db.execute(select(func.count()).select_from(User)).scalar_one() > 0:
        return False
    with _deterministic_ids():
        seed(db)
    return True


@contextlib.contextmanager
def _deterministic_ids():
    """Seed ids are reproducible, so every serverless instance that seeds its own copy issues the same user and claim
    ids. Tokens issued by one instance stay valid on another. Runtime-created records use real random ids."""
    rng, original = random.Random(20261128), uuid.uuid4
    uuid.uuid4 = lambda: uuid.UUID(int=rng.getrandbits(128), version=4)  # type: ignore[assignment]
    try:
        yield
    finally:
        uuid.uuid4 = original  # type: ignore[assignment]


def seed(db: Session) -> None:
    """Replays the synthetic dataset with the offline provider pinned, so a cold start never calls a model."""
    from .services.agentic import runtime
    from .services.agentic.providers import HEURISTIC

    with runtime.using(HEURISTIC):
        _seed(db)


def _seed(db: Session) -> None:
    pw = hash_password(get_settings().demo_password)
    g_net = Garage(name="AutoCare Whitefield", city="Bengaluru", network=True)
    g_ev = Garage(name="VoltWorks EV Centre", city="Bengaluru", network=True, ev_certified=True)
    g_out = Garage(name="Roadside Repairs", city="Mysuru", network=False)
    db.add_all([g_net, g_ev, g_out])
    db.flush()

    def user(email: str, name: str, role: str, garage: Garage | None = None) -> User:
        u = User(email=email, name=name, role=role, password_hash=pw, garage_id=garage.id if garage else None)
        db.add(u)
        return u

    aarav = user("policyholder@demo.in", "Aarav Mehta", "policyholder")
    priya = user("policyholder2@demo.in", "Priya Nair", "policyholder")
    fnol = user("fnol@demo.in", "Farah Khan", "fnol_executive")
    h1 = user("handler@demo.in", "Hari Prasad", "claims_handler")
    h2 = user("handler2@demo.in", "Hema Rao", "claims_handler")
    surveyor = user("surveyor@demo.in", "Sanjay Kulkarni", "surveyor")
    garage_u = user("garage@demo.in", "AutoCare Service Desk", "garage", g_net)
    user("garage.ev@demo.in", "VoltWorks Service Desk", "garage", g_ev)
    siu = user("siu@demo.in", "Sneha Iyer", "siu_investigator")
    manager = user("manager@demo.in", "Manoj Varma", "claims_manager")
    finance = user("finance@demo.in", "Fatima Sheikh", "finance_approver")
    user("auditor@demo.in", "Arvind Sen", "auditor")
    user("admin@demo.in", "Admin", "admin")
    extra_holders = {k: user(email, name, "policyholder") for k, (email, name) in HOLDERS.items()}
    db.flush()

    def policy(holder: User, reg: str, make: str, model: str, seg: str, fuel: str, idv: str, age_m: int, addons: dict,
               start_days_ago: int = 180, end_days_ahead: int = 185, cls: str = "private_car_under_1500cc", ded: str = "1000.00") -> Policy:
        p = Policy(
            policy_number=f"POL-DEMO-{uuid.uuid4().hex[:6].upper()}", holder_user_id=holder.id, holder_name=holder.name,
            vehicle_reg=reg, make=make, model=model, segment=seg, fuel=fuel, vehicle_class=cls,
            first_registration=_months(age_m), idv_inr=Decimal(idv), period_start=NOW() - timedelta(days=start_days_ago),
            period_end=NOW() + timedelta(days=end_days_ahead), addons=addons, compulsory_deductible_inr=Decimal(ded),
        )
        db.add(p)
        return p

    zd = {"zero_depreciation": True, "consumables": True, "rsa": True}
    p_creta = policy(aarav, "KA01AB1234", "Hyundai", "Creta", "economy", "diesel", "780000", 18, zd)
    p_swift = policy(aarav, "KA05MN4321", "Maruti", "Swift", "economy", "petrol", "420000", 48, {"rsa": True})
    p_city = policy(aarav, "KA02ZZ7777", "Honda", "City", "economy", "petrol", "900000", 14, {}, start_days_ago=10, end_days_ahead=355)
    p_bmw = policy(priya, "KA03XY9999", "BMW", "3 Series", "premium", "petrol", "2400000", 24, zd, ded="2000.00")
    p_ev = policy(priya, "KA51EV2026", "Tata", "Nexon EV", "ev", "ev", "1450000", 12, zd, cls="ev_private_car", ded="1500.00")
    p_lapsed = policy(priya, "KA09QW1111", "Maruti", "Baleno", "economy", "petrol", "520000", 30, {}, start_days_ago=400, end_days_ahead=-35)
    p_i20 = policy(aarav, "KA03HH2020", "Hyundai", "i20", "economy", "petrol", "650000", 20, zd)
    p_alto = policy(aarav, "KA04OL1000", "Maruti", "Alto", "economy", "petrol", "120000", 108, {})
    pols = {"creta": p_creta, "swift": p_swift, "city": p_city, "bmw": p_bmw, "ev": p_ev, "lapsed": p_lapsed, "i20": p_i20, "alto": p_alto}
    holders = {"aarav": aarav, "priya": priya, **extra_holders}
    for key, spec in POLICIES.items():
        pols[key] = policy(extra_holders[spec["holder"]], spec["reg"], spec["make"], spec["model"], spec["seg"], spec["fuel"], spec["idv"], spec["age"],
                           spec["addons"], start_days_ago=spec.get("start", 180), end_days_ahead=spec.get("end", 185),
                           cls=spec.get("cls", "private_car_under_1500cc"), ded=spec.get("ded", "1000.00"))
    db.flush()

    def docs(claim: Claim, who: User, *, skip: tuple[str, ...] = (), photo_bytes: bytes | None = None, lic_expiry: str = "2031-03-31") -> bytes:
        p = claim.policy
        reg = p.vehicle_reg
        photo = photo_bytes or samples.damage_photo(
            samples.zone_for(claim.loss_type, [d["component"] for d in claim.damaged_components]), int(claim.claim_number[-2:]) % 6, claim.claim_number)
        files = {
            "rc": (f"rc_{claim.claim_number}.txt", f"Registration Number: {reg}\nOwner: {p.holder_name}\nChassis: MA3{uuid.uuid4().hex[:10].upper()}\nRef: {claim.claim_number}\n".encode()),
            "driving_licence": (f"dl_{claim.claim_number}.txt", f"Licence Number: KA0120{uuid.uuid4().int % 10**9:09d}\nName: {p.holder_name}\nValid Until: {lic_expiry}\nRef: {claim.claim_number}\n".encode()),
            "damage_photo": (f"damage_{claim.claim_number}.png", photo),
            "fir": (f"fir_{claim.claim_number}.txt", f"FIR Number: {claim.fir_number or 'FIR-' + uuid.uuid4().hex[:6].upper()}\nName: {p.holder_name}\nRef: {claim.claim_number}\n".encode()),
        }
        for dtype, (fname, data) in files.items():
            if dtype in skip:
                continue
            if dtype == "fir" and not (claim.loss_type in {"theft", "fire", "vandalism"} or claim.third_party_involved or claim.injury):
                continue
            sha, rel = documents.store(claim.id, fname, data)
            fields, status, conf = documents.extract(fname, data)
            db.add(Document(claim_id=claim.id, doc_type=dtype, filename=fname, size_bytes=len(data), sha256=sha, storage_path=rel, content=data,
                            extracted=fields, extraction_status=status, confidence=conf, uploaded_by=who.id))
        db.flush()
        return photo

    def make_claim(pol: Policy, holder: User, loss: str, days_ago: float, comps: list[tuple[str, str]], *, desc: str, loc: str,
                   hour: int | None = None, garage: Garage | None = None, reported_days_after: float = 0.5, **flags) -> Claim:
        inc = NOW() - timedelta(days=days_ago)
        if hour is not None:  # the hour is local (IST) wall-clock time; incidents are stored in UTC
            inc = inc.astimezone(IST).replace(hour=hour, minute=20).astimezone(UTC)
        c = Claim(
            claim_number=orchestrator.new_claim_number(db), policy_id=pol.id, claimant_user_id=holder.id, status="SUBMITTED",
            loss_type=loss, incident_at=inc, reported_at=min(inc + timedelta(days=reported_days_after), NOW()), location=loc, description=desc,
            driver_name=holder.name, damaged_components=[{"component": k, "severity": s} for k, s in comps],
            garage_id=garage.id if garage else None, **flags,
        )
        db.add(c)
        db.flush()
        orchestrator.register_claim(db, c, holder.id)
        return c

    def backdate_tasks(claim: Claim, days: float) -> None:
        for t in db.execute(select(Task).where(Task.claim_id == claim.id)).scalars():
            t.created_at = NOW() - timedelta(days=days)
            if t.due_at:
                t.due_at = t.created_at + timedelta(days=15)

    # 1 ── Fast-track, auto-approved, paid and CLOSED ────────────────────────────────────────
    c1 = make_claim(p_swift, aarav, "collision", 9, [("front_bumper", "minor")], desc="Scraped the front bumper against a pillar while parking.",
                    loc="Indiranagar, Bengaluru", garage=g_net, reported_days_after=0.2)
    c1.reported_at = NOW() - timedelta(days=8, hours=4)
    photo_c1 = docs(c1, aarav)
    orchestrator.process_claim(db, c1, aarav.id)
    from .models import Payment, Settlement

    s1 = db.execute(select(Settlement).where(Settlement.claim_id == c1.id, Settlement.status == "approved")).scalars().first()
    if s1 and c1.status == "APPROVED":  # auto-approval does not move money: finance releases it
        orchestrator.release_payment(db, c1, s1, actor=finance.id, idempotency_key=f"seed-{c1.claim_number}")
    p1 = db.execute(select(Payment).where(Payment.claim_id == c1.id)).scalars().first()
    if p1:
        orchestrator.reconcile_payment(db, p1, finance)

    # 2 ── Fast-track, auto-approved, awaiting finance release ────────────────────────────────────────
    c2 = make_claim(p_creta, aarav, "collision", 2, [("side_mirror_left", "minor"), ("tail_lamp_right", "minor")],
                    desc="Side-swiped by a two-wheeler in traffic. Mirror cracked and tail lamp broken.", loc="Whitefield Main Rd, Bengaluru",
                    garage=g_net, reported_days_after=0.1)
    docs(c2, aarav)
    orchestrator.process_claim(db, c2, aarav.id)

    # 3 ── LOW risk but above auto-limit → assisted approval by a handler ──────────────────────
    c3 = make_claim(p_bmw, priya, "collision", 1, [("front_bumper", "minor"), ("headlamp_left", "minor")],
                    desc="Low-speed bump in a parking lot. Bumper scuffed and headlamp cracked.", loc="UB City, Bengaluru", garage=g_net, reported_days_after=0.1)
    docs(c3, priya)
    orchestrator.process_claim(db, c3, priya.id)

    # 4 ── MEDIUM standard path, survey open, garage estimate with anomalies, SLA breached ──────
    c4 = make_claim(p_creta, aarav, "collision", 17, [("front_bumper", "moderate"), ("bonnet", "moderate"), ("headlamp_right", "moderate"), ("front_left_fender", "moderate")],
                    desc="Hit a stationary truck at low speed on the Hosur road. Front end crumpled.", loc="Hosur Road, Bengaluru", garage=g_net, reported_days_after=0.3)
    docs(c4, aarav)
    orchestrator.process_claim(db, c4, aarav.id)
    orchestrator.submit_garage_estimate(db, c4, garage_u, [
        {"component": "front_bumper", "line_type": "part", "description": "Front bumper assembly (OEM)", "amount": "13800"},
        {"component": "front_bumper", "line_type": "labour", "description": "Bumper fitting", "amount": "900"},
        {"component": "front_bumper", "line_type": "paint", "description": "Bumper paint", "amount": "2800"},
        {"component": "bonnet", "line_type": "part", "description": "Bonnet repair material", "amount": "1450"},
        {"component": "bonnet", "line_type": "part", "description": "Bonnet repair material (dup)", "amount": "1450"},
        {"component": "bonnet", "line_type": "labour", "description": "Bonnet panel beating", "amount": "2700"},
        {"component": "bonnet", "line_type": "paint", "description": "Bonnet paint", "amount": "2800"},
        {"component": "headlamp_right", "line_type": "part", "description": "Headlamp RH", "amount": "7500"},
        {"component": "headlamp_right", "line_type": "labour", "description": "Headlamp fitting", "amount": "450"},
        {"component": "front_left_fender", "line_type": "part", "description": "Fender repair material", "amount": "650"},
        {"component": "front_left_fender", "line_type": "labour", "description": "Fender panel beating", "amount": "2250"},
        {"component": "front_left_fender", "line_type": "paint", "description": "Fender paint", "amount": "2800"},
        {"component": "roof", "line_type": "labour", "description": "Roof dent removal", "amount": "3600"},
        {"component": "consumables", "line_type": "consumable", "description": "Consumables", "amount": "900"},
    ])
    c4.reported_at = NOW() - timedelta(days=17)
    backdate_tasks(c4, 16)

    # 5 ── MEDIUM → survey completed → pending *manager* approval (amount above handler limit) ─
    c5 = make_claim(p_bmw, priya, "collision", 5, [("front_bumper", "moderate"), ("front_right_door", "moderate"), ("front_right_fender", "moderate"), ("headlamp_right", "moderate")],
                    desc="Side impact at a junction. Right front door and fender dented, headlamp broken.", loc="Outer Ring Road, Bengaluru", garage=g_net, reported_days_after=0.2)
    docs(c5, priya)
    orchestrator.process_claim(db, c5, priya.id)
    t5 = db.execute(select(Task).where(Task.claim_id == c5.id, Task.kind == "survey")).scalars().first()
    orchestrator.resolve_task(db, t5, surveyor, "completed", "Physical survey done; damage consistent with the reported side impact.", {})

    # 6 ── HIGH: fraud signals (early inception, night, reused photo) → survey + SIU open ──────
    c6 = make_claim(p_city, aarav, "collision", 6, [("rear_bumper", "severe"), ("boot_lid", "severe"), ("tail_lamp_left", "severe")],
                    desc="Rear-ended on an empty road at night; the other driver left the scene.", loc="NH44, Devanahalli", hour=2, garage=g_out, reported_days_after=9)
    docs(c6, aarav, photo_bytes=photo_c1)
    orchestrator.process_claim(db, c6, aarav.id)
    backdate_tasks(c6, 14)

    # 7 ── HIGH: flood total loss, survey completed → pending manager approval ─────────────────
    c7 = make_claim(p_alto, aarav, "flood", 4, [("bonnet", "severe"), ("roof", "severe"), ("front_left_door", "severe"), ("front_right_door", "severe"),
                                                  ("rear_left_door", "severe"), ("rear_right_door", "severe"), ("windshield", "severe"), ("front_bumper", "severe")],
                    desc="Car submerged in the underpass flooding during heavy rain.", loc="KR Circle underpass, Bengaluru", reported_days_after=0.4)
    docs(c7, aarav)
    orchestrator.process_claim(db, c7, aarav.id)
    t7 = db.execute(select(Task).where(Task.claim_id == c7.id, Task.kind == "survey")).scalars().first()
    if t7:
        orchestrator.resolve_task(db, t7, surveyor, "completed", "Vehicle submerged to roof level; repair uneconomical, recommend total loss.", {})

    # 8 ── Missing documents → clarification requested, clock paused ───────────────────────────
    c8 = make_claim(p_creta, aarav, "collision", 1, [("rear_bumper", "minor")], desc="Reversed into a wall.", loc="HSR Layout, Bengaluru", garage=g_net)
    docs(c8, aarav, skip=("driving_licence", "damage_photo"))
    orchestrator.process_claim(db, c8, aarav.id)

    # 9 ── Policy expired → coverage referred to a human (never auto-declined) ─────────────────
    c9 = make_claim(p_lapsed, priya, "collision", 3, [("front_bumper", "moderate")], desc="Minor collision at a signal.", loc="Jayanagar, Bengaluru", garage=g_net)
    docs(c9, priya)
    orchestrator.process_claim(db, c9, priya.id)

    # 10 ── EV with HV battery damage → HIGH, EV-certified physical survey, airbag ──────────────
    c10 = make_claim(p_ev, priya, "collision", 3, [("front_bumper", "severe"), ("ev_battery", "severe"), ("airbag", "severe")],
                     desc="Frontal collision; battery warning lit up and car stopped. Airbags deployed.", loc="Electronic City Flyover", garage=g_ev,
                     airbags_deployed=True, reported_days_after=0.2)
    docs(c10, priya)
    orchestrator.process_claim(db, c10, priya.id)

    # 11 ── Standard claim: survey done, approved by a handler, now awaiting finance release ────
    c11 = make_claim(p_i20, aarav, "collision", 6, [("rear_bumper", "moderate"), ("tail_lamp_left", "moderate"), ("boot_lid", "moderate")],
                     desc="Rear-ended at a traffic signal.", loc="Marathahalli, Bengaluru", garage=g_net, reported_days_after=0.2)
    docs(c11, aarav)
    orchestrator.process_claim(db, c11, aarav.id)
    t11 = db.execute(select(Task).where(Task.claim_id == c11.id, Task.kind == "survey")).scalars().first()
    orchestrator.resolve_task(db, t11, surveyor, "completed", "Rear damage confirmed; consistent with rear-end impact.", {})
    from .models import Settlement

    s11 = db.execute(select(Settlement).where(Settlement.claim_id == c11.id, Settlement.status == "pending_approval")).scalars().first()
    if s11 and s11.required_role == "claims_handler":
        orchestrator.decide_settlement(db, s11, h2, "approved", "Within handler authority; documents and survey verified.")


    # ── 50 more use cases, each replayed through the real pipeline ────────────────────────────
    def pending_settlement(c: Claim):
        from .models import Settlement

        return db.execute(select(Settlement).where(Settlement.claim_id == c.id, Settlement.status == "pending_approval")).scalars().first()

    def approver_for(role: str) -> User:
        return {"claims_handler": h2, "claims_manager": manager, "finance_approver": finance}.get(role, manager if role != "admin" else db.execute(
            select(User).where(User.role == "admin")).scalars().first())

    def resolve_open(c: Claim, stop: str) -> None:
        for _ in range(6):
            open_tasks = [t for t in db.execute(select(Task).where(Task.claim_id == c.id, Task.status == "open")).scalars() if t.kind in {"survey", "siu_investigation", "human_review"}]
            todo = [t for t in open_tasks if not (stop == "survey" and t.kind == "siu_investigation")]
            if not todo:
                return
            t = todo[0]
            if t.kind == "survey":
                orchestrator.resolve_task(db, t, surveyor, "completed", "Physical survey completed; damage is consistent with the reported loss.", {})
            elif t.kind == "siu_investigation":
                sub = stop == "siu_sub"
                orchestrator.resolve_task(db, t, siu, "substantiated" if sub else "cleared",
                                          "Statements and records reviewed; concerns remain unexplained." if sub else "Inquiries made; explanations are credible and documents verify.", {})
                if sub:
                    return
            else:
                who = manager if t.assigned_role == "claims_manager" else h2
                outcome = "decline" if stop in {"decline"} else "proceed"
                orchestrator.resolve_task(db, t, manager if outcome == "decline" else who, outcome,
                                          "Policy and loss facts reviewed with the customer." if outcome == "proceed" else "Cover does not apply on the facts; repudiation approved.", {})

    def drive(c: Claim, stop: str) -> None:
        if stop == "intake":
            return
        resolve_open(c, stop)
        if stop in {"survey", "siu_sub", "decline"}:
            return
        if stop == "pending":
            return
        s_ = pending_settlement(c)
        if s_ and stop in {"reject", "send_back"}:
            orchestrator.decide_settlement(db, s_, manager, "rejected" if stop == "reject" else "send_back",
                                           "Survey finding indicates the loss is not accidental damage under the policy." if stop == "reject" else "Please obtain a second survey photo set before approval.")
            return
        if s_:
            orchestrator.decide_settlement(db, s_, approver_for(s_.required_role), "approved", "Verified documents, survey and calculation; approved within authority.")
        if stop == "approved":
            return
        from .models import Payment, Settlement

        sett = db.execute(select(Settlement).where(Settlement.claim_id == c.id, Settlement.status == "approved")).scalars().first()
        if sett and c.status == "APPROVED":
            orchestrator.release_payment(db, c, sett, actor=finance.id, idempotency_key=f"seed-{c.claim_number}")
        if stop == "paid":
            return
        pay_ = db.execute(select(Payment).where(Payment.claim_id == c.id, Payment.status == "initiated")).scalars().first()
        if pay_:
            orchestrator.reconcile_payment(db, pay_, finance)

    inflated = [
        {"component": "front_bumper", "line_type": "part", "description": "Front bumper assembly (OEM)", "amount": "34000"},
        {"component": "front_bumper", "line_type": "labour", "description": "Bumper fitting", "amount": "4200"},
        {"component": "bonnet", "line_type": "part", "description": "Bonnet panel", "amount": "28000"},
        {"component": "bonnet", "line_type": "part", "description": "Bonnet panel (dup)", "amount": "28000"},
        {"component": "headlamp_right", "line_type": "part", "description": "Headlamp RH", "amount": "46000"},
        {"component": "roof", "line_type": "labour", "description": "Roof dent removal", "amount": "9500"},
    ]
    photos: dict[int, bytes] = {1: photo_c1}
    done = 0
    for i, sc in enumerate(SCENARIOS, start=1):
        pol, holder = pols[sc["pol"]], holders[next((k for k, v in holders.items() if v.id == pols[sc["pol"]].holder_user_id), "aarav")]
        garage_ = {"net": g_net, "ev": g_ev, "out": g_out, None: None}[sc["garage"]]
        try:
            with db.begin_nested():
                c = make_claim(pol, holder, sc["loss"], sc["days"], sc["comps"], desc=sc["desc"], loc=sc["loc"], hour=sc.get("hour"), garage=garage_,
                               reported_days_after=sc.get("rda", 0.3), third_party_involved=sc.get("third", False), injury=sc.get("injury", False),
                               fir_number=sc.get("fir", ""), alcohol_involved=sc.get("alcohol", False), licence_valid=sc.get("lic_ok", True),
                               airbags_deployed=sc.get("airbags", False), preferred_language=sc.get("lang", "en"),
                               use_case=sc["title"], use_case_group=sc["cat"])
                photos[i] = docs(c, holder, skip=sc.get("skip", ()), photo_bytes=photos.get(sc["reuse"]) if sc.get("reuse") else None,
                                 lic_expiry=sc.get("lic_expiry", "2031-03-31"))
                orchestrator.process_claim(db, c, holder.id)
                if sc.get("est") == "inflated":
                    orchestrator.submit_garage_estimate(db, c, garage_u, inflated)
                drive(c, sc["stop"])
                if sc["days"] > 8:
                    c.reported_at = min(c.reported_at, NOW() - timedelta(days=sc["days"] - sc.get("rda", 0.3)))
                db.flush()
            done += 1
        except Exception:  # noqa: BLE001 - one odd scenario must never stop the app from starting
            log.exception("scenario %s failed (%s)", i, sc["title"])

    originals = {c1: ("Parking scrape, paid and closed", "Fast-track"), c2: ("Side-swipe, auto-approved, awaiting finance release", "Fast-track"),
                 c3: ("Low-risk claim above the auto-approval limit", "Fast-track"), c4: ("Garage estimate with anomalies, deadline breached", "Estimate checks"),
                 c5: ("Survey done, awaiting manager approval", "Collision"), c6: ("Night-time claim with fraud signals", "Fraud signals"),
                 c7: ("Flood total loss, awaiting manager", "Flood"), c8: ("Documents missing, customer asked", "Coverage"),
                 c9: ("Expired policy, referred to a person", "Coverage"), c10: ("EV battery and airbag damage", "EV"),
                 c11: ("Approved, waiting for finance to release payment", "Collision")}
    for cl, (title, grp) in originals.items():
        cl.use_case, cl.use_case_group = title, grp

    audit.record(db, actor="system:seed", action="seed.completed", payload={"claims": 11 + done})
    db.commit()
    log.info("seeded demo data")
    _ = (fnol, h1, siu, manager, io)  # personas are used interactively via the UI
