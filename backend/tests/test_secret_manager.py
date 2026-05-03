import json

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.migrations.runner import _run_secret_storage_migration
from app.models.company import Company
from app.models.fact_connector_registry import FactConnectorRegistry
from app.services.ingestion.connector_ingestion_service import ConnectorIngestionService
from app.services.ingestion.connector_intelligence_service import ConnectorIntelligenceService
from app.services.platform import secret_manager as secret_manager_module
from app.services.platform.secret_manager import ENCRYPTED_PREFIX, SecretManager


def _reset_secret_caches() -> None:
    SecretManager.reset_cache()
    secret_manager_module._LegacySecretManager.reset_cache()


def _session_factory():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    return sessionmaker(bind=engine, autocommit=False, autoflush=False)


def test_secret_manager_encrypts_and_decrypts_json(monkeypatch):
    monkeypatch.setenv("SECRET_ENCRYPTION_KEY", "test-secret-key-for-encryption-123456789")
    monkeypatch.delenv("APP_ENCRYPTION_KEY", raising=False)
    _reset_secret_caches()

    manager = SecretManager.from_env()
    encrypted = manager.encrypt_json({"access_token": "tok_123", "nested": {"password": "pw"}})

    assert encrypted.startswith(ENCRYPTED_PREFIX)
    assert manager.decrypt_json(encrypted, default={}, allow_legacy=True) == {
        "access_token": "tok_123",
        "nested": {"password": "pw"},
    }


def test_secret_manager_fails_closed_when_env_missing(monkeypatch):
    monkeypatch.delenv("SECRET_ENCRYPTION_KEY", raising=False)
    monkeypatch.delenv("APP_ENCRYPTION_KEY", raising=False)
    _reset_secret_caches()

    with pytest.raises(RuntimeError, match="SECRET_ENCRYPTION_KEY"):
        SecretManager.from_env()


def test_connector_registration_encrypts_credentials_and_keeps_sanitized_config(monkeypatch):
    monkeypatch.setenv("SECRET_ENCRYPTION_KEY", "connector-secret-key-12345678901234567890")
    monkeypatch.delenv("APP_ENCRYPTION_KEY", raising=False)
    _reset_secret_caches()

    SessionLocal = _session_factory()
    db = SessionLocal()
    try:
        company = Company(name="Acme")
        db.add(company)
        db.commit()
        db.refresh(company)

        service = ConnectorIntelligenceService(db)
        config = {
            "connection_uri": "postgresql://db_user:db_pass@example.com:5432/resilytics",
            "query": "select * from orders",
            "shop": "acme.myshopify.com",
            "access_token": "shopify-token",
            "headers": {
                "Authorization": "Bearer rest-token",
                "Accept": "application/json",
            },
            "limit": 100,
        }

        payload = service.register_connector(
            company_id=company.id,
            connector_type="shopify",
            display_name="Acme Shopify",
            config=config,
            metadata={"label": "primary"},
        )

        row = db.query(FactConnectorRegistry).filter(FactConnectorRegistry.company_id == company.id).first()
        assert row is not None
        stored_config = json.loads(row.config_json or "{}")

        assert "connection_uri" not in stored_config
        assert "access_token" not in stored_config
        assert "Authorization" not in json.dumps(stored_config)
        assert stored_config["shop"] == "acme.myshopify.com"
        assert stored_config["query"] == "select * from orders"
        assert payload["has_encrypted_credentials"] is True

        runtime_config = ConnectorIngestionService.runtime_config_from_registry_row(row)
        assert runtime_config["connection_uri"] == config["connection_uri"]
        assert runtime_config["access_token"] == config["access_token"]
        assert runtime_config["headers"]["Authorization"] == config["headers"]["Authorization"]
        assert runtime_config["headers"]["Accept"] == "application/json"
    finally:
        db.close()


def test_connector_listing_redacts_secret_material(monkeypatch):
    monkeypatch.setenv("SECRET_ENCRYPTION_KEY", "connector-secret-key-12345678901234567890")
    monkeypatch.delenv("APP_ENCRYPTION_KEY", raising=False)
    _reset_secret_caches()

    SessionLocal = _session_factory()
    db = SessionLocal()
    try:
        company = Company(name="Bluebird")
        db.add(company)
        db.commit()
        db.refresh(company)

        service = ConnectorIntelligenceService(db)
        service.register_connector(
            company_id=company.id,
            connector_type="postgresql",
            display_name="Warehouse Source",
            config={
                "connection_uri": "postgresql://warehouse_user:warehouse_pw@internal-db:5432/app",
                "query": "select 1",
            },
        )

        listing = service.connectors(company_id=company.id)
        serialized = json.dumps(listing)

        assert "connection_uri" not in serialized
        assert "warehouse_pw" not in serialized
        assert '"encrypted_credentials":' not in serialized
        assert listing["items"][0]["has_encrypted_credentials"] is True
    finally:
        db.close()


def test_secret_storage_migration_backfills_plaintext_rows(monkeypatch):
    monkeypatch.setenv("SECRET_ENCRYPTION_KEY", "migration-secret-key-123456789012345678901")
    monkeypatch.delenv("APP_ENCRYPTION_KEY", raising=False)
    _reset_secret_caches()

    engine = create_engine("sqlite+pysqlite:///:memory:")
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE companies (
                    id INTEGER PRIMARY KEY,
                    name VARCHAR NOT NULL,
                    shopify_store_url VARCHAR,
                    shopify_access_token TEXT,
                    shopify_credentials_encrypted TEXT
                )
                """
            )
        )
        conn.execute(
            text(
                """
                CREATE TABLE fact_connector_registry (
                    id INTEGER PRIMARY KEY,
                    company_id INTEGER NOT NULL,
                    connector_type VARCHAR(40) NOT NULL,
                    display_name VARCHAR(120) NOT NULL,
                    status VARCHAR(20) NOT NULL DEFAULT 'active',
                    config_json TEXT,
                    encrypted_credentials TEXT,
                    metadata_json TEXT,
                    last_tested_at TEXT,
                    created_at TEXT,
                    updated_at TEXT
                )
                """
            )
        )

        conn.execute(
            text(
                """
                INSERT INTO companies (id, name, shopify_store_url, shopify_access_token)
                VALUES (1, 'Acme', 'acme.myshopify.com', 'plain-shopify-token')
                """
            )
        )
        conn.execute(
            text(
                """
                INSERT INTO fact_connector_registry (
                    id, company_id, connector_type, display_name, config_json
                ) VALUES (
                    1,
                    1,
                    'postgresql',
                    'Primary Warehouse',
                    :config_json
                )
                """
            ),
            {
                "config_json": json.dumps(
                    {
                        "connection_uri": "postgresql://db_user:db_pass@warehouse.internal:5432/resilytics",
                        "query": "select * from sales",
                        "limit": 200,
                    }
                )
            },
        )

        _run_secret_storage_migration(conn)

        company_row = conn.execute(
            text(
                """
                SELECT shopify_access_token, shopify_credentials_encrypted
                FROM companies
                WHERE id = 1
                """
            )
        ).mappings().one()
        connector_row = conn.execute(
            text(
                """
                SELECT config_json, encrypted_credentials
                FROM fact_connector_registry
                WHERE id = 1
                """
            )
        ).mappings().one()

    manager = SecretManager.from_env()
    migrated_company_credentials = manager.decrypt_json(
        company_row["shopify_credentials_encrypted"],
        default={},
        allow_legacy=True,
    )
    migrated_connector_credentials = manager.decrypt_json(
        connector_row["encrypted_credentials"],
        default={},
        allow_legacy=True,
    )
    sanitized_connector_config = json.loads(connector_row["config_json"] or "{}")

    assert company_row["shopify_access_token"] is None
    assert migrated_company_credentials == {"access_token": "plain-shopify-token"}
    assert "connection_uri" not in sanitized_connector_config
    assert sanitized_connector_config["query"] == "select * from sales"
    assert migrated_connector_credentials["connection_uri"] == (
        "postgresql://db_user:db_pass@warehouse.internal:5432/resilytics"
    )
