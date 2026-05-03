from __future__ import annotations

from io import BytesIO
from pathlib import Path

import pandas as pd
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import models  # noqa: F401
from app.database import Base
from app.models.company import Company
from app.models.fact_assistant_message import FactAssistantMessage
from app.models.fact_async_job import FactAsyncJob
from app.models.fact_dataset_version import FactDatasetVersion
from app.models.fact_sales import FactSales
from app.models.user import User
from app.services.onboarding.demo_state_service import DemoStateError, DemoStateService
from app.services.onboarding.upload_workflow_service import UploadWorkflowService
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
    session.add_all(
        [
            Company(id=1, name="Acme Demo"),
            Company(id=2, name="Beta Demo"),
            User(
                id=1,
                email="admin@acme.local",
                password_hash="pbkdf2_sha256$120000$salt$hash",
                company_id=1,
                role="admin",
            ),
            User(
                id=2,
                email="admin@beta.local",
                password_hash="pbkdf2_sha256$120000$salt$hash",
                company_id=2,
                role="admin",
            ),
        ]
    )
    session.commit()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _csv_bytes(df: pd.DataFrame) -> bytes:
    buffer = BytesIO()
    df.to_csv(buffer, index=False)
    return buffer.getvalue()


def _sales_frame(*, days: int = 35, prefix: str = "SKU") -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "OrderDate": f"2026-01-{day:02d} 10:30:00",
                "ProductName": f"{prefix}-{day:03d}",
                "Units": 1,
                "UnitPrice": 100.0 + day,
                "Revenue_USD": 100.0 + day,
                "City": "New York",
            }
            for day in range(1, days + 1)
        ]
    )


def test_reset_tenant_is_company_scoped(db_session, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(
        DemoStateService,
        "_sync_warehouse",
        staticmethod(lambda **kwargs: {"status": "skipped", "company_id": kwargs["company_id"]}),
    )

    upload_service = UploadWorkflowService(db_session)
    upload_service.execute_upload(
        company_id=1,
        user_id=1,
        filename="acme.csv",
        raw_bytes=_csv_bytes(_sales_frame(prefix="ACME")),
    )
    upload_service.execute_upload(
        company_id=2,
        user_id=2,
        filename="beta.csv",
        raw_bytes=_csv_bytes(_sales_frame(prefix="BETA")),
    )
    db_session.add(
        FactAsyncJob(
            job_id="job-acme-1",
            company_id=1,
            job_type="simulation",
            status="completed",
        )
    )
    db_session.add(
        FactAssistantMessage(
            company_id=1,
            user_id=1,
            conversation_id="conv-acme",
            role="assistant",
            content="Decision summary",
        )
    )
    db_session.commit()

    summary = DemoStateService(db_session).reset_tenant(company_id=1)

    assert summary["workspace_status"]["has_data"] is False
    assert (
        db_session.query(FactDatasetVersion)
        .filter(FactDatasetVersion.company_id == 1)
        .count()
        == 0
    )
    assert (
        db_session.query(FactSales)
        .filter(FactSales.company_id == 1)
        .count()
        == 0
    )
    assert (
        db_session.query(FactAsyncJob)
        .filter(FactAsyncJob.company_id == 1)
        .count()
        == 0
    )
    assert (
        db_session.query(FactAssistantMessage)
        .filter(FactAssistantMessage.company_id == 1)
        .count()
        == 0
    )
    assert WorkspaceOnboardingService(db_session).status(company_id=2)["has_data"] is True


def test_prepare_sample_preset_loads_workspace(db_session, monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    sample_path = tmp_path / "sample.csv"
    _sales_frame(days=2, prefix="SAMPLE").to_csv(sample_path, index=False)

    monkeypatch.setattr(
        DemoStateService,
        "_sync_warehouse",
        staticmethod(lambda **kwargs: {"status": "skipped", "company_id": kwargs["company_id"]}),
    )
    monkeypatch.setattr(
        WorkspaceOnboardingService,
        "sample_dataset_path",
        staticmethod(lambda: sample_path),
    )
    monkeypatch.setattr(
        "app.services.onboarding.workspace_onboarding_service.AlertService.evaluate_rules",
        lambda self, **kwargs: {"events_created_count": 0},
    )

    payload = DemoStateService(db_session).prepare_preset(
        company_id=1,
        preset=DemoStateService.PRESET_SAMPLE_DATA,
    )

    assert payload["workspace_transition_mode"] == "sample"
    assert payload["workspace_status"]["data_state"] == "sample_data"
    assert payload["dataset_version_label"] == "v0001"


def test_prepare_live_preset_uses_existing_upload_workflow(
    db_session,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
):
    dataset_path = tmp_path / "live.csv"
    _sales_frame(prefix="LIVE").to_csv(dataset_path, index=False)
    monkeypatch.setattr(
        DemoStateService,
        "_sync_warehouse",
        staticmethod(lambda **kwargs: {"status": "skipped", "company_id": kwargs["company_id"]}),
    )

    payload = DemoStateService(db_session).prepare_preset(
        company_id=1,
        preset=DemoStateService.PRESET_LIVE_DATA,
        dataset_path=dataset_path,
    )

    assert payload["workspace_transition_mode"] == "live"
    assert payload["workspace_status"]["has_data"] is True
    assert payload["seeded_dataset_path"].endswith("live.csv")


def test_prepare_live_preset_requires_dataset_path(db_session, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(
        DemoStateService,
        "_sync_warehouse",
        staticmethod(lambda **kwargs: {"status": "skipped", "company_id": kwargs["company_id"]}),
    )

    with pytest.raises(DemoStateError):
        DemoStateService(db_session).prepare_preset(
            company_id=1,
            preset=DemoStateService.PRESET_LIVE_DATA,
        )
