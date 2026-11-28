"""Fifty synthetic use cases that exercise every branch of the claims workflow. Each is replayed through the real
orchestrator at seed time, so its resulting state (paid, awaiting approval, under SIU investigation, ...) is what the
pipeline actually produces. Nothing here is real customer data.

`stop` says how far a human workflow is driven:
  intake    process only (open tasks stay open)      survey   resolve survey / review tasks, stop before SIU
  pending   resolve all tasks, leave awaiting approval approved  approve only
  paid      approve + release payment                closed   approve + pay + bank reconciliation
  siu_sub   SIU substantiates the signals            reject / send_back   a manager reviews and declines / returns
  decline   manager declines at human review
"""

from __future__ import annotations

from typing import Any

# Extra policyholders and vehicles (key → (holder, reg, make, model, segment, fuel, idv, age_months, addons, extra))
HOLDERS = {
    "rohan": ("policyholder3@demo.in", "Rohan Desai"),
    "meera": ("policyholder4@demo.in", "Meera Krishnan"),
    "imran": ("policyholder5@demo.in", "Imran Qureshi"),
}
ZD = {"zero_depreciation": True, "consumables": True, "rsa": True}
POLICIES: dict[str, dict[str, Any]] = {
    "dzire": dict(holder="rohan", reg="KA05DZ2201", make="Maruti", model="Dzire", seg="economy", fuel="petrol", idv="560000", age=26, addons={"rsa": True}),
    "punch": dict(holder="rohan", reg="KA01PU3302", make="Tata", model="Punch", seg="economy", fuel="petrol", idv="700000", age=8, addons=ZD),
    "xuv": dict(holder="meera", reg="KA53XU7003", make="Mahindra", model="XUV700", seg="premium", fuel="diesel", idv="1800000", age=15, addons=ZD, ded="2000.00"),
    "innova": dict(holder="meera", reg="KA04IN1904", make="Toyota", model="Innova Crysta", seg="premium", fuel="diesel", idv="1900000", age=40, addons={"rsa": True}, ded="2000.00"),
    "seltos": dict(holder="rohan", reg="KA02SE5505", make="Kia", model="Seltos", seg="economy", fuel="diesel", idv="1100000", age=30, addons={"consumables": True}),
    "polo": dict(holder="imran", reg="KA03PO6606", make="Volkswagen", model="Polo", seg="economy", fuel="petrol", idv="260000", age=96, addons={}),
    "merc": dict(holder="imran", reg="KA01ME0007", make="Mercedes-Benz", model="C-Class", seg="premium", fuel="petrol", idv="3800000", age=20, addons=ZD, ded="2000.00"),
    "audi": dict(holder="imran", reg="KA01AU4008", make="Audi", model="A4", seg="premium", fuel="petrol", idv="3200000", age=52, addons={}, ded="2000.00"),
    "mgzs": dict(holder="rohan", reg="KA51MG9009", make="MG", model="ZS EV", seg="ev", fuel="ev", idv="2100000", age=10, addons=ZD, cls="ev_private_car", ded="1500.00"),
    "ioniq": dict(holder="meera", reg="KA51IO5010", make="Hyundai", model="Ioniq 5", seg="ev", fuel="ev", idv="4500000", age=6, addons=ZD, cls="ev_private_car", ded="1500.00"),
    "tiago": dict(holder="imran", reg="KA51TI1111", make="Tata", model="Tiago EV", seg="ev", fuel="ev", idv="1000000", age=18, addons={}, cls="ev_private_car", ded="1500.00"),
    "amaze": dict(holder="meera", reg="KA05AM2212", make="Honda", model="Amaze", seg="economy", fuel="petrol", idv="650000", age=2, addons=ZD, start=5, end=360),
    "lapsed2": dict(holder="rohan", reg="KA09LA3313", make="Renault", model="Kiger", seg="economy", fuel="petrol", idv="540000", age=22, addons={}, start=380, end=-9),
}


def _c(spec: str) -> list[tuple[str, str]]:
    return [tuple(x.split(":")) for x in spec.split(",")] if spec else []  # type: ignore[misc]


def S(title: str, cat: str, pol: str, loss: str, days: float, comps: str, desc: str, loc: str, stop: str = "intake", garage: str | None = "net", **kw: Any) -> dict[str, Any]:
    return {"title": title, "cat": cat, "pol": pol, "loss": loss, "days": days, "comps": _c(comps), "desc": desc, "loc": loc, "stop": stop, "garage": garage, **kw}


SCENARIOS: list[dict[str, Any]] = [
    # ── Quick wins (fast-track straight-through) ────────────────────────────────────────────
    S("Parking scrape, bumper only", "Fast-track", "dzire", "collision", 12, "rear_bumper:minor", "Backed into a pillar in a basement car park.", "Orion Mall, Bengaluru", "closed"),
    S("Cracked side mirror", "Fast-track", "punch", "collision", 8, "side_mirror_right:minor", "Mirror clipped by a passing bus.", "MG Road, Bengaluru", "closed"),
    S("Broken tail lamp at a signal", "Fast-track", "seltos", "collision", 5, "tail_lamp_left:minor", "Tapped from behind at a traffic light.", "Silk Board Junction", "paid"),
    S("Door ding in a supermarket car park", "Fast-track", "punch", "collision", 3, "front_left_door:minor", "Neighbouring car door hit ours.", "Koramangala, Bengaluru", "approved"),
    S("Customer files in Hindi", "Fast-track", "dzire", "collision", 6, "front_bumper:minor", "पार्किंग में बंपर पर खरोंच आ गई।", "Yeshwanthpur, Bengaluru", "closed", lang="hi"),
    S("Pothole tyre damage", "Fast-track", "seltos", "collision", 4, "tyre:minor", "Tyre sidewall bulge after hitting a pothole.", "Bellary Road, Bengaluru", "paid"),
    S("EV bumper scuff at a charging bay", "Fast-track", "tiago", "collision", 2, "front_bumper:minor", "Scuffed against a charging bollard.", "Tata Power charging hub, Indiranagar", "closed", garage="ev"),
    S("Low-speed bump, assisted approval", "Fast-track", "merc", "collision", 1, "front_bumper:minor,headlamp_left:minor", "Low-speed bump in a hotel porch.", "Leela Palace, Bengaluru", "pending"),
    S("Windshield crack from road debris", "Glass", "innova", "collision", 7, "windshield:moderate", "A stone from a truck cracked the windshield on the highway.", "NH48, Tumakuru", "pending"),
    S("Windshield chip repaired", "Glass", "xuv", "collision", 9, "windshield:minor", "Stone chip spreading across the glass.", "Hosur Road", "approved"),
    # ── Standard collision claims (survey, approvals) ───────────────────────────────────────
    S("Rear-ended at a signal", "Collision", "xuv", "collision", 6, "rear_bumper:moderate,boot_lid:moderate,tail_lamp_left:moderate,tail_lamp_right:moderate", "Hit from behind by a delivery van.", "Sarjapur Road", "pending"),
    S("Front end into a road divider", "Collision", "innova", "collision", 10, "front_bumper:moderate,bonnet:moderate,headlamp_left:moderate,headlamp_right:moderate,front_left_fender:moderate", "Swerved to avoid a stray dog and hit the divider.", "Outer Ring Road", "approved"),
    S("Highway side-swipe, two panels", "Collision", "seltos", "collision", 14, "front_right_door:moderate,rear_right_door:moderate,side_mirror_right:moderate", "Side-swiped by an overtaking truck.", "NH44, Hosur", "paid"),
    S("Premium sedan side impact", "Collision", "audi", "collision", 7, "front_left_door:moderate,front_left_fender:moderate,headlamp_left:moderate", "T-boned at a junction.", "Richmond Road", "pending"),
    S("Hit by an auto-rickshaw (third party, FIR)", "Collision", "dzire", "collision", 11, "front_left_fender:moderate,front_left_door:moderate", "Auto-rickshaw jumped the signal and hit us.", "Majestic, Bengaluru", "closed", third=True, fir="FIR-2026-4417"),
    S("New claim awaiting survey", "Collision", "xuv", "collision", 1, "front_bumper:moderate,bonnet:moderate,headlamp_right:moderate", "Front end damage after a low-speed collision.", "Whitefield", "intake"),
    S("Survey assigned, garage chosen", "Collision", "creta", "collision", 3, "rear_bumper:moderate,boot_lid:moderate", "Reversed into a truck at a loading bay.", "Peenya Industrial Area", "intake"),
    S("Tree branch fell on the roof", "Natural calamity", "merc", "natural_calamity", 5, "roof:moderate,windshield:moderate", "A large branch fell during a storm.", "Cubbon Park Road", "pending"),
    S("Hailstorm, multiple panels", "Natural calamity", "seltos", "natural_calamity", 9, "bonnet:moderate,roof:moderate,windshield:moderate,boot_lid:moderate", "Heavy hail in the evening.", "Hebbal, Bengaluru", "approved"),
    S("Hoarding collapsed in a cyclone", "Natural calamity", "innova", "natural_calamity", 4, "roof:severe,windshield:severe,bonnet:severe", "Roadside hoarding fell on the car.", "Marine Drive, Mangaluru", "pending"),
    S("Vandalism: scratched panels (FIR)", "Vandalism", "punch", "vandalism", 6, "front_left_door:moderate,front_right_door:moderate,bonnet:moderate", "Car keyed overnight in the society parking.", "Kalyan Nagar", "approved", fir="FIR-2026-5120"),
    S("Vandalism: smashed glass (FIR)", "Vandalism", "dzire", "vandalism", 8, "windshield:moderate,side_mirror_left:moderate", "Windshield and mirror smashed during a protest.", "Shivajinagar", "closed", fir="FIR-2026-5188"),
    S("Overturned on a ghat road", "Overturning", "xuv", "overturning", 13, "roof:severe,front_left_door:severe,front_right_door:severe,windshield:severe,bonnet:severe", "Skidded on a wet ghat road and rolled over.", "Agumbe Ghat", "pending", injury=True, fir="FIR-2026-6034"),
    S("Minor roll, claim declined by manager", "Overturning", "seltos", "overturning", 15, "roof:moderate,front_right_door:moderate", "Reportedly slipped off a muddy track.", "Nandi Hills Road", "reject"),
    # ── Total loss & special perils ─────────────────────────────────────────────────────────
    S("Flood total loss, luxury sedan", "Flood", "merc", "flood", 4, "bonnet:severe,roof:severe,front_left_door:severe,front_right_door:severe,rear_left_door:severe,rear_right_door:severe,windshield:severe,front_bumper:severe", "Basement parking flooded to roof level.", "Bellandur, Bengaluru", "pending", garage=None),
    S("Flood total loss, older hatchback", "Flood", "polo", "flood", 6, "bonnet:severe,roof:severe,front_left_door:severe,front_right_door:severe,rear_left_door:severe,rear_right_door:severe,windshield:severe", "Driven into a waterlogged underpass.", "Majestic Underpass", "approved", garage=None),
    S("Engine-bay fire (FIR)", "Fire", "innova", "fire", 5, "bonnet:severe,radiator:severe,front_bumper:moderate", "Smoke from the bonnet, then flames, on the highway.", "NH75, Hassan", "pending", fir="FIR-2026-7001"),
    S("Electrical fire in an EV (FIR)", "Fire", "tiago", "fire", 3, "ev_battery:severe,bonnet:severe,front_bumper:severe", "Fire while parked and charging overnight.", "Jayanagar, Bengaluru", "intake", garage="ev", fir="FIR-2026-7042"),
    S("Vehicle theft, SIU opened", "Theft", "merc", "theft", 2, "", "Car missing from outside the apartment in the morning.", "Indiranagar, Bengaluru", "intake", garage=None, fir="FIR-2026-8001"),
    S("Vehicle theft, SIU cleared the claim", "Theft", "polo", "theft", 20, "", "Car stolen from a market parking lot.", "Chickpet, Bengaluru", "pending", garage=None, fir="FIR-2026-8017"),
    S("Vehicle theft, SIU substantiated concerns", "Theft", "audi", "theft", 18, "", "Car reported stolen two weeks after the loan EMI default.", "HSR Layout, Bengaluru", "siu_sub", garage=None, fir="FIR-2026-8029"),
    S("Severe collision, constructive total loss", "Total loss", "polo", "collision", 12, "front_bumper:severe,bonnet:severe,roof:severe,front_left_door:severe,front_right_door:severe,front_left_fender:severe,front_right_fender:severe,radiator:severe,airbag:severe", "Head-on collision with a lorry.", "NH48, Nelamangala", "pending", airbags=True, injury=True, third=True, fir="FIR-2026-9003"),
    # ── Electric vehicles ──────────────────────────────────────────────────────────────────
    S("EV high-voltage battery damage", "EV", "mgzs", "collision", 3, "front_bumper:severe,ev_battery:severe", "Underbody strike on a speed breaker, battery warning on.", "Electronic City", "intake", garage="ev"),
    S("EV minor bumper at a charging station", "EV", "ioniq", "collision", 2, "front_bumper:minor", "Light contact while reversing.", "Phoenix Marketcity", "pending", garage="ev"),
    S("EV flooded battery pack", "EV", "tiago", "flood", 5, "ev_battery:severe,front_bumper:severe", "Drove through flood water; vehicle stopped.", "Mahadevapura", "pending", garage="ev"),
    S("EV airbag deployment", "EV", "ioniq", "collision", 4, "front_bumper:severe,airbag:severe,bonnet:severe", "Frontal impact, airbags deployed.", "ORR, Marathahalli", "survey", garage="ev", airbags=True),
    # ── Fraud and anomaly signals ──────────────────────────────────────────────────────────
    S("Claim 5 days after policy inception", "Fraud signals", "amaze", "collision", 2, "front_bumper:severe,bonnet:severe,headlamp_left:severe,headlamp_right:severe", "Large front-end damage soon after buying the policy.", "Yelahanka", "intake", garage="out"),
    S("Night-time single-vehicle crash, no FIR", "Fraud signals", "xuv", "collision", 9, "front_bumper:severe,bonnet:severe,roof:moderate", "Hit a pole at night; nobody else involved.", "Airport Road", "intake", hour=2, rda=3),
    S("Damage photo reused from another claim", "Fraud signals", "seltos", "collision", 5, "rear_bumper:severe,boot_lid:severe", "Rear damage after a collision.", "Tumkur Road", "intake", reuse=1),
    S("Reported 12 days late", "Fraud signals", "polo", "collision", 16, "front_left_fender:moderate,front_left_door:moderate", "Reported after the weekend and a long trip.", "Mysuru", "survey", rda=12, garage="out"),
    S("Repeat claim #1 on one policy", "Fraud signals", "audi", "collision", 70, "rear_bumper:minor", "Minor bump while parking.", "UB City", "closed"),
    S("Repeat claim #2 on the same policy", "Fraud signals", "audi", "collision", 40, "front_bumper:minor", "Another small scrape.", "Lavelle Road", "closed"),
    S("Repeat claim #3 in three months", "Fraud signals", "audi", "collision", 6, "front_left_door:moderate,front_left_fender:moderate", "Third claim on this policy in three months.", "Cunningham Road", "intake"),
    S("Garage estimate inflated vs the rate card", "Estimate checks", "innova", "collision", 8, "front_bumper:moderate,bonnet:moderate,headlamp_right:moderate", "Front-end collision.", "Hennur Road", "intake", est="inflated"),
    # ── Coverage questions and human review ────────────────────────────────────────────────
    S("Policy had lapsed (referred to a person)", "Coverage", "lapsed2", "collision", 4, "front_bumper:moderate", "Collision at a signal.", "Jayanagar", "intake"),
    S("Expired policy, manager declines", "Coverage", "lapsed", "collision", 6, "rear_bumper:moderate", "Hit from behind.", "BTM Layout", "decline"),
    S("Driving licence expired before the loss", "Coverage", "seltos", "collision", 7, "front_bumper:moderate,headlamp_left:moderate", "Front collision.", "Kanakapura Road", "intake", lic_expiry="2024-06-30", lic_ok=False),
    S("Alcohol involved, needs human review", "Coverage", "xuv", "collision", 5, "front_bumper:severe,bonnet:moderate", "Collision after a late party.", "Church Street", "intake", alcohol=True, hour=1),
    S("Documents missing, customer chased", "Coverage", "dzire", "collision", 1, "rear_bumper:minor", "Reversed into a gate.", "Malleshwaram", "intake", skip=("driving_licence", "damage_photo"), lang="hi"),
    S("Wear and tear is not an insured peril", "Coverage", "polo", "wear_and_tear", 10, "tyre:moderate", "Tyres worn out over time.", "Home", "decline", garage=None),
]
assert len(SCENARIOS) == 50, len(SCENARIOS)
