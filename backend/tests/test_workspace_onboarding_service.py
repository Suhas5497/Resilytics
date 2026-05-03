from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import models  # noqa: F401
from app.database import Base
from app.models.company import Company
from app.models.user import User
from app.services.onboarding.workspace_onboarding_service import WorkspaceOnboardingService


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
    session.add(
        User(
            id=1,
            email="admin@acme.local",
            password_hash="pbkdf2_sha256$120000$salt$hash",
            company_id=1,
            role="admin",
        )
    )
    session.commit()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def test_workspace_status_reports_empty_tenant(db_session):
    payload = WorkspaceOnboardingService(db_session).status(company_id=1)

    assert payload["company_id"] == 1
    assert payload["has_data"] is False
    assert payload["data_state"] == "no_data"
    assert payload["recommended_route"] == "/dashboard/onboarding"
    assert payload["dataset_version_count"] == 0


def test_load_sample_dataset_marks_workspace_ready(db_session, monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    sample_path = tmp_path / "sample.csv"
    pd.DataFrame(
        [
            {
                "Order Date": "2026-01-01 10:30:00",
                "Product": "SKU-ALPHA",
                "Quantity Ordered": 3,
                "Price Each": 120.5,
                "Sales": 361.5,
                "Margin": 90.38,
                "Discount Rate": 0.05,
                "Marketing Spend": 25.0,
                "City": "New York",
                "channel": "online",
                "currency": "USD",
                "customer_id": "CUST-1001",
            },
            {
                "Order Date": "2026-01-03 14:15:00",
                "Product": "SKU-BETA",
                "Quantity Ordered": 1,
                "Price Each": 450.0,
                "Sales": 450.0,
                "Margin": 112.5,
                "Discount Rate": 0.0,
                "Marketing Spend": 40.0,
                "City": "San Francisco",
                "channel": "retail",
                "currency": "USD",
                "customer_id": "CUST-1002",
            },
        ]
    ).to_csv(sample_path, index=False)

    monkeypatch.setattr(
        WorkspaceOnboardingService,
        "sample_dataset_path",
        staticmethod(lambda: sample_path),
    )
    monkeypatch.setattr(
        "app.services.onboarding.workspace_onboarding_service.AlertService.evaluate_rules",
        lambda self, **kwargs: {"events_created_count": 0},
    )

    service = WorkspaceOnboardingService(db_session)
    response = service.load_sample_dataset(company_id=1, user_id=1)

    assert response["dataset_origin"] == "sample"
    assert response["dataset_version_label"] == "v0001"
    assert response["workspace_status"]["has_data"] is True
    assert response["workspace_status"]["recommended_route"] == "/dashboard/business-health"
    assert response["workspace_status"]["dataset_version_count"] == 1
    assert response["workspace_status"]["sales_row_count"] > 0
    assert response["workspace_status"]["data_state"] == "sample_data"
