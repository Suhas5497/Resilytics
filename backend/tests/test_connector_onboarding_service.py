from __future__ import annotations

import json
from urllib.parse import parse_qs, urlparse

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import models  # noqa: F401
from app.database import Base
from app.models.company import Company
from app.models.fact_async_job import FactAsyncJob
from app.models.fact_connector_health import FactConnectorHealth
from app.models.fact_connector_registry import FactConnectorRegistry
from app.models.user import User
from app.services.ingestion.connector_error_contract import ConnectorOperationError
from app.services.ingestion.connector_ingestion_service import ConnectorIngestionService
from app.services.ingestion.connector_intelligence_service import ConnectorIntelligenceService


class _FakeSecretManager:
    def encrypt_json(self, payload):
        return json.dumps(payload)

    def decrypt_json(self, payload, default=None, allow_legacy=True):
        if not payload:
            return default or {}
        return json.loads(payload)


class _FakeOAuthResponse:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload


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


def test_connector_onboarding_status_returns_not_connected_for_empty_tenant(db_session):
    payload = ConnectorIntelligenceService(db_session).connector_onboarding_status(company_id=1)

    assert payload["lifecycle_state"] == "NOT_CONNECTED"
    assert payload["connector"] is None
    assert payload["activation_payload"] is None


def test_connector_onboarding_status_reports_syncing_job(db_session):
    registry = FactConnectorRegistry(
        company_id=1,
        connector_type="shopify",
        display_name="Shopify Store",
        status="syncing",
        config_json=json.dumps({"shop": "demo.myshopify.com"}),
        metadata_json=json.dumps({"auto_onboarded": True}),
    )
    db_session.add(registry)
    db_session.commit()
    db_session.refresh(registry)

    db_session.add(
        FactConnectorHealth(
            connector_registry_id=registry.id,
            company_id=1,
            connector_type="shopify",
            status="configured",
            details_json=json.dumps({"ingestion_job_id": "job-sync-1", "lifecycle_state": "SYNCING"}),
        )
    )
    db_session.add(
        FactAsyncJob(
            job_id="job-sync-1",
            company_id=1,
            job_type="connector_ingestion",
            status="running",
            queue_name="ingestion",
            request_json=json.dumps({"connector_type": "shopify"}),
        )
    )
    db_session.commit()

    payload = ConnectorIntelligenceService(db_session).connector_onboarding_status(company_id=1, connector_id=registry.id)

    assert payload["lifecycle_state"] == "SYNCING"
    assert payload["connector"]["id"] == registry.id
    assert payload["ingestion_job"]["job_id"] == "job-sync-1"
    assert payload["sync_progress"]["stages"][2]["status"] == "active"


def test_retry_onboard_reuses_existing_connector(db_session, monkeypatch: pytest.MonkeyPatch):
    registry = FactConnectorRegistry(
        company_id=1,
        connector_type="rows_inline",
        display_name="Inline Sales",
        status="failed",
        config_json=json.dumps(
            {
                "rows": [
                    {
                        "OrderDate": "2026-01-01",
                        "Product": "SKU-1",
                        "Quantity": 1,
                        "Revenue": 100,
                    }
                ]
            }
        ),
        metadata_json=json.dumps({"auto_onboarded": True}),
    )
    db_session.add(registry)
    db_session.commit()
    db_session.refresh(registry)

    def fake_submit(self, **kwargs):
        db_session.add(
            FactAsyncJob(
                job_id="job-retry-1",
                company_id=1,
                job_type="connector_ingestion",
                status="queued",
                queue_name="ingestion",
                request_json=json.dumps({"connector_type": kwargs.get("connector_type")}),
            )
        )
        db_session.commit()
        return {
            "job_id": "job-retry-1",
            "status": "queued",
            "queue_name": "ingestion",
            "urls": {
                "status": "/api/v2/jobs/job-retry-1",
                "result": "/api/v2/jobs/job-retry-1/result",
            },
        }

    monkeypatch.setattr(
        "app.services.ingestion.connector_intelligence_service.AsyncJobService.submit_connector_ingestion",
        fake_submit,
    )

    payload = ConnectorIntelligenceService(db_session).retry_onboard(company_id=1, connector_id=registry.id)

    assert payload["connector"]["id"] == registry.id
    assert payload["onboarding_status"] == "retrying"
    assert payload["connector_status"]["lifecycle_state"] in {"SYNCING", "RETRYING"}


def test_auto_onboard_failure_returns_structured_connector_error(db_session):
    service = ConnectorIntelligenceService(db_session)

    with pytest.raises(ConnectorOperationError) as exc_info:
        service.auto_onboard(
            company_id=1,
            connector_type="stripe",
            config={},
            display_name="Stripe Billing",
            source_name="stripe_source",
        )

    error = exc_info.value
    assert error.payload["error_code"] == "CONNECTOR_INVALID_CONFIGURATION"
    connector_status = error.payload["connector_status"]
    assert connector_status["lifecycle_state"] == "SYNC_FAILED"
    assert connector_status["source_health"]["error"]["code"] == "CONNECTOR_INVALID_CONFIGURATION"
    assert connector_status["source_health"]["trace_id"]


def test_connector_ingestion_transient_failure_marks_retrying(db_session, monkeypatch: pytest.MonkeyPatch):
    registry = FactConnectorRegistry(
        company_id=1,
        connector_type="stripe",
        display_name="Stripe Billing",
        status="syncing",
        config_json=json.dumps({"secret_key": "sk_test"}),
        metadata_json=json.dumps({"auto_onboarded": True}),
    )
    db_session.add(registry)
    db_session.commit()
    db_session.refresh(registry)

    monkeypatch.setattr(
        "app.services.ingestion.connector_ingestion_service.ConnectorIngestionService._fetch_from_connector",
        lambda self, **kwargs: (_ for _ in ()).throw(RuntimeError("rate limit reached")),
    )
    monkeypatch.setattr(
        "app.services.ingestion.connector_ingestion_service.ConnectorIngestionService._current_retry_context",
        staticmethod(lambda: ("job-retry-ctx", 2)),
    )

    service = ConnectorIngestionService(db_session)
    with pytest.raises(RuntimeError):
        service.run_ingestion(
            company_id=1,
            connector_type="stripe",
            config={"secret_key": "sk_test"},
            source_name="stripe_source",
            connector_registry_id=registry.id,
            refresh_warehouse=False,
        )

    status = ConnectorIntelligenceService(db_session).connector_onboarding_status(company_id=1, connector_id=registry.id)
    assert status["lifecycle_state"] == "RETRYING"
    assert status["source_health"]["error"]["code"] == "CONNECTOR_RATE_LIMITED"
    assert status["source_health"]["error"]["auto_retrying"] is True
    assert status["source_health"]["error"]["retries_remaining"] == 2


def test_connector_status_exposes_auth_lifecycle_and_sync_history(db_session):
    registry = FactConnectorRegistry(
        company_id=1,
        connector_type="salesforce",
        display_name="Salesforce CRM",
        status="active",
        config_json=json.dumps({"instance_url": "https://acme.my.salesforce.com"}),
        metadata_json=json.dumps(
            {
                "auto_onboarded": True,
                "auth": {
                    "mode": "oauth",
                    "label": "OAuth 2.0",
                    "supports_refresh": True,
                    "required_scopes": ["api"],
                    "granted_scopes": ["api"],
                    "missing_scopes": [],
                    "scope_status": "verified",
                    "connection_state": "connected",
                    "token_status": "active",
                    "token_expires_at": "2026-03-30T00:00:00+00:00",
                    "refresh_available": True,
                    "connected_at": "2026-03-24T00:00:00+00:00",
                    "last_refreshed_at": "2026-03-24T00:00:00+00:00",
                    "proof_summary": "OAuth 2.0 lifecycle is tracked.",
                    "reauth_required": False,
                    "next_action": "Sync can run with the current connector authorization.",
                },
            }
        ),
    )
    db_session.add(registry)
    db_session.commit()
    db_session.refresh(registry)

    db_session.add(
        FactAsyncJob(
            job_id="job-sync-history-1",
            company_id=1,
            job_type="connector_ingestion",
            status="completed",
            queue_name="ingestion",
            request_json=json.dumps(
                {
                    "connector_type": "salesforce",
                    "source_name": "Salesforce CRM",
                    "connector_registry_id": registry.id,
                }
            ),
        )
    )
    db_session.commit()

    payload = ConnectorIntelligenceService(db_session).connector_onboarding_status(company_id=1, connector_id=registry.id)

    assert payload["auth_status"]["mode"] == "oauth"
    assert payload["auth_status"]["scope_status"] == "verified"
    assert payload["auth_status"]["refresh_available"] is True
    assert payload["sync_history"][0]["job_id"] == "job-sync-history-1"
    assert payload["sync_history"][0]["source_name"] == "Salesforce CRM"


def test_complete_oauth_connection_persists_auth_metadata(db_session, monkeypatch: pytest.MonkeyPatch):
    registry = FactConnectorRegistry(
        company_id=1,
        connector_type="salesforce",
        display_name="Salesforce CRM",
        status="configured",
        config_json=json.dumps({"instance_url": "https://acme.my.salesforce.com"}),
        metadata_json=json.dumps({"auto_onboarded": True}),
    )
    db_session.add(registry)
    db_session.commit()
    db_session.refresh(registry)

    monkeypatch.setattr(
        "app.services.ingestion.connector_intelligence_service.SecretManager.from_env",
        staticmethod(lambda: _FakeSecretManager()),
    )
    monkeypatch.setattr(
        "app.services.ingestion.connector_ingestion_service.SecretManager.from_env",
        staticmethod(lambda: _FakeSecretManager()),
    )

    payload = ConnectorIntelligenceService(db_session).complete_oauth_connection(
        company_id=1,
        connector_id=registry.id,
        config={
            "access_token": "access-token",
            "refresh_token": "refresh-token",
            "scopes": ["api"],
            "expires_in_seconds": 3600,
        },
        oauth_profile={"account_label": "Acme CRM"},
    )

    assert payload["auth_status"]["connection_state"] == "connected"
    assert payload["auth_status"]["token_status"] == "active"
    assert payload["auth_status"]["refresh_available"] is True
    assert payload["connector_status"]["auth_status"]["scope_status"] == "verified"
    assert payload["connector_status"]["lifecycle_state"] == "VALIDATING"


def test_start_salesforce_oauth_persists_pkce_session(db_session, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("SALESFORCE_OAUTH_CLIENT_ID", "client-id")
    monkeypatch.setenv("SALESFORCE_OAUTH_CLIENT_SECRET", "client-secret")
    monkeypatch.setattr(
        "app.services.ingestion.connector_intelligence_service.SecretManager.from_env",
        staticmethod(lambda: _FakeSecretManager()),
    )
    monkeypatch.setattr(
        "app.services.ingestion.connector_ingestion_service.SecretManager.from_env",
        staticmethod(lambda: _FakeSecretManager()),
    )

    payload = ConnectorIntelligenceService(db_session).start_salesforce_oauth(
        company_id=1,
        callback_url="https://api.resilytics.local/api/v2/connectors/oauth/salesforce/callback",
        frontend_origin="https://app.resilytics.local",
        frontend_return_path="/dashboard/onboarding",
        display_name="Salesforce CRM",
        source_name="salesforce_source",
    )

    assert payload["authorization_url"].startswith("https://login.salesforce.com/services/oauth2/authorize")
    query = parse_qs(urlparse(payload["authorization_url"]).query)
    assert query["client_id"] == ["client-id"]
    assert query["code_challenge_method"] == ["S256"]
    assert payload["connector_status"]["auth_status"]["connection_state"] == "pending_authorization"

    registry = (
        db_session.query(FactConnectorRegistry)
        .filter(FactConnectorRegistry.company_id == 1, FactConnectorRegistry.id == payload["connector"]["id"])
        .first()
    )
    runtime_config = ConnectorIngestionService.runtime_config_from_registry_row(registry)
    assert runtime_config["oauth_session"]["provider"] == "salesforce"
    assert runtime_config["oauth_session"]["frontend_return_url"] == "https://app.resilytics.local/dashboard/onboarding"


def test_complete_salesforce_oauth_callback_exchanges_code_and_cleans_session(
    db_session,
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setenv("SALESFORCE_OAUTH_CLIENT_ID", "client-id")
    monkeypatch.setenv("SALESFORCE_OAUTH_CLIENT_SECRET", "client-secret")
    monkeypatch.setattr(
        "app.services.ingestion.connector_intelligence_service.SecretManager.from_env",
        staticmethod(lambda: _FakeSecretManager()),
    )
    monkeypatch.setattr(
        "app.services.ingestion.connector_ingestion_service.SecretManager.from_env",
        staticmethod(lambda: _FakeSecretManager()),
    )

    service = ConnectorIntelligenceService(db_session)
    start_payload = service.start_salesforce_oauth(
        company_id=1,
        callback_url="https://api.resilytics.local/api/v2/connectors/oauth/salesforce/callback",
        frontend_origin="https://app.resilytics.local",
        frontend_return_path="/dashboard/onboarding",
        display_name="Salesforce CRM",
        source_name="salesforce_source",
    )
    oauth_state = parse_qs(urlparse(start_payload["authorization_url"]).query)["state"][0]

    monkeypatch.setattr(
        "app.services.ingestion.connector_intelligence_service.requests.post",
        lambda *args, **kwargs: _FakeOAuthResponse(
            {
                "access_token": "access-token",
                "refresh_token": "refresh-token",
                "instance_url": "https://acme.my.salesforce.com",
                "token_type": "Bearer",
                "scope": "api refresh_token",
                "issued_at": "1711267200000",
                "id": "https://login.salesforce.com/id/00D/005",
            }
        ),
    )

    redirect_url = service.complete_salesforce_oauth_callback(
        state=oauth_state,
        code="authorization-code",
    )

    assert "connector_oauth=success" in redirect_url
    assert "connector_type=salesforce" in redirect_url

    status = service.connector_onboarding_status(company_id=1, connector_id=start_payload["connector"]["id"])
    assert status["auth_status"]["connection_state"] == "connected"
    assert status["auth_status"]["refresh_available"] is True
    assert status["lifecycle_state"] == "VALIDATING"

    registry = (
        db_session.query(FactConnectorRegistry)
        .filter(FactConnectorRegistry.company_id == 1, FactConnectorRegistry.id == start_payload["connector"]["id"])
        .first()
    )
    runtime_config = ConnectorIngestionService.runtime_config_from_registry_row(registry)
    assert runtime_config["access_token"] == "access-token"
    assert runtime_config["refresh_token"] == "refresh-token"
    assert runtime_config["instance_url"] == "https://acme.my.salesforce.com"
    assert "oauth_session" not in runtime_config


def test_start_hubspot_oauth_persists_connector_config(db_session, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("HUBSPOT_OAUTH_CLIENT_ID", "hubspot-client-id")
    monkeypatch.setenv("HUBSPOT_OAUTH_CLIENT_SECRET", "hubspot-client-secret")
    monkeypatch.setattr(
        "app.services.ingestion.connector_intelligence_service.SecretManager.from_env",
        staticmethod(lambda: _FakeSecretManager()),
    )
    monkeypatch.setattr(
        "app.services.ingestion.connector_ingestion_service.SecretManager.from_env",
        staticmethod(lambda: _FakeSecretManager()),
    )

    payload = ConnectorIntelligenceService(db_session).start_hubspot_oauth(
        company_id=1,
        callback_url="https://api.resilytics.local/api/v2/connectors/oauth/hubspot/callback",
        frontend_origin="https://app.resilytics.local",
        frontend_return_path="/dashboard/onboarding",
        display_name="HubSpot CRM",
        source_name="hubspot_source",
        config={"object_type": "deals"},
    )

    assert payload["authorization_url"].startswith("https://app.hubspot.com/oauth/authorize")
    query = parse_qs(urlparse(payload["authorization_url"]).query)
    assert query["client_id"] == ["hubspot-client-id"]
    assert query["scope"] == ["crm.objects.deals.read"]
    assert "code_challenge" not in query
    assert payload["connector_status"]["auth_status"]["connection_state"] == "pending_authorization"

    registry = (
        db_session.query(FactConnectorRegistry)
        .filter(FactConnectorRegistry.company_id == 1, FactConnectorRegistry.id == payload["connector"]["id"])
        .first()
    )
    runtime_config = ConnectorIngestionService.runtime_config_from_registry_row(registry)
    assert runtime_config["oauth_session"]["provider"] == "hubspot"
    assert runtime_config["object_type"] == "deals"


def test_complete_hubspot_oauth_callback_preserves_object_type(db_session, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("HUBSPOT_OAUTH_CLIENT_ID", "hubspot-client-id")
    monkeypatch.setenv("HUBSPOT_OAUTH_CLIENT_SECRET", "hubspot-client-secret")
    monkeypatch.setattr(
        "app.services.ingestion.connector_intelligence_service.SecretManager.from_env",
        staticmethod(lambda: _FakeSecretManager()),
    )
    monkeypatch.setattr(
        "app.services.ingestion.connector_ingestion_service.SecretManager.from_env",
        staticmethod(lambda: _FakeSecretManager()),
    )

    service = ConnectorIntelligenceService(db_session)
    start_payload = service.start_hubspot_oauth(
        company_id=1,
        callback_url="https://api.resilytics.local/api/v2/connectors/oauth/hubspot/callback",
        frontend_origin="https://app.resilytics.local",
        frontend_return_path="/dashboard/onboarding",
        display_name="HubSpot CRM",
        source_name="hubspot_source",
        config={"object_type": "deals"},
    )
    oauth_state = parse_qs(urlparse(start_payload["authorization_url"]).query)["state"][0]

    monkeypatch.setattr(
        "app.services.ingestion.connector_intelligence_service.requests.post",
        lambda *args, **kwargs: _FakeOAuthResponse(
            {
                "access_token": "hubspot-access-token",
                "refresh_token": "hubspot-refresh-token",
                "expires_in": 1800,
                "token_type": "bearer",
                "scope": "crm.objects.deals.read",
                "hub_id": 998877,
            }
        ),
    )

    redirect_url = service.complete_hubspot_oauth_callback(
        state=oauth_state,
        code="authorization-code",
    )

    assert "connector_oauth=success" in redirect_url
    assert "connector_type=hubspot" in redirect_url

    status = service.connector_onboarding_status(company_id=1, connector_id=start_payload["connector"]["id"])
    assert status["auth_status"]["connection_state"] == "connected"
    assert status["auth_status"]["refresh_available"] is True

    registry = (
        db_session.query(FactConnectorRegistry)
        .filter(FactConnectorRegistry.company_id == 1, FactConnectorRegistry.id == start_payload["connector"]["id"])
        .first()
    )
    runtime_config = ConnectorIngestionService.runtime_config_from_registry_row(registry)
    assert runtime_config["access_token"] == "hubspot-access-token"
    assert runtime_config["object_type"] == "deals"
    assert "oauth_session" not in runtime_config


def test_complete_quickbooks_oauth_callback_persists_realm_id(db_session, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("QUICKBOOKS_OAUTH_CLIENT_ID", "quickbooks-client-id")
    monkeypatch.setenv("QUICKBOOKS_OAUTH_CLIENT_SECRET", "quickbooks-client-secret")
    monkeypatch.setattr(
        "app.services.ingestion.connector_intelligence_service.SecretManager.from_env",
        staticmethod(lambda: _FakeSecretManager()),
    )
    monkeypatch.setattr(
        "app.services.ingestion.connector_ingestion_service.SecretManager.from_env",
        staticmethod(lambda: _FakeSecretManager()),
    )

    service = ConnectorIntelligenceService(db_session)
    start_payload = service.start_quickbooks_oauth(
        company_id=1,
        callback_url="https://api.resilytics.local/api/v2/connectors/oauth/quickbooks/callback",
        frontend_origin="https://app.resilytics.local",
        frontend_return_path="/dashboard/onboarding",
        display_name="QuickBooks Online",
        source_name="quickbooks_source",
    )
    oauth_state = parse_qs(urlparse(start_payload["authorization_url"]).query)["state"][0]
    request_capture = {}

    def _fake_quickbooks_token(*args, **kwargs):
        request_capture["headers"] = kwargs.get("headers") or {}
        return _FakeOAuthResponse(
            {
                "access_token": "quickbooks-access-token",
                "refresh_token": "quickbooks-refresh-token",
                "expires_in": 3600,
                "x_refresh_token_expires_in": 8726400,
                "token_type": "bearer",
            }
        )

    monkeypatch.setattr(
        "app.services.ingestion.connector_intelligence_service.requests.post",
        _fake_quickbooks_token,
    )

    redirect_url = service.complete_quickbooks_oauth_callback(
        state=oauth_state,
        code="authorization-code",
        realm_id="1234567890",
    )

    assert "connector_oauth=success" in redirect_url
    assert "connector_type=quickbooks" in redirect_url
    assert request_capture["headers"]["Authorization"].startswith("Basic ")

    status = service.connector_onboarding_status(company_id=1, connector_id=start_payload["connector"]["id"])
    assert status["auth_status"]["connection_state"] == "connected"
    assert status["auth_status"]["refresh_available"] is True

    registry = (
        db_session.query(FactConnectorRegistry)
        .filter(FactConnectorRegistry.company_id == 1, FactConnectorRegistry.id == start_payload["connector"]["id"])
        .first()
    )
    runtime_config = ConnectorIngestionService.runtime_config_from_registry_row(registry)
    assert runtime_config["access_token"] == "quickbooks-access-token"
    assert runtime_config["realm_id"] == "1234567890"
    assert "oauth_session" not in runtime_config
