from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import models  # noqa: F401
from app.database import Base
from app.models.company import Company
from app.models.fact_daily_revenue import FactDailyRevenue
from app.models.fact_dataset_version import FactDatasetVersion
from app.models.fact_kpi_snapshot import FactKpiSnapshot
from app.api.v1.dashboard_routes import DashboardScope, ScopeComputationContext, build_dashboard_response
from app.services.intelligence.tenant_data_state_service import TenantDataStateService


@pytest.fixture()
def db_session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    Base.metadata.create_all(bind=engine)
    session = TestingSessionLocal()
    session.add(Company(id=1, name="Acme"))
    session.commit()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def seed_history(
    db_session,
    *,
    dataset_mode: str,
    source_name: str,
    days: int,
    end_date: date,
    snapshots: int,
):
    db_session.add(
        FactDatasetVersion(
            company_id=1,
            version_label="v0001",
            source_name=source_name,
            source_format="csv",
            dataset_mode=dataset_mode,
            status="completed",
            rows_received=days,
            rows_inserted=days,
            rows_skipped=0,
            quality_score=100.0,
            active=True,
        )
    )
    for offset in range(days):
        point_date = end_date - timedelta(days=(days - offset - 1))
        db_session.add(
            FactDailyRevenue(
                company_id=1,
                date=point_date,
                total_revenue=1000.0 + offset,
                total_orders=10,
                avg_order_value=100.0,
                volatility_index=0.1,
            )
        )
    for index in range(snapshots):
        snapshot_date = end_date - timedelta(days=(snapshots - index - 1))
        db_session.add(
            FactKpiSnapshot(
                company_id=1,
                snapshot_date=snapshot_date,
                growth_score=70.0,
                stability_score=72.0,
                concentration_score=48.0,
                geo_score=64.0,
                ops_score=68.0,
                rdi_score=74.0,
                risk_class="guarded",
                confidence_score=0.82,
                model_version="EXECUTIVE_v1",
            )
        )
    db_session.commit()


def test_no_data_state_reports_blocking_no_data(db_session):
    payload = TenantDataStateService(db_session).evaluate(company_id=1, module_key="executive")

    assert payload["data_state"] == "no_data"
    assert payload["is_blocking_data_state"] is True
    assert payload["has_sufficient_data"] is False


def test_insufficient_data_state_requires_history_and_snapshot(db_session):
    seed_history(
        db_session,
        dataset_mode="replace",
        source_name="tenant.csv",
        days=10,
        end_date=date.today(),
        snapshots=0,
    )

    payload = TenantDataStateService(db_session).evaluate(company_id=1, module_key="executive")

    assert payload["data_state"] == "insufficient_data"
    assert payload["is_blocking_data_state"] is True
    assert "daily revenue points" in payload["data_state_reason"].lower()


def test_sample_data_state_is_explicitly_labeled(db_session):
    seed_history(
        db_session,
        dataset_mode="sample",
        source_name="Sample Dataset (sales.csv)",
        days=35,
        end_date=date.today(),
        snapshots=1,
    )

    payload = TenantDataStateService(db_session).evaluate(company_id=1, module_key="executive")

    assert payload["data_state"] == "sample_data"
    assert payload["is_blocking_data_state"] is False
    assert payload["data_origin"] == "sample"


def test_live_data_state_is_returned_for_sufficient_recent_real_data(db_session):
    seed_history(
        db_session,
        dataset_mode="replace",
        source_name="tenant.csv",
        days=35,
        end_date=date.today(),
        snapshots=1,
    )

    payload = TenantDataStateService(db_session).evaluate(company_id=1, module_key="executive")

    assert payload["data_state"] == "live_data"
    assert payload["is_blocking_data_state"] is False
    assert payload["data_origin"] == "live"
    assert payload["data_coverage_days"] == 35
    assert payload["earliest_daily_revenue_date"] is not None


def test_stale_data_state_is_returned_for_old_real_data(db_session):
    old_end_date = date.today() - timedelta(days=30)
    seed_history(
        db_session,
        dataset_mode="replace",
        source_name="tenant.csv",
        days=35,
        end_date=old_end_date,
        snapshots=1,
    )

    payload = TenantDataStateService(db_session).evaluate(company_id=1, module_key="executive")

    assert payload["data_state"] == "stale_data"
    assert payload["is_blocking_data_state"] is False
    assert "freshness target" in payload["data_state_reason"].lower()


def test_future_dated_data_is_blocked_from_live_state(db_session, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("MAX_FUTURE_DATA_DAYS", "90")
    future_end_date = date.today() + timedelta(days=365)
    seed_history(
        db_session,
        dataset_mode="replace",
        source_name="tenant.csv",
        days=35,
        end_date=future_end_date,
        snapshots=1,
    )

    payload = TenantDataStateService(db_session).evaluate(company_id=1, module_key="executive")

    assert payload["data_state"] == "insufficient_data"
    assert payload["is_blocking_data_state"] is True
    assert "future window" in payload["data_state_reason"].lower()


def test_dashboard_contract_includes_data_state_and_blocks_payload_when_empty(db_session):
    response = build_dashboard_response(
        db=db_session,
        company_id=1,
        module_key="executive",
        scope=DashboardScope(),
        context=ScopeComputationContext(
            anchor_date=None,
            available_snapshot_count=0,
            anchor_snapshot=None,
            latest_snapshot=None,
            previous_snapshot=None,
        ),
        payload_factory=lambda: {"should_not_appear": True},
    )

    assert response["data_state"] == "no_data"
    assert response["is_blocking_data_state"] is True
    assert "should_not_appear" not in response
    assert response["provenance"]["data_state"] == "no_data"
    assert response["provenance"]["confidence_level"] == "unavailable"
    assert response["provenance"]["provenance_summary"]


def test_dashboard_contract_attaches_live_provenance_for_executive_payload(db_session):
    seed_history(
        db_session,
        dataset_mode="replace",
        source_name="tenant.csv",
        days=35,
        end_date=date.today(),
        snapshots=1,
    )

    response = build_dashboard_response(
        db=db_session,
        company_id=1,
        module_key="executive",
        scope=DashboardScope(),
        context=ScopeComputationContext(
            anchor_date=None,
            available_snapshot_count=1,
            anchor_snapshot=None,
            latest_snapshot=None,
            previous_snapshot=None,
        ),
        payload_factory=lambda: {
            "model_version": "EXECUTIVE_v1",
            "snapshot_date": date.today().isoformat(),
            "metrics": {"business_health_score": 72.0},
            "forecast": {"reliability_score": 0.84, "output_confidence_label": "high-confidence"},
        },
    )

    assert response["provenance"]["data_state"] == "live_data"
    assert response["provenance"]["confidence_level"] == "high"
    assert response["provenance"]["data_coverage_days"] == 35
    assert response["provenance"]["model_version"] == "EXECUTIVE_v1"
