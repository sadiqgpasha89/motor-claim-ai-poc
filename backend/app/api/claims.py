from __future__ import annotations

import logging
from datetime import UTC, datetime
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from fastapi.responses import FileResponse, Response
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db
from ..errors import DomainError, ErrorCode
from ..models import Claim, Document, Policy, Task, User
from ..schemas import ClaimIn, EstimateIn, InfoResponseIn
from ..security import Role, current_user, require_roles
from ..serializers import assert_claim_access, claim_360, claim_brief
from ..services import audit, documents, orchestrator, ratecard
from ..services.agentic import doc_reader

log = logging.getLogger("motorclaim.claims")

router = APIRouter(prefix="/claims", tags=["claims"])

STAFF_INTAKE = {Role.POLICYHOLDER, Role.FNOL_EXECUTIVE, Role.CLAIMS_HANDLER}


def get_claim(db: Session, claim_id: str, user: User) -> Claim:
    c = db.get(Claim, claim_id)
    if not c:
        raise DomainError(ErrorCode.NOT_FOUND, "Claim not found", 404)
    assert_claim_access(user, c)
    return c


@router.post("", status_code=201)
def create_claim(body: ClaimIn, user: User = Depends(require_roles(*STAFF_INTAKE)), db: Session = Depends(get_db)):
    policy = db.get(Policy, body.policy_id)
    if not policy or (user.role == Role.POLICYHOLDER.value and policy.holder_user_id != user.id):
        raise DomainError(ErrorCode.NOT_FOUND, "Policy not found", 404)
    valid_keys = {x["key"] for x in ratecard.catalog(policy.segment)}
    bad = [d.component for d in body.damaged_components if d.component not in valid_keys]
    if bad:
        raise DomainError(ErrorCode.VALIDATION_ERROR, f"Unknown or inapplicable components: {', '.join(bad)}", 400)
    incident = body.incident_at if body.incident_at.tzinfo else body.incident_at.replace(tzinfo=UTC)
    if incident > datetime.now(UTC):
        raise DomainError(ErrorCode.VALIDATION_ERROR, "Incident date cannot be in the future", 400)
    c = Claim(
        claim_number=orchestrator.new_claim_number(db), policy_id=policy.id, claimant_user_id=policy.holder_user_id,
        status="SUBMITTED", loss_type=body.loss_type, incident_at=incident, reported_at=datetime.now(UTC),
        location=body.location, description=body.description, driver_name=body.driver_name or policy.holder_name,
        licence_valid=body.licence_valid, alcohol_involved=body.alcohol_involved, injury=body.injury,
        third_party_involved=body.third_party_involved, airbags_deployed=body.airbags_deployed,
        fir_number=body.fir_number, damaged_components=[d.model_dump() for d in body.damaged_components],
        garage_id=body.garage_id, preferred_language=body.preferred_language,
    )
    db.add(c)
    db.flush()
    orchestrator.register_claim(db, c, user.id)
    db.commit()
    return claim_360(db, c, user)


@router.get("")
def list_claims(
    status: str | None = None,
    tier: str | None = None,
    group: str | None = Query(default=None, max_length=40),
    q: str | None = Query(default=None, max_length=60),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    stmt = select(Claim).join(Policy, Policy.id == Claim.policy_id)
    if user.role == Role.POLICYHOLDER.value:
        stmt = stmt.where(Claim.claimant_user_id == user.id)
    elif user.role == Role.GARAGE.value:
        stmt = stmt.where(Claim.garage_id == user.garage_id) if user.garage_id else stmt.where(Claim.id == "")
    if status:
        stmt = stmt.where(Claim.status == status)
    if tier and user.role not in {Role.POLICYHOLDER.value, Role.GARAGE.value}:
        stmt = stmt.where(Claim.risk_tier == tier)
    if group:
        stmt = stmt.where(Claim.use_case_group == group)
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(Claim.claim_number.ilike(like), Policy.vehicle_reg.ilike(like), Policy.holder_name.ilike(like), Claim.use_case.ilike(like)))
    total = db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    rows = db.execute(stmt.order_by(Claim.created_at.desc()).limit(limit).offset(offset)).unique().scalars().all()
    internal = user.role not in {Role.POLICYHOLDER.value, Role.GARAGE.value}
    return {"total": total, "items": [claim_brief(db, c, internal) for c in rows]}


@router.get("/{claim_id}")
def get_claim_360(claim_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return claim_360(db, get_claim(db, claim_id, user), user)


@router.post("/{claim_id}/process")
def process(claim_id: str, user: User = Depends(require_roles(*STAFF_INTAKE)), db: Session = Depends(get_db)):
    c = get_claim(db, claim_id, user)
    orchestrator.process_claim(db, c, user.id)
    db.commit()
    return claim_360(db, c, user)


@router.post("/{claim_id}/documents", status_code=201)
async def upload_document(
    claim_id: str,
    doc_type: str = Form(...),
    file: UploadFile = File(...),
    user: User = Depends(require_roles(Role.POLICYHOLDER, Role.FNOL_EXECUTIVE, Role.CLAIMS_HANDLER, Role.SURVEYOR)),
    db: Session = Depends(get_db),
):
    c = get_claim(db, claim_id, user)
    if doc_type not in documents.DOC_TYPES:
        raise DomainError(ErrorCode.VALIDATION_ERROR, f"doc_type must be one of {sorted(documents.DOC_TYPES)}", 400)
    if c.status in {"CLOSED", "DECLINED"}:
        raise DomainError(ErrorCode.STATE_CONFLICT, "Claim is closed", 409)
    data = await file.read(get_max() + 1)
    name = (file.filename or "upload").replace("\\", "/").split("/")[-1][:180]
    add_document(db, c, user, doc_type, name, data, file.content_type or "")
    db.commit()
    return claim_360(db, c, user)


def add_document(db: Session, c: Claim, user: User, doc_type: str, name: str, data: bytes, content_type: str = "") -> Document:
    """Stores a file, reads it (rules first, then the document-reading agent for what the rules could not), audits it and, if
    the claim was waiting on the customer, re-runs the pipeline."""
    sha, rel = documents.store(c.id, name, data)
    fields, status, conf = documents.extract(name, data)
    agent: dict | None = None
    key = documents.VERIFY_KEYS.get(doc_type)
    if status == "unread" or (key and key not in fields):  # nothing read, or the field that proves the document is missing
        try:
            agent = doc_reader.read_unreadable(doc_type, name, data)
        except Exception:  # noqa: BLE001 - reading is best effort; an upload must never fail because a model did
            log.exception("document-reading agent failed")
        if agent and agent["fields"] and (status == "unread" or (key and key in agent["fields"])):
            fields = {**agent["fields"], **fields} if status == "extracted" else agent["fields"]  # rule-based values win
            status, conf = agent["status"], agent["confidence"]
    doc = Document(claim_id=c.id, doc_type=doc_type, filename=name, content_type=content_type, size_bytes=len(data),
                   sha256=sha, storage_path=rel, content=data, extracted=fields, extraction_status=status, confidence=conf, uploaded_by=user.id)
    db.add(doc)
    audit.record(db, actor=user.id, action="document.uploaded", claim_id=c.id,
                 payload={"doc_type": doc_type, "filename": name, "sha256": sha, "extraction": status})
    if agent:
        audit.record(db, actor="agent:document_reader", action="document.agent_read", claim_id=c.id,
                     payload={"filename": name, "status": status, "fields": sorted(fields), "rejected": agent["rejected"],
                              "provider": agent["meta"].get("provider"), "model": agent["meta"].get("model"),
                              "fallback": agent["meta"].get("fallback", False)})
    if c.status == "CLARIFICATION_REQUESTED":  # new evidence recalculates the claim
        orchestrator.process_claim(db, c, user.id)
    return doc


@router.post("/{claim_id}/info-response", status_code=201)
def info_response(claim_id: str, body: InfoResponseIn, user: User = Depends(require_roles(Role.POLICYHOLDER)), db: Session = Depends(get_db)):
    """The customer's written answer to an information request. Stored as evidence and the claim is re-assessed."""
    c = get_claim(db, claim_id, user)
    if c.status != "CLARIFICATION_REQUESTED":
        raise DomainError(ErrorCode.STATE_CONFLICT, "We are not waiting for information on this claim", 409)
    n = len(db.execute(select(Document.id).where(Document.claim_id == c.id, Document.doc_type == "other")).all()) + 1
    add_document(db, c, user, "other", f"customer-response-{n}.txt", body.answer.strip().encode(), "text/plain")
    db.commit()
    return claim_360(db, c, user)


def get_max() -> int:
    from ..config import get_settings

    return get_settings().max_upload_bytes


_MEDIA = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".pdf": "application/pdf", ".txt": "text/plain; charset=utf-8"}


@router.get("/{claim_id}/documents/{doc_id}/file")
def document_file(claim_id: str, doc_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Streams an evidence file for viewing. Access follows the claim: other customers' claims return 404."""
    c = get_claim(db, claim_id, user)
    doc = db.get(Document, doc_id)
    if not doc or doc.claim_id != c.id:
        raise DomainError(ErrorCode.NOT_FOUND, "Document not found", 404)
    audit.record(db, actor=user.id, action="document.viewed", claim_id=c.id, payload={"document_id": doc.id, "filename": doc.filename})
    media = _MEDIA.get(Path(doc.filename).suffix.lower(), "application/octet-stream")
    headers = {"Cache-Control": "private, max-age=300", "Content-Disposition": f'inline; filename="{doc.filename}"'}
    if doc.content is not None:  # stored in the database: works on any serverless instance
        db.commit()
        return Response(content=bytes(doc.content), media_type=media, headers=headers)
    path = Path(get_settings().upload_dir) / doc.storage_path
    if not path.is_file():
        raise DomainError(ErrorCode.NOT_FOUND, "The stored file is no longer available", 404)
    db.commit()
    return FileResponse(path, media_type=media, headers=headers)


@router.post("/{claim_id}/estimates", status_code=201)
def submit_estimate(claim_id: str, body: EstimateIn, user: User = Depends(require_roles(Role.GARAGE)), db: Session = Depends(get_db)):
    c = get_claim(db, claim_id, user)
    if c.status not in {"SURVEY_REQUIRED", "INVESTIGATION_REQUIRED", "HUMAN_REVIEW", "SUBMITTED", "CLARIFICATION_REQUESTED"}:
        raise DomainError(ErrorCode.STATE_CONFLICT, f"Estimates cannot be submitted while the claim is {c.status}", 409)
    orchestrator.submit_garage_estimate(db, c, user, [ln.model_dump() for ln in body.lines])
    db.commit()
    return claim_360(db, c, user)


# ───────── work queues ─────────
queue = APIRouter(tags=["work-queues"])


@queue.get("/tasks")
def my_tasks(user: User = Depends(current_user), db: Session = Depends(get_db)):
    roles = {user.role}
    if user.role == "admin":
        roles = {"surveyor", "siu_investigator", "claims_handler", "claims_manager"}
    if user.role == "claims_manager":
        roles |= {"claims_handler"}
    if user.role == "policyholder":
        return []
    rows = db.execute(select(Task).where(Task.status == "open", Task.assigned_role.in_(roles)).order_by(Task.created_at)).scalars().all()
    out = []
    for t in rows:
        c = db.get(Claim, t.claim_id)
        out.append({"id": t.id, "kind": t.kind, "assigned_role": t.assigned_role, "reason": t.reason,
                    "due_at": t.due_at.isoformat() if t.due_at else None, "created_at": t.created_at.isoformat(),
                    "claim_id": c.id, "claim_number": c.claim_number, "vehicle": f"{c.policy.make} {c.policy.model}",
                    "risk_tier": c.risk_tier})
    return out
