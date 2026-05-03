from __future__ import annotations

from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import models  # noqa: F401
from app.api.v1 import auth_routes as auth_routes_module
from app.api.v1 import onboarding_routes as onboarding_routes_module
from app.api.v1.auth_routes import router as auth_router
from app.api.v1.onboarding_routes import router as onboarding_router
from app.database import Base, get_db
from app.models.company import Company
from app.models.user import User
from app.services import monitoring_service as monitoring_module
from app.services.monitoring_service import MonitoringService


def _build_sqlite_session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine, tables=[Company.__table__, User.__table__])
    return TestingSessionLocal


def _build_client(router, session_local):
    app = FastAPI()
    app.include_router(router, prefix="/api/v1")

    def override_get_db():
        db = session_local()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    return TestClient(app)


def _build_full_sqlite_session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)
    return TestingSessionLocal


def test_demo_login_returns_404_when_demo_mode_disabled(monkeypatch):
    session_local = _build_sqlite_session()
    client = _build_client(auth_router, session_local)
    monkeypatch.setattr(auth_routes_module, "write_audit_event", lambda *args, **kwargs: None)
    monkeypatch.setenv("DEMO_MODE", "false")

    response = client.post("/api/v1/auth/demo-login")

    assert response.status_code == 404
    assert response.json()["detail"] == "Not found."


def test_demo_login_returns_token_when_demo_mode_enabled(monkeypatch):
    session_local = _build_sqlite_session()
    db = session_local()
    company = Company(name="Demo Company")
    db.add(company)
    db.flush()
    user = User(email="admin@resilytics.local", password_hash="demo-password-123", company_id=company.id, role="admin")
    db.add(user)
    db.commit()
    db.close()

    client = _build_client(auth_router, session_local)
    monkeypatch.setattr(auth_routes_module, "write_audit_event", lambda *args, **kwargs: None)
    monkeypatch.setenv("DEMO_MODE", "true")
    monkeypatch.setenv("DEMO_USER_EMAIL", "admin@resilytics.local")

    response = client.post("/api/v1/auth/demo-login")

    assert response.status_code == 200
    payload = response.json()
    assert payload["token_type"] == "bearer"
    assert payload["access_token"]


def test_onboarding_upload_preview_requires_admin(monkeypatch):
    session_local = _build_sqlite_session()
    app = FastAPI()
    app.include_router(onboarding_router, prefix="/api/v1")

    def override_get_db():
        db = session_local()
        try:
            yield db
        finally:
            db.close()

    def deny_admin():
        raise onboarding_routes_module.HTTPException(status_code=403, detail="Admin role required.")

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[onboarding_routes_module.require_admin] = deny_admin
    client = TestClient(app)

    response = client.post(
        "/api/v1/onboarding/upload-preview",
        files={"file": ("sales.csv", b"date,revenue\n2026-01-01,1200\n", "text/csv")},
    )

    assert response.status_code == 403
    assert response.json()["detail"] == "Admin role required."


def test_onboarding_upload_preview_returns_payload_for_admin(monkeypatch):
    session_local = _build_sqlite_session()
    app = FastAPI()
    app.include_router(onboarding_router, prefix="/api/v1")

    def override_get_db():
        db = session_local()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[onboarding_routes_module.require_admin] = lambda: SimpleNamespace(company_id=7, id=9)

    class StubUploadWorkflowService:
        def __init__(self, db):
            self.db = db

        @staticmethod
        def parse_mapping_override(_mapping_override_json):
            return {}

        def preview_upload(self, *, company_id, filename, raw_bytes, mapping_override):
            return {
                "company_id": company_id,
                "filename": filename,
                "raw_bytes_size": len(raw_bytes),
                "mapping_override": mapping_override,
            }

    monkeypatch.setattr(onboarding_routes_module, "UploadWorkflowService", StubUploadWorkflowService)
    client = TestClient(app)

    response = client.post(
        "/api/v1/onboarding/upload-preview",
        files={"file": ("sales.csv", b"date,revenue\n2026-01-01,1200\n", "text/csv")},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["company_id"] == 7
    assert payload["filename"] == "sales.csv"
    assert payload["raw_bytes_size"] > 0


def test_onboarding_upload_preview_serializes_blocked_dataset_without_transport_error():
    session_local = _build_full_sqlite_session()
    app = FastAPI()
    app.include_router(onboarding_router, prefix="/api/v1")

    def override_get_db():
        db = session_local()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[onboarding_routes_module.require_admin] = lambda: SimpleNamespace(company_id=1, id=1)
    client = TestClient(app)

    response = client.post(
        "/api/v1/onboarding/upload-preview",
        files={
            "file": (
                "finance.csv",
                b"Department,Account,Budget,Expense,Variance\nFinance,GL-1000,100000,84000,16000\n",
                "text/csv",
            )
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["dataset_semantics"]["detected_family"] == "finance"
    assert payload["dataset_semantics"]["supported_for_decisioning"] is False
    assert payload["validation"]["null_ratio_by_required_field"]["timestamp"] == 1.0


def test_monitoring_metrics_degrade_safely_when_database_metrics_fail(monkeypatch):
    class FailingSession:
        def query(self, *_args, **_kwargs):
            raise RuntimeError("database metrics unavailable")

        def close(self):
            return None

    monkeypatch.setattr(monitoring_module, "SessionLocal", lambda: FailingSession())
    monkeypatch.setattr(monitoring_module, "security_controls", SimpleNamespace(snapshot=lambda: {"mode": "test"}))
    monkeypatch.setattr(monitoring_module.EventStreamService, "status", staticmethod(lambda: {"enabled": False, "telemetry": {}}))
    monkeypatch.setattr(monitoring_module.AssistantMetricsService, "snapshot", staticmethod(lambda: {"requests": 0}))

    metrics = MonitoringService.metrics()

    assert metrics["database_metrics"]["ok"] is False
    assert "database metrics unavailable" in metrics["database_metrics"]["error"]
    assert metrics["queue"]["queued"] == 0
    assert metrics["streaming"]["status"]["enabled"] is False
