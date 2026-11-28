from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import JSON, Boolean, ForeignKey, Index, Integer, LargeBinary, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base, Money, UTCDateTime


def _id() -> str:
    return uuid.uuid4().hex


def utcnow() -> datetime:
    return datetime.now(UTC)


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    email: Mapped[str] = mapped_column(String(160), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(120))
    role: Mapped[str] = mapped_column(String(32))
    password_hash: Mapped[str] = mapped_column(String(256))
    garage_id: Mapped[str | None] = mapped_column(ForeignKey("garages.id"), nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class Garage(Base):
    __tablename__ = "garages"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    name: Mapped[str] = mapped_column(String(120))
    city: Mapped[str] = mapped_column(String(80))
    network: Mapped[bool] = mapped_column(Boolean, default=True)
    ev_certified: Mapped[bool] = mapped_column(Boolean, default=False)


class Policy(Base):
    __tablename__ = "policies"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    policy_number: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    holder_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    holder_name: Mapped[str] = mapped_column(String(120))
    vehicle_reg: Mapped[str] = mapped_column(String(20), index=True)
    make: Mapped[str] = mapped_column(String(60))
    model: Mapped[str] = mapped_column(String(60))
    segment: Mapped[str] = mapped_column(String(20), default="economy")  # economy | premium | ev
    fuel: Mapped[str] = mapped_column(String(20), default="petrol")  # petrol | diesel | ev
    vehicle_class: Mapped[str] = mapped_column(String(40), default="private_car_under_1500cc")
    first_registration: Mapped[datetime] = mapped_column(UTCDateTime())
    idv_inr: Mapped[Decimal] = mapped_column(Money)
    period_start: Mapped[datetime] = mapped_column(UTCDateTime())
    period_end: Mapped[datetime] = mapped_column(UTCDateTime())
    cover_type: Mapped[str] = mapped_column(String(30), default="comprehensive")
    addons: Mapped[dict] = mapped_column(JSON, default=dict)
    compulsory_deductible_inr: Mapped[Decimal] = mapped_column(Money, default=Decimal("1000.00"))
    voluntary_deductible_inr: Mapped[Decimal] = mapped_column(Money, default=Decimal("0.00"))


class Claim(Base):
    __tablename__ = "claims"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    claim_number: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    policy_id: Mapped[str] = mapped_column(ForeignKey("policies.id"), index=True)
    claimant_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    status: Mapped[str] = mapped_column(String(40), default="SUBMITTED", index=True)

    loss_type: Mapped[str] = mapped_column(String(30))
    incident_at: Mapped[datetime] = mapped_column(UTCDateTime())
    reported_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)
    location: Mapped[str] = mapped_column(String(200), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    driver_name: Mapped[str] = mapped_column(String(120), default="")
    licence_valid: Mapped[bool] = mapped_column(Boolean, default=True)
    alcohol_involved: Mapped[bool] = mapped_column(Boolean, default=False)
    injury: Mapped[bool] = mapped_column(Boolean, default=False)
    third_party_involved: Mapped[bool] = mapped_column(Boolean, default=False)
    airbags_deployed: Mapped[bool] = mapped_column(Boolean, default=False)
    fir_number: Mapped[str] = mapped_column(String(60), default="")
    damaged_components: Mapped[list] = mapped_column(JSON, default=list)
    preferred_language: Mapped[str] = mapped_column(String(5), default="en")
    garage_id: Mapped[str | None] = mapped_column(ForeignKey("garages.id"), nullable=True)
    use_case: Mapped[str] = mapped_column(String(120), default="")  # demo scenario label (synthetic data only)
    use_case_group: Mapped[str] = mapped_column(String(40), default="", index=True)

    # Outputs of the agent pipeline
    risk_tier: Mapped[str | None] = mapped_column(String(10), nullable=True, index=True)
    path_code: Mapped[str | None] = mapped_column(String(40), nullable=True)
    risk_reasons: Mapped[list] = mapped_column(JSON, default=list)
    fraud_score: Mapped[Decimal] = mapped_column(Money, default=Decimal("0.00"))
    coverage: Mapped[dict] = mapped_column(JSON, default=dict)
    estimated_loss_inr: Mapped[Decimal] = mapped_column(Money, default=Decimal("0.00"))
    summary: Mapped[str] = mapped_column(Text, default="")
    pipeline_runs: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, onupdate=utcnow)
    closed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)

    policy: Mapped[Policy] = relationship(lazy="joined")
    documents: Mapped[list[Document]] = relationship(back_populates="claim", cascade="all, delete-orphan")


class Document(Base):
    __tablename__ = "documents"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    claim_id: Mapped[str] = mapped_column(ForeignKey("claims.id"), index=True)
    doc_type: Mapped[str] = mapped_column(String(30))  # rc | driving_licence | damage_photo | fir | repair_estimate | other
    filename: Mapped[str] = mapped_column(String(200))
    content_type: Mapped[str] = mapped_column(String(100), default="")
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    storage_path: Mapped[str] = mapped_column(String(300), default="")
    content: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True, deferred=True)  # file bytes live in the database
    extracted: Mapped[dict] = mapped_column(JSON, default=dict)
    extraction_status: Mapped[str] = mapped_column(String(30), default="pending")  # extracted | unread | pending
    confidence: Mapped[Decimal] = mapped_column(Money, default=Decimal("0.00"))
    uploaded_by: Mapped[str] = mapped_column(String(32), default="")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)

    claim: Mapped[Claim] = relationship(back_populates="documents")


class DamageLine(Base):
    """AI preliminary damage assessment, one row per damaged component."""

    __tablename__ = "damage_lines"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    claim_id: Mapped[str] = mapped_column(ForeignKey("claims.id"), index=True)
    component: Mapped[str] = mapped_column(String(40))
    label: Mapped[str] = mapped_column(String(80))
    severity: Mapped[str] = mapped_column(String(12))
    action: Mapped[str] = mapped_column(String(12))  # repair | replace
    part_category: Mapped[str] = mapped_column(String(20))
    confidence: Mapped[Decimal] = mapped_column(Money)
    part_inr: Mapped[Decimal] = mapped_column(Money, default=Decimal("0.00"))
    labour_inr: Mapped[Decimal] = mapped_column(Money, default=Decimal("0.00"))
    paint_inr: Mapped[Decimal] = mapped_column(Money, default=Decimal("0.00"))
    flags: Mapped[list] = mapped_column(JSON, default=list)


class Estimate(Base):
    """Garage estimate (claimed) vs rate-card benchmark (assessed). Lines are JSON for atomic versioning."""

    __tablename__ = "estimates"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    claim_id: Mapped[str] = mapped_column(ForeignKey("claims.id"), index=True)
    garage_id: Mapped[str | None] = mapped_column(ForeignKey("garages.id"), nullable=True)
    source: Mapped[str] = mapped_column(String(12))  # garage | ai
    lines: Mapped[list] = mapped_column(JSON, default=list)
    total_claimed_inr: Mapped[Decimal] = mapped_column(Money, default=Decimal("0.00"))
    total_approved_inr: Mapped[Decimal] = mapped_column(Money, default=Decimal("0.00"))
    anomalies: Mapped[list] = mapped_column(JSON, default=list)
    superseded: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)


class FraudIndicator(Base):
    __tablename__ = "fraud_indicators"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    claim_id: Mapped[str] = mapped_column(ForeignKey("claims.id"), index=True)
    code: Mapped[str] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(String(200))
    severity: Mapped[str] = mapped_column(String(10))
    weight: Mapped[Decimal] = mapped_column(Money)
    evidence: Mapped[str] = mapped_column(Text, default="")
    benign_explanation: Mapped[str] = mapped_column(Text, default="")
    recommended_action: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="open")  # open | cleared | substantiated
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)


class Task(Base):
    """Human work items created by agents: survey, SIU investigation, human review."""

    __tablename__ = "tasks"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    claim_id: Mapped[str] = mapped_column(ForeignKey("claims.id"), index=True)
    kind: Mapped[str] = mapped_column(String(30))  # survey | siu_investigation | human_review | document_chase
    assigned_role: Mapped[str] = mapped_column(String(32))
    reason: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="open", index=True)  # open | done | cancelled
    due_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    outcome: Mapped[str] = mapped_column(String(30), default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    resolved_by: Mapped[str] = mapped_column(String(32), default="")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)


class AgentRun(Base):
    """Decision-intelligence trace: every agent invocation, its inputs, outputs and latency."""

    __tablename__ = "agent_runs"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    claim_id: Mapped[str] = mapped_column(ForeignKey("claims.id"), index=True)
    run_no: Mapped[int] = mapped_column(Integer, default=1)
    agent: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(20), default="ok")  # ok | warn | error
    summary: Mapped[str] = mapped_column(Text, default="")
    output: Mapped[dict] = mapped_column(JSON, default=dict)
    tools: Mapped[list] = mapped_column(JSON, default=list)
    model: Mapped[str] = mapped_column(String(60), default="deterministic-rules-v1")
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    human_intervention: Mapped[bool] = mapped_column(Boolean, default=False)
    started_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)


class AgentAction(Base):
    """A next step proposed by an AI agent. It is only ever one of a small allow-list of tools and has passed (or failed)
    the deterministic action gate; consequential ones wait here for a person to accept or dismiss them."""

    __tablename__ = "agent_actions"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    claim_id: Mapped[str] = mapped_column(ForeignKey("claims.id"), index=True)
    run_no: Mapped[int] = mapped_column(Integer, default=1)
    agent: Mapped[str] = mapped_column(String(40))
    action: Mapped[str] = mapped_column(String(40))
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    rationale: Mapped[str] = mapped_column(Text, default="")
    fingerprint: Mapped[str] = mapped_column(String(64), default="")
    autonomy: Mapped[str] = mapped_column(String(12), default="recommend")  # recommend | auto
    status: Mapped[str] = mapped_column(String(20), default="proposed", index=True)  # proposed | executed | dismissed | blocked | superseded
    gate: Mapped[list] = mapped_column(JSON, default=list)
    provider: Mapped[str] = mapped_column(String(60), default="")
    decided_by: Mapped[str] = mapped_column(String(48), default="")
    decision_notes: Mapped[str] = mapped_column(Text, default="")
    result: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)
    decided_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)


class Settlement(Base):
    __tablename__ = "settlements"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    claim_id: Mapped[str] = mapped_column(ForeignKey("claims.id"), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(24), default="pending_approval", index=True)
    # pending_approval | approved | rejected | superseded | info_requested
    pathway: Mapped[str] = mapped_column(String(20), default="cashless")
    gross_assessed_inr: Mapped[Decimal] = mapped_column(Money)
    depreciation_inr: Mapped[Decimal] = mapped_column(Money)
    addon_waiver_inr: Mapped[Decimal] = mapped_column(Money)
    compulsory_excess_inr: Mapped[Decimal] = mapped_column(Money)
    voluntary_excess_inr: Mapped[Decimal] = mapped_column(Money)
    salvage_inr: Mapped[Decimal] = mapped_column(Money)
    manual_adjustment_inr: Mapped[Decimal] = mapped_column(Money, default=Decimal("0.00"))
    net_payable_inr: Mapped[Decimal] = mapped_column(Money)
    is_total_loss: Mapped[bool] = mapped_column(Boolean, default=False)
    idv_inr: Mapped[Decimal] = mapped_column(Money)
    scenarios: Mapped[list] = mapped_column(JSON, default=list)
    trace: Mapped[list] = mapped_column(JSON, default=list)
    citations: Mapped[list] = mapped_column(JSON, default=list)
    rule_versions: Mapped[dict] = mapped_column(JSON, default=dict)
    maker_id: Mapped[str] = mapped_column(String(48), default="system:settlement-agent")
    required_role: Mapped[str] = mapped_column(String(32), default="claims_handler")
    escalation_reasons: Mapped[list] = mapped_column(JSON, default=list)
    auto_approved: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)


class Approval(Base):
    __tablename__ = "approvals"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    settlement_id: Mapped[str] = mapped_column(ForeignKey("settlements.id"), index=True)
    claim_id: Mapped[str] = mapped_column(ForeignKey("claims.id"), index=True)
    checker_id: Mapped[str] = mapped_column(String(48))
    checker_role: Mapped[str] = mapped_column(String(32))
    decision: Mapped[str] = mapped_column(String(20))  # approved | rejected | info_requested
    rationale: Mapped[str] = mapped_column(Text, default="")
    doa_rule: Mapped[str] = mapped_column(String(60), default="")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)


class Payment(Base):
    __tablename__ = "payments"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_payment_idem"),
        # one live payment per settlement, enforced by the database (fresh databases; existing ones rely on the row lock)
        Index("uq_payment_live_settlement", "settlement_id", unique=True,
              postgresql_where=text("status in ('initiated', 'reconciled')"),
              sqlite_where=text("status in ('initiated', 'reconciled')")),
    )
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    claim_id: Mapped[str] = mapped_column(ForeignKey("claims.id"), index=True)
    settlement_id: Mapped[str] = mapped_column(ForeignKey("settlements.id"), index=True)
    amount_inr: Mapped[Decimal] = mapped_column(Money)
    payee: Mapped[str] = mapped_column(String(160))
    mode: Mapped[str] = mapped_column(String(10), default="NEFT")
    idempotency_key: Mapped[str] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(20), default="initiated")  # initiated | reconciled | failed
    utr: Mapped[str] = mapped_column(String(40), default="")
    initiated_by: Mapped[str] = mapped_column(String(48), default="")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)
    reconciled_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)


class Message(Base):
    __tablename__ = "messages"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    claim_id: Mapped[str] = mapped_column(ForeignKey("claims.id"), index=True)
    event: Mapped[str] = mapped_column(String(40))
    channel: Mapped[str] = mapped_column(String(12), default="sms")
    language: Mapped[str] = mapped_column(String(5), default="en")
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)


class AuditEvent(Base):
    """Append-only, hash-chained audit log (tamper evident)."""

    __tablename__ = "audit_events"
    seq: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    claim_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    actor: Mapped[str] = mapped_column(String(60))
    action: Mapped[str] = mapped_column(String(60))
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    prev_hash: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)
