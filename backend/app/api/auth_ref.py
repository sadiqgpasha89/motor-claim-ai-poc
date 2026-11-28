from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db
from ..errors import DomainError, ErrorCode
from ..models import Garage, Policy, User
from ..schemas import LoginIn
from ..security import (
    PORTFOLIO_ROLES,
    Role,
    check_login_rate,
    create_token,
    current_user,
    verify_password,
)
from ..serializers import policy_out
from ..services import audit, ratecard

router = APIRouter()


def user_out(u: User) -> dict:
    return {"id": u.id, "email": u.email, "name": u.name, "role": u.role, "garage_id": u.garage_id}


@router.post("/auth/login", tags=["auth"])
def login(body: LoginIn, request: Request, db: Session = Depends(get_db)):
    email = body.email.strip().lower()
    check_login_rate(f"{request.client.host if request.client else 'x'}:{email}")
    user = db.execute(select(User).where(User.email == email)).scalar_one_or_none()
    if not user or not user.active or not verify_password(body.password, user.password_hash):
        audit.record(db, actor="anonymous", action="auth.login_failed", payload={"email": email})
        db.commit()
        raise DomainError(ErrorCode.NOT_AUTHENTICATED, "Invalid email or password", 401)
    audit.record(db, actor=user.id, action="auth.login", payload={"role": user.role})
    db.commit()
    return {"access_token": create_token(user), "token_type": "bearer", "user": user_out(user)}


@router.get("/auth/me", tags=["auth"])
def me(user: User = Depends(current_user)):
    return user_out(user)


@router.get("/auth/personas", tags=["auth"])
def personas(db: Session = Depends(get_db)):
    """Demo convenience: lists seeded personas for one-click sign-in. Disabled when demo data is off."""
    if not get_settings().seed_demo_data:
        return {"enabled": False, "personas": []}
    users = db.execute(select(User).order_by(User.role, User.email)).scalars().all()
    return {"enabled": True, "password": get_settings().demo_password, "personas": [user_out(u) for u in users]}


@router.get("/reference/policies", tags=["reference"])
def policies(user: User = Depends(current_user), db: Session = Depends(get_db)):
    q = select(Policy).order_by(Policy.policy_number)
    if user.role == Role.POLICYHOLDER.value:
        q = q.where(Policy.holder_user_id == user.id)
    elif user.role not in {r.value for r in PORTFOLIO_ROLES}:
        return []
    return [policy_out(p) for p in db.execute(q).scalars()]


@router.get("/reference/components", tags=["reference"])
def components(segment: str = "economy", user: User = Depends(current_user)):
    if segment not in {"economy", "premium", "ev"}:
        raise DomainError(ErrorCode.VALIDATION_ERROR, "segment must be economy, premium or ev", 400)
    return ratecard.catalog(segment)


@router.get("/reference/garages", tags=["reference"])
def garages(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return [
        {"id": g.id, "name": g.name, "city": g.city, "network": g.network, "ev_certified": g.ev_certified}
        for g in db.execute(select(Garage).order_by(Garage.name)).scalars()
    ]


@router.get("/reference/use-cases", tags=["reference"])
def use_case_library(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The demo scenario library: every seeded use case grouped by category, with where the claim stands now."""
    if user.role in {Role.POLICYHOLDER.value, Role.GARAGE.value}:
        return []
    from ..models import Claim

    groups: dict[str, list[dict]] = {}
    for c in db.execute(select(Claim).where(Claim.use_case != "").order_by(Claim.claim_number)).unique().scalars():
        groups.setdefault(c.use_case_group or "Other", []).append(
            {"id": c.id, "claim_number": c.claim_number, "title": c.use_case, "status": c.status, "risk_tier": c.risk_tier,
             "loss_type": c.loss_type, "vehicle": f"{c.policy.make} {c.policy.model}"})
    return [{"group": g, "items": items} for g, items in groups.items()]
