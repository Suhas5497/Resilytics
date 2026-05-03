from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import models  # noqa: F401
from app.api.v2.executive_routes import ScenarioRunRequest, create_scenario_run
from app.database import Base
from app.models.company import Company
from app.models.fact_async_job import FactAsyncJob
from app.services.async_job_service import AsyncJobService
from app.services.platform.secret_manager import SecretManager
from app.workers.worker_simulations import execute_scenario_simulation


@pytest.fixture()
def db_session(monkeypatch: pytest.MonkeyPatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    Base.metadata.create_all(bind=engine)
    monkeypatch.setenv("SECRET_ENCRYPTION_KEY", "test-secret-encryption-key")
    SecretManager.reset_cache()
    monkeypatch.setattr("app.workers._job_runtime.SessionLocal", TestingSessionLocal)
    session = TestingSessionLocal()
    session.add(Company(id=1, name="Acme"))
    session.commit()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()
        SecretManager.reset_cache()


def test_submit_scenario_run_is_idempotent(db_session, monkeypatch: pytest.MonkeyPatch):
    calls: list[dict[str, str]] = []

    def fake_enqueue_job(*, queue_name: str, job_id: str, function_path: str, kwargs: dict[str, str]):
        calls.append(
            {
                "queue_name": queue_name,
                "job_id": job_id,
                "function_path": function_path,
            }
        )
        return {"job_id": job_id, "queue_name": queue_name, "status": "queued"}

    monkeypatch.setattr("app.services.async_job_service.enqueue_job", fake_enqueue_job)

    service = AsyncJobService(db_session)
    first = service.submit_scenario_run(
        company_id=1,
        user_id=7,
        question="What happens if revenue drops 20%?",
        assumptions={"region": "north"},
        iterations=5000,
        lambda_risk=0.9,
        submitted_by="user:7",
    )
    second = service.submit_scenario_run(
        company_id=1,
        user_id=7,
        question="What happens if revenue drops 20%?",
        assumptions={"region": "north"},
        iterations=5000,
        lambda_risk=0.9,
        submitted_by="user:7",
    )

    assert first["job_id"] == second["job_id"]
    assert first["queue_name"] == "simulations"
    assert len(calls) == 1


def test_submit_connector_ingestion_sanitizes_request_and_encrypts_full_payload(
    db_session,
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(
        "app.services.async_job_service.enqueue_job",
        lambda **kwargs: {"job_id": kwargs["job_id"], "queue_name": kwargs["queue_name"], "status": "queued"},
    )

    service = AsyncJobService(db_session)
    result = service.submit_connector_ingestion(
        company_id=1,
        connector_type="shopify",
        config={
            "shop": "demo.myshopify.com",
            "access_token": "top-secret-token",
            "connection_uri": "postgresql://user:password@example.com:5432/demo",
        },
        source_name="shopify_source",
        refresh_warehouse=True,
        submitted_by="user:9",
    )

    row = db_session.query(FactAsyncJob).filter(FactAsyncJob.job_id == result["job_id"]).first()
    assert row is not None
    assert row.encrypted_request_json
    request_payload = json.loads(row.request_json or "{}")
    assert request_payload["config"]["shop"] == "demo.myshopify.com"
    assert "access_token" not in json.dumps(request_payload)
    assert "connection_uri" not in json.dumps(request_payload)

    decrypted = SecretManager.from_env().decrypt_json(row.encrypted_request_json, default={})
    assert decrypted["config"]["access_token"] == "top-secret-token"
    assert decrypted["config"]["connection_uri"].startswith("postgresql://")


def test_scenario_worker_marks_job_completed(db_session, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(
        "app.services.async_job_service.enqueue_job",
        lambda **kwargs: {"job_id": kwargs["job_id"], "queue_name": kwargs["queue_name"], "status": "queued"},
    )
    monkeypatch.setattr(
        "app.workers.worker_simulations.ScenarioRunService.run",
        lambda self, **kwargs: {
            "scenario_run_id": kwargs["scenario_run_id"],
            "status": "completed",
            "recommended_decision": "Mitigation: Retention + Pricing Defense",
        },
    )

    service = AsyncJobService(db_session)
    queued = service.submit_scenario_run(
        company_id=1,
        user_id=5,
        question="What happens if revenue declines 20%?",
        assumptions={},
        iterations=1000,
        lambda_risk=0.5,
        submitted_by="user:5",
    )

    payload = execute_scenario_simulation(queued["job_id"])
    row = db_session.query(FactAsyncJob).filter(FactAsyncJob.job_id == queued["job_id"]).first()

    assert payload["status"] == "completed"
    assert row is not None
    assert row.status == "completed"
    assert json.loads(row.result_ref)["type"] == "scenario_run"


def test_worker_marks_failed_and_dead_lettered_when_retries_exhausted(
    db_session,
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(
        "app.services.async_job_service.enqueue_job",
        lambda **kwargs: {"job_id": kwargs["job_id"], "queue_name": kwargs["queue_name"], "status": "queued"},
    )
    monkeypatch.setattr(
        "app.workers.worker_simulations.ScenarioRunService.run",
        lambda self, **kwargs: (_ for _ in ()).throw(ValueError("sim failure")),
    )
    monkeypatch.setattr("app.workers._job_runtime.get_current_job", lambda: SimpleNamespace(retries_left=0))

    service = AsyncJobService(db_session)
    queued = service.submit_scenario_run(
        company_id=1,
        user_id=5,
        question="What happens if revenue declines 20%?",
        assumptions={},
        iterations=1000,
        lambda_risk=0.5,
        submitted_by="user:5",
    )

    with pytest.raises(ValueError, match="sim failure"):
        execute_scenario_simulation(queued["job_id"])

    row = db_session.query(FactAsyncJob).filter(FactAsyncJob.job_id == queued["job_id"]).first()
    assert row is not None
    assert row.status == "failed"
    assert row.dead_lettered_at is not None


def test_worker_rejects_tenant_context_mismatch(db_session, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(
        "app.services.async_job_service.enqueue_job",
        lambda **kwargs: {"job_id": kwargs["job_id"], "queue_name": kwargs["queue_name"], "status": "queued"},
    )
    monkeypatch.setattr("app.workers._job_runtime.get_current_job", lambda: SimpleNamespace(retries_left=0))

    service = AsyncJobService(db_session)
    queued = service.submit_scenario_run(
        company_id=1,
        user_id=3,
        question="Run scenario",
        assumptions={},
        iterations=1000,
        lambda_risk=0.6,
        submitted_by="user:3",
    )
    row = db_session.query(FactAsyncJob).filter(FactAsyncJob.job_id == queued["job_id"]).first()
    payload = json.loads(row.request_json or "{}")
    payload["company_id"] = 999
    row.request_json = json.dumps(payload, sort_keys=True)
    db_session.add(row)
    db_session.commit()

    with pytest.raises(ValueError, match="tenant context mismatch"):
        execute_scenario_simulation(queued["job_id"])

    db_session.refresh(row)
    assert row.status == "failed"


def test_get_result_marks_stale_queued_job_failed(db_session, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(
        "app.services.async_job_service.enqueue_job",
        lambda **kwargs: {"job_id": kwargs["job_id"], "queue_name": kwargs["queue_name"], "status": "queued"},
    )
    monkeypatch.setattr(AsyncJobService, "_rq_job_status", lambda self, row: None)
    monkeypatch.setattr(AsyncJobService, "_active_job_stale_grace_seconds", lambda self, row: 0)

    service = AsyncJobService(db_session)
    queued = service.submit_scenario_run(
        company_id=1,
        user_id=5,
        question="What happens if revenue declines 20%?",
        assumptions={},
        iterations=1000,
        lambda_risk=0.5,
        submitted_by="user:5",
    )
    row = db_session.query(FactAsyncJob).filter(FactAsyncJob.job_id == queued["job_id"]).first()
    assert row is not None
    row.created_at = datetime.now(timezone.utc) - timedelta(minutes=10)
    db_session.add(row)
    db_session.commit()

    payload = service.get_result(company_id=1, job_id=queued["job_id"])

    db_session.refresh(row)
    assert payload is not None
    assert payload["status"] == "failed"
    assert "lost" in str(payload["error_message"]).lower()
    assert row.status == "failed"
    assert row.dead_lettered_at is not None


def test_submit_scenario_run_replaces_stale_duplicate_job(db_session, monkeypatch: pytest.MonkeyPatch):
    calls: list[str] = []

    def fake_enqueue_job(*, queue_name: str, job_id: str, function_path: str, kwargs: dict[str, str]):
        calls.append(job_id)
        return {"job_id": job_id, "queue_name": queue_name, "status": "queued"}

    monkeypatch.setattr("app.services.async_job_service.enqueue_job", fake_enqueue_job)
    monkeypatch.setattr(AsyncJobService, "_rq_job_status", lambda self, row: None)
    monkeypatch.setattr(AsyncJobService, "_active_job_stale_grace_seconds", lambda self, row: 0)

    service = AsyncJobService(db_session)
    first = service.submit_scenario_run(
        company_id=1,
        user_id=7,
        question="What happens if revenue drops 20%?",
        assumptions={"region": "north"},
        iterations=5000,
        lambda_risk=0.9,
        submitted_by="user:7",
    )
    stale_row = db_session.query(FactAsyncJob).filter(FactAsyncJob.job_id == first["job_id"]).first()
    assert stale_row is not None
    stale_row.created_at = datetime.now(timezone.utc) - timedelta(hours=1)
    db_session.add(stale_row)
    db_session.commit()

    second = service.submit_scenario_run(
        company_id=1,
        user_id=7,
        question="What happens if revenue drops 20%?",
        assumptions={"region": "north"},
        iterations=5000,
        lambda_risk=0.9,
        submitted_by="user:7",
    )

    db_session.refresh(stale_row)
    assert stale_row.status == "failed"
    assert first["job_id"] != second["job_id"]
    assert len(calls) == 2


def test_queued_jobs_use_short_stale_grace(db_session):
    service = AsyncJobService(db_session)
    row = SimpleNamespace(status="queued", started_at=None, queue_name="simulations")

    assert service._active_job_stale_grace_seconds(row) == 60


def test_rq_job_status_returns_none_when_queued_job_is_missing_from_queue(db_session, monkeypatch: pytest.MonkeyPatch):
    class FakeJob:
        @staticmethod
        def get_status(refresh: bool = True):
            _ = refresh
            return "queued"

    class FakeRegistry:
        @staticmethod
        def get_job_ids():
            return []

    class FakeQueue:
        job_ids: list[str] = []
        started_job_registry = FakeRegistry()
        scheduled_job_registry = FakeRegistry()
        deferred_job_registry = FakeRegistry()

    monkeypatch.setattr("app.services.async_job_service.get_redis_connection", lambda: object())
    monkeypatch.setattr("app.services.async_job_service.Job.fetch", lambda job_id, connection: FakeJob())
    monkeypatch.setattr("app.services.async_job_service.get_queue", lambda name: FakeQueue())

    service = AsyncJobService(db_session)
    row = SimpleNamespace(job_id="job-1", rq_job_id="job-1", queue_name="simulations")

    assert service._rq_job_status(row) is None


def test_executive_route_returns_queued_job_payload(db_session, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(
        AsyncJobService,
        "submit_scenario_run",
        lambda self, **kwargs: {
            "job_id": "job_123",
            "status": "queued",
            "queue_name": "simulations",
            "urls": {"status": "/api/v2/jobs/job_123", "result": "/api/v2/jobs/job_123/result"},
        },
    )

    current_user = SimpleNamespace(id=11, company_id=1)
    response = create_scenario_run(
        payload=ScenarioRunRequest(question="What if revenue declines 20%?"),
        db=db_session,
        current_user=current_user,
    )

    assert response["job_id"] == "job_123"
    assert response["status"] == "queued"
