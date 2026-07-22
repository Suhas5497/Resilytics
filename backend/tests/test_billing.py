"""
Unit tests for the billing / plan-limits / usage-service layer.
All tests use SQLite in-memory so no Postgres or Stripe credentials are needed.
"""
from __future__ import annotations

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, event as sa_event
from sqlalchemy.orm import Session, sessionmaker

from app.database import Base
from app.models.company import Company
from app.models.user import User
from app.models.fact_usage_event import FactUsageEvent
from app.services.billing.plan_limits import (
    PLAN_LIMITS,
    resolve_plan,
    canonical_plan_name,
)
from app.services.billing.usage_service import UsageService


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture()
def db():
    eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})

    @sa_event.listens_for(eng, "connect")
    def _set_fk(conn, _rec):
        conn.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(bind=eng)
    SessionLocal = sessionmaker(bind=eng)
    session = SessionLocal()
    yield session
    session.close()
    Base.metadata.drop_all(bind=eng)


@pytest.fixture()
def company(db: Session) -> Company:
    c = Company(name="Test Co", subscription_plan="pro", subscription_status="active")
    db.add(c)
    db.commit()
    db.refresh(c)
    return c


@pytest.fixture()
def free_company(db: Session) -> Company:
    # Use the same db fixture — each test already has its own fresh DB
    c = Company(name="Free Co", subscription_plan="free", subscription_status="active")
    db.add(c)
    db.commit()
    db.refresh(c)
    return c


# ---------------------------------------------------------------------------
# Plan limits unit tests
# ---------------------------------------------------------------------------

def test_resolve_plan_free():
    plan = resolve_plan("free")
    assert plan.display_name == "Free"
    assert plan.max_ai_queries_monthly == 5
    # Shock simulator is now a free-tier feature with a 3/month taste allowance.
    assert plan.max_shock_simulations_monthly == 3
    assert "shock_simulator" in plan.features
    # Scenario simulator remains Pro-only.
    assert plan.max_scenario_simulations_monthly == 0
    assert "scenario_simulator" not in plan.features


def test_resolve_plan_legacy_starter():
    plan = resolve_plan("starter")
    assert plan.display_name == "Free"


def test_resolve_plan_pro():
    plan = resolve_plan("pro")
    assert plan.max_ai_queries_monthly == 200
    assert plan.max_seats == 5
    assert "shock_simulator" in plan.features


def test_resolve_plan_enterprise_unlimited():
    plan = resolve_plan("enterprise")
    assert plan.max_ai_queries_monthly is None
    assert plan.max_rows_total is None
    assert plan.is_unlimited("max_rows_total")


def test_canonical_plan_name_aliases():
    assert canonical_plan_name("starter") == "free"
    assert canonical_plan_name("professional") == "pro"
    assert canonical_plan_name("advanced") == "pro"
    assert canonical_plan_name("enterprise") == "enterprise"


def test_all_plans_have_required_fields():
    for key, plan in PLAN_LIMITS.items():
        assert plan.display_name, f"Plan {key} missing display_name"
        assert isinstance(plan.features, frozenset)


# ---------------------------------------------------------------------------
# UsageService — recording and querying
# ---------------------------------------------------------------------------

def test_record_and_query_monthly(db: Session, company: Company):
    svc = UsageService(db)
    svc.record(company.id, "ai_queries")
    svc.record(company.id, "ai_queries")
    svc.record(company.id, "shock_simulations")

    monthly = svc.monthly_usage(company.id)
    assert monthly["ai_queries"] == 2
    assert monthly["shock_simulations"] == 1


def test_lifetime_usage(db: Session, company: Company):
    svc = UsageService(db)
    svc.record(company.id, "rows_ingested", quantity=5000)
    svc.record(company.id, "rows_ingested", quantity=3000)

    lifetime = svc.lifetime_usage(company.id)
    assert lifetime["rows_ingested"] >= 8000


def test_usage_summary_shape(db: Session, company: Company):
    summary = UsageService(db).usage_summary(company.id)
    assert summary["plan"] == "pro"
    assert "usage" in summary
    assert "ai_queries_this_month" in summary["usage"]
    assert "shock_simulations_this_month" in summary["usage"]
    assert "scenario_simulations_this_month" in summary["usage"]
    assert "rows_ingested_total" in summary["usage"]
    assert "seats" in summary["usage"]
    assert "features" in summary


# ---------------------------------------------------------------------------
# UsageService — plan enforcement
# ---------------------------------------------------------------------------

def test_free_plan_allows_shock_sims_up_to_monthly_limit(db: Session, free_company: Company):
    svc = UsageService(db)
    # Free plan grants 3 shock simulations/month — the first three must pass.
    for _ in range(3):
        svc.check_and_raise(free_company.id, "shock_simulations")
        svc.record(free_company.id, "shock_simulations")

    # The fourth is blocked with a limit-reached 402 (not a feature-locked 402).
    with pytest.raises(HTTPException) as exc_info:
        svc.check_and_raise(free_company.id, "shock_simulations")
    assert exc_info.value.status_code == 402
    detail = exc_info.value.detail
    assert detail["error"] == "plan_limit_exceeded"
    assert detail["limit"] == 3
    assert detail["used"] >= 3


def test_check_passes_when_under_limit(db: Session, company: Company):
    # Pro plan allows 200 AI queries/month; we haven't hit that yet per-company in this test
    svc = UsageService(db)
    # Should not raise
    svc.check_and_raise(company.id, "ai_queries")


def test_check_raises_402_when_monthly_limit_hit(db: Session, free_company: Company):
    svc = UsageService(db)
    # Free plan: 5 AI queries/month
    for _ in range(5):
        svc.record(free_company.id, "ai_queries")

    with pytest.raises(HTTPException) as exc_info:
        svc.check_and_raise(free_company.id, "ai_queries")
    assert exc_info.value.status_code == 402
    detail = exc_info.value.detail
    assert detail["used"] >= 5
    assert detail["limit"] == 5


def test_enterprise_plan_never_raises(db: Session):
    eng_company = Company(name="Ent Co", subscription_plan="enterprise", subscription_status="active")
    db.add(eng_company)
    db.commit()
    db.refresh(eng_company)

    svc = UsageService(db)
    # Record many events — should never raise
    for _ in range(1000):
        svc.record(eng_company.id, "ai_queries")
    svc.check_and_raise(eng_company.id, "ai_queries")  # must not raise
    svc.check_and_raise(eng_company.id, "shock_simulations")
    svc.check_and_raise(eng_company.id, "scenario_simulations")


def test_usage_entry_unlimited_fields(db: Session):
    plan = resolve_plan("enterprise")
    svc = UsageService(db)
    # Build a fake company_id query via summary — just test the _entry helper result shape
    eng_company = Company(name="Ent Co 2", subscription_plan="enterprise", subscription_status="active")
    db.add(eng_company)
    db.commit()
    db.refresh(eng_company)

    summary = svc.usage_summary(eng_company.id)
    ai_entry = summary["usage"]["ai_queries_this_month"]
    assert ai_entry["unlimited"] is True
    assert ai_entry["limit"] is None
    assert ai_entry["remaining"] is None
