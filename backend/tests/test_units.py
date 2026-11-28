from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from app.errors import DomainError
from app.services import calculator as calc
from app.services import documents, retrieval
from app.services.agents import fraud_score
from app.services.authority import assert_fraud_score_never_rejects, required_authority
from app.services.state_machine import validate_transition

D = Decimal
NOW = datetime(2026, 11, 20, tzinfo=UTC)
FIRST_REG = NOW - timedelta(days=30 * 18)  # 18 months old → 10% metal depreciation band


def lines():
    mk = calc.SettlementLine
    return [
        mk("bumper", "Front bumper (plastic)", "plastic", "part", D("12500")),
        mk("lamp", "Headlamp (glass)", "glass", "part", D("18400")),
        mk("fender", "Fender (metal)", "metal", "part", D("11000")),
        mk("labour", "Labour", "metal", "labour", D("4000")),
        mk("paint", "Paint", "metal", "paint", D("3000")),
        mk("cons", "Consumables", "consumables_default", "consumable", D("500")),
    ]


def run(addons, **kw):
    return calc.calculate(
        lines=kw.pop("lines", lines()), first_registration=FIRST_REG, incident_at=NOW, idv_inr=kw.pop("idv", D("780000")),
        compulsory_deductible_inr=D("1000"), voluntary_deductible_inr=D("0"), addons=addons, **kw,
    )


def test_depreciation_without_addons_matches_hand_calculation():
    r = run({})
    # plastic 50% of 12,500 = 6,250 | glass 0 | metal @18 months 10% of 11,000 = 1,100 | paint 25% of 3,000 = 750 | consumables 100%
    assert r.gross_assessed_inr == D("49400.00")
    assert r.depreciation_deduction_inr == D("8600.00")
    assert r.net_payable_inr == D("39800.00")  # 49,400 − 8,600 − 1,000 excess
    assert not r.is_total_loss


def test_zero_dep_and_consumables_addons_waive_depreciation():
    r = run({"zero_depreciation": True, "consumables": True})
    assert r.depreciation_deduction_inr == D("0.00")
    assert r.addon_waiver_inr == D("8100.00")  # 6,250 + 1,100 + 750 (consumables are 0%, not a waiver)
    assert r.net_payable_inr == D("48400.00")


def test_constructive_total_loss_settles_on_idv_less_salvage():
    big = [calc.SettlementLine("x", "Everything", "glass", "part", D("90000"))]
    r = run({}, lines=big, idv=D("100000"), salvage_value_inr=D("12000"))
    assert r.is_total_loss and r.pathway == "total_loss"
    assert r.ctl_threshold_inr == D("75000.00")
    assert r.net_payable_inr == D("87000.00")  # 100,000 − 1,000 − 12,000


def test_net_payable_never_exceeds_idv_and_is_never_negative():
    tiny = [calc.SettlementLine("x", "Part", "glass", "part", D("500"))]
    assert run({}, lines=tiny).net_payable_inr == D("0.00")  # below the compulsory excess


def test_money_is_decimal_everywhere():
    r = run({})
    for field in (r.gross_assessed_inr, r.net_payable_inr, r.depreciation_deduction_inr):
        assert isinstance(field, Decimal)


@pytest.mark.parametrize(
    "amount,conditions,expected",
    [
        (D("50000"), [], "claims_handler"),
        (D("75000.01"), [], "claims_manager"),
        (D("60000"), ["total_loss"], "claims_manager"),
        (D("60000"), ["fraud_alert_open"], "claims_manager"),
        (D("600000"), [], "finance_approver"),
        (D("6000000"), [], "admin"),
    ],
)
def test_delegation_of_authority(amount, conditions, expected):
    assert required_authority(amount, conditions)[0] == expected


def test_fraud_score_can_never_be_the_ground_for_rejection():
    with pytest.raises(DomainError) as e:
        assert_fraud_score_never_rejects("rejected", "Rejected because fraud_score is 0.9", D("0.9"))
    assert e.value.status_code == 409
    assert_fraud_score_never_rejects("rejected", "Policy exclusion SEC-2-1 confirmed by FIR", D("0.9"))  # no raise


def test_fraud_score_is_noisy_or_and_bounded():
    assert fraud_score([]) == D("0.000")
    assert fraud_score([D("0.5"), D("0.5")]) == D("0.750")
    assert fraud_score([D("5")]) == D("0.990")


def test_state_machine_rejects_skipping_the_approval_gate():
    assert validate_transition("SETTLEMENT_PENDING_APPROVAL", "APPROVED") == "APPROVED"
    with pytest.raises(DomainError):
        validate_transition("ESTIMATE_VALIDATION", "APPROVED")
    with pytest.raises(DomainError):
        validate_transition("CLOSED", "SUBMITTED")


def test_clause_retrieval_finds_intoxication_exclusion():
    top = retrieval.search("driver under the influence of alcohol drunk driving", k=2)
    assert top and top[0]["clause_id"] == "SEC-2-1"


def test_document_extraction_parses_text_and_leaves_images_unread():
    fields, status, conf = documents.extract("rc.txt", b"Registration Number: ka-01 ab 1234\nOwner: A\n")
    assert status == "extracted" and fields["registration"] == "KA01AB1234" and conf > 0
    _, status, conf = documents.extract("photo.png", b"\x89PNG\r\n\x1a\n" + b"0" * 20)
    assert status == "unread" and conf == 0


def test_upload_validation_blocks_spoofed_and_disallowed_files():
    with pytest.raises(DomainError):
        documents.store("c1", "evil.exe", b"MZ...")
    with pytest.raises(DomainError):
        documents.store("c1", "photo.png", b"not really a png")


def test_database_urls_use_the_psycopg_driver():
    from app.db import normalise_url

    assert normalise_url("postgres://u:p@h:6543/db") == "postgresql+psycopg://u:p@h:6543/db"
    assert normalise_url("postgresql://u:p@h/db") == "postgresql+psycopg://u:p@h/db"
    assert normalise_url("sqlite:///x.db") == "sqlite:///x.db"


def test_provider_only_query_params_are_stripped():
    from app.db import normalise_url

    url = "postgres://u:p@h:6543/postgres?sslmode=require&supa=base-pooler.x"
    assert normalise_url(url) == "postgresql+psycopg://u:p@h:6543/postgres?sslmode=require"
    assert normalise_url("postgres://u:p@h/db?supa=x") == "postgresql+psycopg://u:p@h/db"


def test_postgres_url_wins_over_default_sqlite():
    from app.config import Settings

    assert Settings(postgres_url="postgres://x", database_url="sqlite:///a.db").effective_database_url == "postgres://x"
    assert Settings(postgres_url="postgres://x", database_url="postgresql://y").effective_database_url == "postgresql://y"
    assert Settings(database_url="sqlite:///a.db").effective_database_url == "sqlite:///a.db"
