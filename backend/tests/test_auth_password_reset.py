from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import models  # noqa: F401
from app.api.v1 import auth_routes as auth_routes_module
from app.api.v1.auth_routes import router as auth_router
from app.auth import hash_password
from app.database import Base, get_db
from app.models.company import Company
from app.models.user import User


def _build_client(monkeypatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    session_local = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    db = session_local()
    company_a = Company(name="Company A")
    company_b = Company(name="Company B")
    db.add_all([company_a, company_b])
    db.flush()

    admin = User(email="admin@a.com", password_hash=hash_password("OldPass123"), company_id=company_a.id, role="admin")
    teammate = User(email="teammate@a.com", password_hash=hash_password("OldPass123"), company_id=company_a.id, role="analyst")
    outsider = User(email="outsider@b.com", password_hash=hash_password("OldPass123"), company_id=company_b.id, role="admin")
    db.add_all([admin, teammate, outsider])
    db.commit()
    for u in (admin, teammate, outsider):
        db.refresh(u)
    ids = {"admin": admin.id, "teammate": teammate.id, "outsider": outsider.id}
    db.close()

    app = FastAPI()
    app.include_router(auth_router, prefix="/api/v1")

    def override_get_db():
        session = session_local()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_get_db
    monkeypatch.setattr(auth_routes_module, "write_audit_event", lambda *args, **kwargs: None)

    client = TestClient(app)
    return client, ids


def _login(client: TestClient, email: str, password: str) -> str:
    response = client.post("/api/v1/auth/login-json", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    return response.json()["access_token"]


def test_change_password_succeeds_with_correct_current_password(monkeypatch):
    client, ids = _build_client(monkeypatch)
    token = _login(client, "admin@a.com", "OldPass123")

    response = client.post(
        "/api/v1/auth/change-password",
        json={"current_password": "OldPass123", "new_password": "NewPass456"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 200, response.text

    # Old password no longer works; new one does.
    assert client.post("/api/v1/auth/login-json", json={"email": "admin@a.com", "password": "OldPass123"}).status_code == 401
    assert client.post("/api/v1/auth/login-json", json={"email": "admin@a.com", "password": "NewPass456"}).status_code == 200


def test_change_password_rejects_wrong_current_password(monkeypatch):
    client, ids = _build_client(monkeypatch)
    token = _login(client, "admin@a.com", "OldPass123")

    response = client.post(
        "/api/v1/auth/change-password",
        json={"current_password": "WrongPass1", "new_password": "NewPass456"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 401
    assert client.post("/api/v1/auth/login-json", json={"email": "admin@a.com", "password": "OldPass123"}).status_code == 200


def test_change_password_rejects_weak_new_password(monkeypatch):
    client, ids = _build_client(monkeypatch)
    token = _login(client, "admin@a.com", "OldPass123")

    response = client.post(
        "/api/v1/auth/change-password",
        json={"current_password": "OldPass123", "new_password": "weakpass"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 422


def test_admin_reset_password_succeeds_for_same_company_teammate(monkeypatch):
    client, ids = _build_client(monkeypatch)
    token = _login(client, "admin@a.com", "OldPass123")

    response = client.post(
        "/api/v1/auth/admin/reset-password",
        json={"user_id": ids["teammate"], "new_password": "ResetPass789"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 200, response.text
    assert client.post("/api/v1/auth/login-json", json={"email": "teammate@a.com", "password": "ResetPass789"}).status_code == 200


def test_admin_reset_password_blocks_cross_company_target(monkeypatch):
    client, ids = _build_client(monkeypatch)
    token = _login(client, "admin@a.com", "OldPass123")

    response = client.post(
        "/api/v1/auth/admin/reset-password",
        json={"user_id": ids["outsider"], "new_password": "ResetPass789"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 404
    assert client.post("/api/v1/auth/login-json", json={"email": "outsider@b.com", "password": "OldPass123"}).status_code == 200


def test_admin_reset_password_requires_admin_role(monkeypatch):
    client, ids = _build_client(monkeypatch)
    token = _login(client, "teammate@a.com", "OldPass123")

    response = client.post(
        "/api/v1/auth/admin/reset-password",
        json={"user_id": ids["admin"], "new_password": "ResetPass789"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 403
