from __future__ import annotations

import base64
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
import secrets
from typing import Any, Dict, List
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

import requests
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.dim_customer import DimCustomer
from app.models.dim_product import DimProduct
from app.models.dim_region import DimRegion
from app.models.dim_time import DimTime
from app.models.fact_async_job import FactAsyncJob
from app.models.fact_connector_health import FactConnectorHealth
from app.models.fact_connector_registry import FactConnectorRegistry
from app.models.fact_sales import FactSales
from app.services.feature_store.auto_schema_detection_service import AutoSchemaDetectionService
from app.services.feature_store.semantic_mapping_service import SemanticMappingService
from app.services.onboarding.workspace_onboarding_service import WorkspaceOnboardingService
from app.services.async_job_service import AsyncJobService
from app.services.ingestion.connector_error_contract import (
    ConnectorOperationError,
    build_trace_id,
    classify_connector_error,
    serialize_connector_error,
)
from app.services.ingestion.connector_ingestion_service import ConnectorIngestionService
from app.services.ingestion.connector_secrets import partition_connector_config, redact_secret_payload
from app.services.ingestion.connector_templates import CONNECTOR_SCHEMA_TEMPLATES
from app.services.platform.secret_manager import SecretManager, redact_secret_text


def _safe_json_loads(payload: Any, default: Any) -> Any:
    if payload is None:
        return default
    if isinstance(payload, (dict, list)):
        return payload
    if not isinstance(payload, str):
        return default
    try:
        return json.loads(payload)
    except json.JSONDecodeError:
        return default


class ConnectorIntelligenceService:
    """
    Connector onboarding orchestration:
    register -> detect schema -> auto-map -> validate -> health state update.
    """

    MODEL_VERSION = "CONNECTOR_INTELLIGENCE_v1"
    ONBOARDING_TIME_TARGET_MINUTES = 5
    TOKEN_EXPIRY_WARNING_MINUTES = 15
    OAUTH_SESSION_TTL_MINUTES = 15
    _INTERNAL_RUNTIME_CONFIG_KEYS = {"oauth_session"}
    _OAUTH_PROVIDERS: Dict[str, Dict[str, Any]] = {
        "salesforce": {
            "connector_type": "salesforce",
            "display_name": "Salesforce CRM",
            "state_prefix": "sf",
            "authorize_base_env": "SALESFORCE_OAUTH_BASE_URL",
            "authorize_base_default": "https://login.salesforce.com",
            "token_base_env": "SALESFORCE_OAUTH_BASE_URL",
            "token_base_default": "https://login.salesforce.com",
            "client_id_env": "SALESFORCE_OAUTH_CLIENT_ID",
            "client_secret_env": "SALESFORCE_OAUTH_CLIENT_SECRET",
            "authorize_path": "/services/oauth2/authorize",
            "token_path": "/services/oauth2/token",
            "extra_scopes": ["refresh_token"],
            "use_pkce": True,
            "token_auth_mode": "body",
            "auth_query": {"prompt": "consent"},
        },
        "hubspot": {
            "connector_type": "hubspot",
            "display_name": "HubSpot CRM",
            "state_prefix": "hs",
            "authorize_base_env": "HUBSPOT_OAUTH_AUTHORIZE_BASE_URL",
            "authorize_base_default": "https://app.hubspot.com",
            "token_base_env": "HUBSPOT_OAUTH_TOKEN_BASE_URL",
            "token_base_default": "https://api.hubspot.com",
            "client_id_env": "HUBSPOT_OAUTH_CLIENT_ID",
            "client_secret_env": "HUBSPOT_OAUTH_CLIENT_SECRET",
            "authorize_path": "/oauth/authorize",
            "token_path": "/oauth/v1/token",
            "extra_scopes": [],
            "use_pkce": False,
            "token_auth_mode": "body",
            "auth_query": {},
        },
        "quickbooks": {
            "connector_type": "quickbooks",
            "display_name": "QuickBooks Online",
            "state_prefix": "qb",
            "authorize_base_env": "QUICKBOOKS_OAUTH_AUTHORIZE_BASE_URL",
            "authorize_base_default": "https://appcenter.intuit.com",
            "token_base_env": "QUICKBOOKS_OAUTH_TOKEN_BASE_URL",
            "token_base_default": "https://oauth.platform.intuit.com",
            "client_id_env": "QUICKBOOKS_OAUTH_CLIENT_ID",
            "client_secret_env": "QUICKBOOKS_OAUTH_CLIENT_SECRET",
            "authorize_path": "/connect/oauth2",
            "token_path": "/oauth2/v1/tokens/bearer",
            "extra_scopes": [],
            "use_pkce": False,
            "token_auth_mode": "basic",
            "auth_query": {},
        },
    }

    def __init__(self, db: Session):
        self.db = db
        self.connector_service = ConnectorIngestionService(db)
        self.mapping_service = SemanticMappingService(db)
        self.detector = AutoSchemaDetectionService()

    def _registry_row(self, *, company_id: int, connector_id: int) -> FactConnectorRegistry | None:
        return (
            self.db.query(FactConnectorRegistry)
            .filter(
                FactConnectorRegistry.company_id == company_id,
                FactConnectorRegistry.id == connector_id,
            )
            .first()
        )

    def _set_registry_status(self, row: FactConnectorRegistry, status: str) -> FactConnectorRegistry:
        row.status = (status or row.status or "active").strip()[:20]
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)
        return row

    def _resolve_onboarding_row(self, *, company_id: int, connector_id: int | None = None) -> FactConnectorRegistry | None:
        if connector_id is not None:
            return self._registry_row(company_id=company_id, connector_id=int(connector_id))

        rows = (
            self.db.query(FactConnectorRegistry)
            .filter(FactConnectorRegistry.company_id == company_id)
            .order_by(FactConnectorRegistry.updated_at.desc(), FactConnectorRegistry.created_at.desc())
            .all()
        )
        for row in rows:
            metadata = _safe_json_loads(row.metadata_json, {})
            if metadata.get("auto_onboarded"):
                return row
        return rows[0] if rows else None

    @staticmethod
    def _metadata_payload(row: FactConnectorRegistry | None) -> Dict[str, Any]:
        return _safe_json_loads((row.metadata_json if row is not None else None), {}) or {}

    @staticmethod
    def _parse_datetime(value: Any) -> datetime | None:
        if value in (None, "", 0):
            return None
        if isinstance(value, datetime):
            return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError:
            return None
        return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=timezone.utc)

    @staticmethod
    def _scope_list(value: Any) -> List[str]:
        if isinstance(value, list):
            return sorted({str(item).strip() for item in value if str(item).strip()})
        if isinstance(value, str):
            raw = value.replace("\n", ",").replace(";", ",")
            return sorted({part.strip() for part in raw.split(",") if part.strip()})
        return []

    @staticmethod
    def _normalize_runtime_config(
        config: Dict[str, Any] | None,
        *,
        keep_internal: bool,
    ) -> Dict[str, Any]:
        normalized = dict(config or {})
        if keep_internal:
            return normalized
        return {
            key: value
            for key, value in normalized.items()
            if key not in ConnectorIntelligenceService._INTERNAL_RUNTIME_CONFIG_KEYS
        }

    def _persist_runtime_config(
        self,
        *,
        row: FactConnectorRegistry,
        config: Dict[str, Any],
        keep_internal: bool = False,
    ) -> FactConnectorRegistry:
        normalized_config = self._normalize_runtime_config(config, keep_internal=keep_internal)
        sanitized_config, secret_config = partition_connector_config(normalized_config)
        row.config_json = json.dumps(sanitized_config or {}, sort_keys=True)
        row.encrypted_credentials = (
            SecretManager.from_env().encrypt_json(secret_config)
            if secret_config not in (None, {}, [])
            else None
        )
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)
        return row

    @staticmethod
    def _pkce_pair() -> tuple[str, str]:
        verifier = secrets.token_urlsafe(72)
        digest = hashlib.sha256(verifier.encode("utf-8")).digest()
        challenge = base64.urlsafe_b64encode(digest).decode("utf-8").rstrip("=")
        return verifier, challenge

    @staticmethod
    def _append_query_params(url: str, params: Dict[str, Any]) -> str:
        parsed = urlparse(url)
        query = dict(parse_qsl(parsed.query, keep_blank_values=True))
        for key, value in params.items():
            if value in (None, ""):
                continue
            query[str(key)] = str(value)
        return urlunparse(parsed._replace(query=urlencode(query)))

    @staticmethod
    def _build_frontend_return_url(*, frontend_origin: str | None, return_path: str | None) -> str:
        origin = str(frontend_origin or os.getenv("APP_FRONTEND_BASE_URL") or "http://127.0.0.1:5174").strip()
        path = str(return_path or "/dashboard/onboarding").strip() or "/dashboard/onboarding"
        origin_parsed = urlparse(origin)
        if origin_parsed.scheme not in {"http", "https"} or not origin_parsed.netloc:
            raise ValueError("Frontend origin must be an absolute http(s) URL.")
        if not path.startswith("/"):
            raise ValueError("frontend return path must start with '/'.")
        return urlunparse(
            (
                origin_parsed.scheme,
                origin_parsed.netloc,
                path,
                "",
                "",
                "",
            )
        )

    @classmethod
    def _oauth_provider_settings(cls, provider: str) -> Dict[str, Any]:
        normalized = str(provider or "").strip().lower()
        settings = cls._OAUTH_PROVIDERS.get(normalized)
        if not settings:
            raise ValueError(f"OAuth is not supported for connector '{provider}'.")
        return dict(settings)

    @classmethod
    def _oauth_base_url(cls, provider: str, kind: str, value: str | None = None) -> str:
        settings = cls._oauth_provider_settings(provider)
        env_key = settings[f"{kind}_base_env"]
        default_value = settings[f"{kind}_base_default"]
        base_url = str(value or os.getenv(env_key) or default_value).strip()
        parsed = urlparse(base_url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            provider_label = settings["display_name"]
            raise ValueError(f"{provider_label} OAuth {kind} URL must be an absolute http(s) URL.")
        return urlunparse((parsed.scheme, parsed.netloc, "", "", "", "")).rstrip("/")

    @classmethod
    def _oauth_client_settings(cls, provider: str) -> Dict[str, str]:
        settings = cls._oauth_provider_settings(provider)
        client_id = str(os.getenv(settings["client_id_env"]) or "").strip()
        client_secret = str(os.getenv(settings["client_secret_env"]) or "").strip()
        if not client_id or not client_secret:
            provider_label = settings["display_name"]
            raise RuntimeError(
                f"{provider_label} OAuth is not configured. Set {settings['client_id_env']} and {settings['client_secret_env']}."
            )
        return {
            "client_id": client_id,
            "client_secret": client_secret,
        }

    @classmethod
    def _oauth_requested_scopes(cls, provider: str) -> List[str]:
        settings = cls._oauth_provider_settings(provider)
        template_scopes = cls._auth_template(settings["connector_type"]).get("required_scopes") or []
        return cls._scope_list([*(template_scopes or []), *(settings.get("extra_scopes") or [])])

    def _source_name_for_row(self, row: FactConnectorRegistry) -> str:
        metadata = self._metadata_payload(row)
        source_name = str(metadata.get("source_name") or "").strip()
        return source_name or row.display_name or f"{row.connector_type}_source"

    @staticmethod
    def _connector_template(connector_type: str) -> Dict[str, Any]:
        return dict(CONNECTOR_SCHEMA_TEMPLATES.get((connector_type or "").strip().lower(), {}) or {})

    @classmethod
    def _auth_template(cls, connector_type: str) -> Dict[str, Any]:
        template = cls._connector_template(connector_type)
        auth = template.get("auth") if isinstance(template.get("auth"), dict) else {}
        mode = str(auth.get("mode") or "manual").strip().lower() or "manual"
        return {
            "mode": mode,
            "label": str(auth.get("label") or mode.replace("_", " ").title()),
            "supports_refresh": bool(auth.get("supports_refresh")),
            "required_scopes": cls._scope_list(auth.get("required_scopes")),
            "long_lived_token": bool(auth.get("long_lived_token")),
        }

    def _build_auth_metadata(
        self,
        *,
        connector_type: str,
        config: Dict[str, Any],
        existing_auth: Dict[str, Any] | None = None,
    ) -> Dict[str, Any]:
        now = datetime.now(timezone.utc)
        template = self._auth_template(connector_type)
        existing = dict(existing_auth or {})
        granted_scopes = self._scope_list(
            config.get("scopes")
            or config.get("granted_scopes")
            or existing.get("granted_scopes")
            or existing.get("scopes")
        )
        required_scopes = self._scope_list(template.get("required_scopes"))
        explicit_expires_at = (
            config.get("token_expires_at")
            or config.get("expires_at")
            or existing.get("token_expires_at")
        )
        token_expires_at = self._parse_datetime(explicit_expires_at)
        if token_expires_at is None:
            expires_in = config.get("expires_in_seconds") or config.get("expires_in")
            try:
                expires_in_seconds = int(expires_in) if expires_in not in (None, "") else 0
            except (TypeError, ValueError):
                expires_in_seconds = 0
            if expires_in_seconds > 0:
                token_expires_at = now + timedelta(seconds=expires_in_seconds)

        has_secret = any(
            bool(str(config.get(key) or "").strip())
            for key in ("access_token", "secret_key", "connection_uri")
        )
        refresh_available = bool(
            str(config.get("refresh_token") or "").strip()
            or existing.get("refresh_available")
            or template.get("supports_refresh")
        )
        if has_secret:
            connection_state = "connected"
        elif template["mode"] == "none":
            connection_state = "not_required"
        elif existing.get("connection_state") in {"connected", "connected_expired", "expiring_soon"}:
            connection_state = str(existing.get("connection_state"))
        else:
            connection_state = "pending_authorization"

        if token_expires_at is not None:
            if token_expires_at <= now:
                token_status = "expired"
                connection_state = "connected_expired" if has_secret or existing.get("connected_at") else "pending_authorization"
            elif token_expires_at <= (now + timedelta(minutes=self.TOKEN_EXPIRY_WARNING_MINUTES)):
                token_status = "expiring_soon"
                connection_state = "expiring_soon"
            else:
                token_status = "active"
        elif template.get("long_lived_token") and connection_state in {"connected", "not_required"}:
            token_status = "long_lived"
        elif connection_state == "pending_authorization":
            token_status = "pending"
        else:
            token_status = "active"

        missing_scopes = [scope for scope in required_scopes if scope not in granted_scopes]
        scope_status = "verified" if not missing_scopes else "missing_scopes"
        connected_at = existing.get("connected_at") or (now.isoformat() if has_secret else None)
        next_action = "Sync can run with the current connector authorization."
        if connection_state == "pending_authorization":
            next_action = "Complete connector authorization before the first sync."
        elif token_status == "expired":
            next_action = "Refresh or re-authorize the connector before the next sync."
        elif token_status == "expiring_soon":
            next_action = "Refresh the connector token soon to avoid sync interruption."
        elif missing_scopes:
            next_action = f"Re-authorize the connector with scopes: {', '.join(missing_scopes)}."

        proof_summary = (
            f"{template['label']} lifecycle is tracked with token status {token_status.replace('_', ' ')}"
            + (f" and {len(granted_scopes)} granted scopes." if granted_scopes else ".")
        )

        return {
            "mode": template["mode"],
            "label": template["label"],
            "supports_refresh": bool(template.get("supports_refresh")),
            "required_scopes": required_scopes,
            "granted_scopes": granted_scopes,
            "missing_scopes": missing_scopes,
            "scope_status": scope_status,
            "connection_state": connection_state,
            "token_status": token_status,
            "token_expires_at": token_expires_at.isoformat() if token_expires_at is not None else None,
            "refresh_available": refresh_available,
            "connected_at": connected_at,
            "last_refreshed_at": existing.get("last_refreshed_at") or (now.isoformat() if refresh_available and has_secret else None),
            "proof_summary": proof_summary,
            "reauth_required": bool(connection_state == "pending_authorization" or token_status == "expired" or missing_scopes),
            "next_action": next_action,
        }

    def _apply_auth_metadata(
        self,
        *,
        row: FactConnectorRegistry,
        config: Dict[str, Any],
        extra_metadata: Dict[str, Any] | None = None,
    ) -> Dict[str, Any]:
        metadata = self._metadata_payload(row)
        auth_metadata = self._build_auth_metadata(
            connector_type=row.connector_type,
            config=config,
            existing_auth=metadata.get("auth") if isinstance(metadata.get("auth"), dict) else None,
        )
        metadata["auth"] = auth_metadata
        if extra_metadata:
            metadata.update(redact_secret_payload(extra_metadata))
        row.metadata_json = json.dumps(redact_secret_payload(metadata), sort_keys=True)
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)
        return auth_metadata

    def _sync_history(self, *, company_id: int, connector_id: int, limit: int = 8) -> List[Dict[str, Any]]:
        job_service = AsyncJobService(self.db)
        rows = (
            self.db.query(FactAsyncJob)
            .filter(
                FactAsyncJob.company_id == company_id,
                FactAsyncJob.job_type == "connector_ingestion",
            )
            .order_by(FactAsyncJob.created_at.desc())
            .all()
        )
        history: List[Dict[str, Any]] = []
        for row in rows:
            request_payload = _safe_json_loads(row.request_json, {})
            if int(request_payload.get("connector_registry_id") or 0) != int(connector_id):
                continue
            result_ref = _safe_json_loads(row.result_ref, {})
            resolved_result = job_service._build_ingestion_result(company_id=company_id, result_ref=result_ref)
            history.append(
                {
                    "job_id": row.job_id,
                    "status": row.status,
                    "attempts": int(row.attempts or 0),
                    "source_name": request_payload.get("source_name"),
                    "connector_type": request_payload.get("connector_type"),
                    "rows_received": (resolved_result or {}).get("rows_input"),
                    "rows_inserted": (resolved_result or {}).get("rows_inserted"),
                    "rows_skipped": (resolved_result or {}).get("rows_skipped"),
                    "created_at": row.created_at.isoformat() if row.created_at else None,
                    "started_at": row.started_at.isoformat() if row.started_at else None,
                    "completed_at": row.completed_at.isoformat() if row.completed_at else None,
                    "error_message": row.error_message,
                }
            )
            if len(history) >= limit:
                break
        return history

    def _job_row(self, *, company_id: int, job_id: str | None) -> FactAsyncJob | None:
        if not job_id:
            return None
        return (
            self.db.query(FactAsyncJob)
            .filter(
                FactAsyncJob.company_id == company_id,
                FactAsyncJob.job_id == str(job_id),
            )
            .first()
        )

    def _build_entity_counts(self, *, company_id: int) -> Dict[str, int]:
        return {
            "products": int(
                self.db.query(func.count(DimProduct.id))
                .filter(DimProduct.company_id == company_id)
                .scalar()
                or 0
            ),
            "customers": int(
                self.db.query(func.count(DimCustomer.id))
                .filter(DimCustomer.company_id == company_id)
                .scalar()
                or 0
            ),
            "regions": int(
                self.db.query(func.count(DimRegion.id))
                .filter(DimRegion.company_id == company_id)
                .scalar()
                or 0
            ),
        }

    def _build_date_range(self, *, company_id: int) -> Dict[str, str] | None:
        bounds = (
            self.db.query(func.min(DimTime.date), func.max(DimTime.date))
            .join(FactSales, FactSales.time_id == DimTime.id)
            .filter(FactSales.company_id == company_id)
            .first()
        )
        if not bounds or not bounds[0] or not bounds[1]:
            return None
        return {
            "field": "time.date",
            "start": bounds[0].isoformat(),
            "end": bounds[1].isoformat(),
        }

    @staticmethod
    def _job_urls(job_id: str | None) -> Dict[str, str] | None:
        if not job_id:
            return None
        return {
            "status": f"/api/v2/jobs/{job_id}",
            "result": f"/api/v2/jobs/{job_id}/result",
        }

    @staticmethod
    def _sync_progress(lifecycle_state: str) -> Dict[str, Any]:
        stage_statuses = {
            "NOT_CONNECTED": ["pending", "pending", "pending", "pending"],
            "CONFIGURING": ["active", "pending", "pending", "pending"],
            "VALIDATING": ["done", "active", "pending", "pending"],
            "SYNCING": ["done", "done", "active", "pending"],
            "RETRYING": ["done", "done", "active", "pending"],
            "SYNC_COMPLETE": ["done", "done", "done", "done"],
            "SYNC_FAILED": ["done", "done", "failed", "pending"],
            "DISCONNECTED": ["done", "done", "failed", "pending"],
        }.get(lifecycle_state, ["pending", "pending", "pending", "pending"])
        labels = [
            ("Connector configured", "Connection details are registered for this tenant."),
            ("Connection validated", "The source was reached and the schema profile was detected."),
            ("Initial sync running", "Source entities are being fetched, mapped, and ingested."),
            ("Intelligence model activated", "The Decision OS workspace is ready to open."),
        ]
        active_stage = next((index for index, status in enumerate(stage_statuses) if status in {"active", "failed"}), 3)
        if lifecycle_state == "SYNC_COMPLETE":
            active_stage = 3
        return {
            "active_stage": int(active_stage),
            "stages": [
                {"label": label, "description": description, "status": stage_statuses[index]}
                for index, (label, description) in enumerate(labels)
            ],
        }

    def _build_activation_payload(
        self,
        *,
        company_id: int,
        row: FactConnectorRegistry,
        health: FactConnectorHealth | None,
        job: FactAsyncJob | None,
    ) -> Dict[str, Any]:
        workspace_status = WorkspaceOnboardingService(self.db).status(company_id=company_id)
        job_result = _safe_json_loads(job.result_json, {}) if job is not None else {}
        rows_received = int(
            (_safe_json_loads((health.details_json if health else None), {}) or {}).get("rows_received")
            or (job_result.get("rows_received") or 0)
            or workspace_status.get("sales_row_count")
            or 0
        )
        mapped_fields = sorted(
            str(field)
            for field in (
                ((_safe_json_loads(health.details_json if health else None, {}) or {}).get("auto_mapping") or {}).keys()
            )
        )
        return {
            "message": "Connector sync completed and the company model is ready.",
            "company_id": company_id,
            "file_name": row.display_name,
            "dataset_version_id": workspace_status.get("active_dataset_version_id"),
            "dataset_version_label": workspace_status.get("active_dataset_version_label") or row.display_name,
            "rows_received": rows_received,
            "dataset_summary": {
                "row_count": int(workspace_status.get("sales_row_count") or rows_received),
                "column_count": None,
                "date_range": self._build_date_range(company_id=company_id),
                "key_fields": [],
                "mapped_fields": mapped_fields,
                "entity_counts": self._build_entity_counts(company_id=company_id),
            },
            "workspace_status": workspace_status,
        }

    @staticmethod
    def _lifecycle_label(state: str) -> str:
        return {
            "NOT_CONNECTED": "Not connected",
            "CONFIGURING": "Configuring connector",
            "VALIDATING": "Validating connection",
            "SYNCING": "Initial sync running",
            "SYNC_COMPLETE": "Sync complete",
            "SYNC_FAILED": "Sync failed",
            "RETRYING": "Retrying sync",
            "DISCONNECTED": "Disconnected",
        }.get(state, "Connector state")

    @staticmethod
    def connector_catalog() -> Dict[str, Any]:
        return {
            "model_version": ConnectorIntelligenceService.MODEL_VERSION,
            "connectors": ConnectorIngestionService.supported_connectors(),
            "templates": CONNECTOR_SCHEMA_TEMPLATES,
        }

    def register_connector(
        self,
        *,
        company_id: int,
        connector_type: str,
        display_name: str,
        config: Dict[str, Any],
        metadata: Dict[str, Any] | None = None,
    ) -> Dict[str, Any]:
        row = FactConnectorRegistry(
            company_id=company_id,
            connector_type=(connector_type or "").strip().lower(),
            display_name=(display_name or connector_type or "connector").strip()[:120],
            status="configured",
            config_json=json.dumps({}, sort_keys=True),
            encrypted_credentials=None,
            metadata_json=json.dumps(redact_secret_payload(metadata or {}), sort_keys=True),
            last_tested_at=None,
        )
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)
        self._persist_runtime_config(row=row, config=config or {}, keep_internal=False)
        auth_metadata = self._apply_auth_metadata(row=row, config=config or {}, extra_metadata=metadata or {})

        self._upsert_health(
            connector_registry_id=int(row.id),
            company_id=company_id,
            connector_type=row.connector_type,
            status="configured",
            details={
                "message": "Connector registered.",
                "lifecycle_state": "CONFIGURING",
                "auth": auth_metadata,
            },
        )
        return self._serialize_registry(row)

    def _upsert_health(
        self,
        *,
        connector_registry_id: int,
        company_id: int,
        connector_type: str,
        status: str,
        sync_lag_minutes: float | None = None,
        error_rate_24h: float | None = None,
        rows_processed_24h: int | None = None,
        last_error_message: str | None = None,
        details: Dict[str, Any] | None = None,
    ) -> FactConnectorHealth:
        row = (
            self.db.query(FactConnectorHealth)
            .filter(
                FactConnectorHealth.connector_registry_id == connector_registry_id,
                FactConnectorHealth.company_id == company_id,
            )
            .first()
        )
        now = datetime.now(timezone.utc)
        if row is None:
            row = FactConnectorHealth(
                connector_registry_id=connector_registry_id,
                company_id=company_id,
                connector_type=connector_type,
            )
            self.db.add(row)

        prior_details = _safe_json_loads(row.details_json, {})
        merged_details = {**(prior_details or {}), **redact_secret_payload(details or {})}
        row.status = (status or "healthy").strip()[:20]
        row.sync_lag_minutes = sync_lag_minutes
        row.error_rate_24h = error_rate_24h
        row.rows_processed_24h = rows_processed_24h
        row.details_json = json.dumps(merged_details, sort_keys=True)
        if status == "healthy":
            row.last_success_at = now
            row.last_error_message = None
        if status in {"degraded", "failed"}:
            row.last_error_at = now
            row.last_error_message = redact_secret_text(last_error_message)
        self.db.commit()
        self.db.refresh(row)
        return row

    @staticmethod
    def _error_payload_from_health(health: FactConnectorHealth | None) -> Dict[str, Any] | None:
        details = _safe_json_loads((health.details_json if health else None), {})
        error_payload = details.get("error") if isinstance(details, dict) else None
        return error_payload if isinstance(error_payload, dict) else None

    def _connector_operation_error(
        self,
        *,
        company_id: int,
        row: FactConnectorRegistry | None,
        connector_type: str,
        stage: str,
        exc: Exception,
        connector_id: int | None = None,
        lifecycle_state: str = "SYNC_FAILED",
        retries_remaining: int = 0,
        status_code: int = 400,
    ) -> ConnectorOperationError:
        trace_id = build_trace_id(
            connector_type=connector_type,
            connector_registry_id=connector_id or (int(row.id) if row is not None else None),
        )
        error_payload = serialize_connector_error(
            classify_connector_error(
                connector_type=connector_type,
                stage=stage,
                exc=exc,
                trace_id=trace_id,
                retries_remaining=retries_remaining,
            )
        )
        payload = {
            "company_id": company_id,
            "connector": self._serialize_registry(row) if row is not None else None,
            "connector_id": connector_id or (int(row.id) if row is not None else None),
            "trace_id": trace_id,
            "error_code": error_payload.get("code"),
            "error": error_payload,
        }
        if row is not None:
            payload["connector_status"] = self.connector_onboarding_status(
                company_id=company_id,
                connector_id=int(row.id),
            )
        return ConnectorOperationError(
            message=str(error_payload.get("message") or redact_secret_text(str(exc)) or "Connector operation failed."),
            payload=payload,
            status_code=status_code,
        )

    def connectors(self, *, company_id: int) -> Dict[str, Any]:
        rows = (
            self.db.query(FactConnectorRegistry)
            .filter(FactConnectorRegistry.company_id == company_id)
            .order_by(FactConnectorRegistry.created_at.desc())
            .all()
        )
        health_rows = (
            self.db.query(FactConnectorHealth)
            .filter(FactConnectorHealth.company_id == company_id)
            .all()
        )
        health_by_registry = {int(row.connector_registry_id): row for row in health_rows}
        return {
            "company_id": company_id,
            "items": [
                {
                    **self._serialize_registry(row),
                    "health": self._serialize_health(health_by_registry.get(int(row.id))),
                    "auth_status": (
                        (self._metadata_payload(row).get("auth"))
                        if isinstance(self._metadata_payload(row).get("auth"), dict)
                        else None
                    ),
                }
                for row in rows
            ],
        }

    def connector_sync_history(
        self,
        *,
        company_id: int,
        connector_id: int,
        limit: int = 8,
    ) -> Dict[str, Any]:
        row = self._registry_row(company_id=company_id, connector_id=connector_id)
        if row is None:
            raise ValueError("Connector not found.")
        return {
            "company_id": company_id,
            "connector": self._serialize_registry(row),
            "items": self._sync_history(company_id=company_id, connector_id=connector_id, limit=limit),
        }

    def connector_onboarding_status(
        self,
        *,
        company_id: int,
        connector_id: int | None = None,
    ) -> Dict[str, Any]:
        row = self._resolve_onboarding_row(company_id=company_id, connector_id=connector_id)
        if row is None:
            return {
                "company_id": company_id,
                "connector": None,
                "lifecycle_state": "NOT_CONNECTED",
                "lifecycle_label": self._lifecycle_label("NOT_CONNECTED"),
                "auth_status": None,
                "source_health": None,
                "sync_progress": self._sync_progress("NOT_CONNECTED"),
                "ingestion_job": None,
                "sync_history": [],
                "activation_payload": None,
            }

        health = (
            self.db.query(FactConnectorHealth)
            .filter(
                FactConnectorHealth.company_id == company_id,
                FactConnectorHealth.connector_registry_id == int(row.id),
            )
            .first()
        )
        health_payload = self._serialize_health(health)
        health_details = _safe_json_loads((health.details_json if health else None), {})
        lifecycle_hint = str((health_details or {}).get("lifecycle_state") or "").strip().upper()
        job_id = str(health_details.get("ingestion_job_id") or "").strip() or None
        job = self._job_row(company_id=company_id, job_id=job_id)

        lifecycle_state = "CONFIGURING"
        if row.status == "disconnected":
            lifecycle_state = "DISCONNECTED"
        elif job is not None and job.status in {"queued", "running"}:
            lifecycle_state = "RETRYING" if health and health.last_error_at else "SYNCING"
        elif job is not None and job.status in {"failed", "cancelled"}:
            lifecycle_state = "SYNC_FAILED"
        elif health and health.status == "failed":
            lifecycle_state = "SYNC_FAILED"
        elif lifecycle_hint in {"RETRYING", "SYNC_FAILED", "SYNC_COMPLETE", "VALIDATING", "CONFIGURING", "SYNCING"}:
            lifecycle_state = lifecycle_hint
        elif health and health.last_success_at:
            lifecycle_state = "SYNC_COMPLETE"
        elif row.last_tested_at:
            lifecycle_state = "VALIDATING"

        source_health = {
            "connection_status": health_payload.get("status") if health_payload else row.status,
            "last_successful_sync_at": health_payload.get("last_success_at") if health_payload else None,
            "last_sync_attempt_result": (
                "success"
                if lifecycle_state == "SYNC_COMPLETE"
                else "failed"
                if lifecycle_state == "SYNC_FAILED"
                else "retrying"
                if lifecycle_state == "RETRYING"
                else "in_progress"
                if lifecycle_state in {"SYNCING", "RETRYING"}
                else "pending"
            ),
            "last_error_message": (
                (health_payload.get("last_error_message") if health_payload else None)
                or (job.error_message if job is not None else None)
            ),
            "last_failure_at": health_payload.get("last_error_at") if health_payload else None,
            "last_failure_reason": ((self._error_payload_from_health(health) or {}).get("title")),
            "trace_id": ((self._error_payload_from_health(health) or {}).get("trace_id")),
            "error": self._error_payload_from_health(health),
            "recovery_actions": ((self._error_payload_from_health(health) or {}).get("actions") or []),
            "last_tested_at": row.last_tested_at.isoformat() if row.last_tested_at else None,
            "rows_processed_24h": health_payload.get("rows_processed_24h") if health_payload else None,
        }

        job_payload = None
        if job is not None:
            job_payload = {
                "job_id": job.job_id,
                "status": job.status,
                "queue_name": job.queue_name,
                "urls": self._job_urls(job.job_id),
                "error": job.error_message,
                "attempts": int(job.attempts or 0),
                "created_at": job.created_at.isoformat() if job.created_at else None,
                "started_at": job.started_at.isoformat() if job.started_at else None,
                "completed_at": job.completed_at.isoformat() if job.completed_at else None,
            }

        activation_payload = None
        if lifecycle_state == "SYNC_COMPLETE":
            activation_payload = self._build_activation_payload(
                company_id=company_id,
                row=row,
                health=health,
                job=job,
            )
        metadata = self._metadata_payload(row)
        auth_status = metadata.get("auth") if isinstance(metadata.get("auth"), dict) else self._build_auth_metadata(
            connector_type=row.connector_type,
            config=self.connector_service.runtime_config_from_registry_row(row),
            existing_auth=None,
        )

        return {
            "company_id": company_id,
            "connector": self._serialize_registry(row),
            "lifecycle_state": lifecycle_state,
            "lifecycle_label": self._lifecycle_label(lifecycle_state),
            "auth_status": auth_status,
            "source_health": source_health,
            "sync_progress": self._sync_progress(lifecycle_state),
            "ingestion_job": job_payload,
            "sync_history": self._sync_history(company_id=company_id, connector_id=int(row.id)),
            "activation_payload": activation_payload,
        }

    def retry_onboard(
        self,
        *,
        company_id: int,
        connector_id: int,
        refresh_warehouse: bool = True,
    ) -> Dict[str, Any]:
        row = self._registry_row(company_id=company_id, connector_id=connector_id)
        if row is None:
            raise ValueError("Connector not found.")

        config = self.connector_service.runtime_config_from_registry_row(row)
        try:
            self._set_registry_status(row, "retrying")
            auth_metadata = self._apply_auth_metadata(row=row, config=config)
            detected = self.connector_service.detect_schema(
                connector_type=row.connector_type,
                config=config,
            )
            preview_rows = detected.get("preview_rows") or []
            auto_detection = self.detector.detect(
                sample_rows=preview_rows,
                connector_type=row.connector_type,
            )
            mapping = auto_detection.get("auto_mapping") or {}
            if mapping:
                self.mapping_service.register_mapping(
                    company_id=company_id,
                    source_type=row.connector_type,
                    mapping=mapping,
                )

            ingestion_job = AsyncJobService(self.db).submit_connector_ingestion(
                company_id=company_id,
                connector_type=row.connector_type,
                config=config,
                source_name=self._source_name_for_row(row),
                connector_registry_id=int(row.id),
                refresh_warehouse=refresh_warehouse,
                submitted_by="connector:retry",
            )
            self._set_registry_status(row, "syncing")
            self._upsert_health(
                connector_registry_id=int(row.id),
                company_id=company_id,
                connector_type=row.connector_type,
                status="configured",
                rows_processed_24h=0,
                details={
                    "auto_mapping": mapping,
                    "mapping_confidence": auto_detection.get("mapping_confidence"),
                    "review_required": auto_detection.get("review_required"),
                    "ingestion_job_id": ingestion_job.get("job_id"),
                    "lifecycle_state": "RETRYING",
                    "auth": auth_metadata,
                },
            )
            return {
                "company_id": company_id,
                "connector": self._serialize_registry(row),
                "schema_detected": detected,
                "auto_schema_detection": auto_detection,
                "ingestion_job": ingestion_job,
                "onboarding_time_target_minutes": self.ONBOARDING_TIME_TARGET_MINUTES,
                "onboarding_status": "retrying",
                "connector_status": self.connector_onboarding_status(company_id=company_id, connector_id=int(row.id)),
            }
        except RuntimeError:
            raise
        except Exception as exc:  # noqa: BLE001
            error = self._connector_operation_error(
                company_id=company_id,
                row=row,
                connector_type=row.connector_type,
                connector_id=int(row.id),
                stage="connection_validation",
                exc=exc,
            )
            self._set_registry_status(row, "failed")
            self._upsert_health(
                connector_registry_id=int(row.id),
                company_id=company_id,
                connector_type=row.connector_type,
                status="failed",
                last_error_message=error.message,
                details={
                    "stage": "connection_validation",
                    "lifecycle_state": "SYNC_FAILED",
                    "error": error.payload.get("error"),
                    "trace_id": error.payload.get("trace_id"),
                },
            )
            error.payload["connector_status"] = self.connector_onboarding_status(
                company_id=company_id,
                connector_id=int(row.id),
            )
            raise error

    def auto_onboard(
        self,
        *,
        company_id: int,
        connector_type: str,
        config: Dict[str, Any],
        display_name: str | None = None,
        source_name: str | None = None,
        refresh_warehouse: bool = True,
    ) -> Dict[str, Any]:
        connector_type = (connector_type or "").strip().lower()
        registration = self.register_connector(
            company_id=company_id,
            connector_type=connector_type,
            display_name=display_name or f"{connector_type}_connector",
            config=config,
            metadata={"auto_onboarded": True},
        )
        connector_id = int(registration["id"])
        row = self._registry_row(company_id=company_id, connector_id=connector_id)

        try:
            if row is not None:
                self._set_registry_status(row, "validating")
                auth_metadata = self._apply_auth_metadata(row=row, config=config)
            else:
                auth_metadata = None
            detected = self.connector_service.detect_schema(
                connector_type=connector_type,
                config=config,
            )
            preview_rows = detected.get("preview_rows") or []
            auto_detection = self.detector.detect(
                sample_rows=preview_rows,
                connector_type=connector_type,
            )
            mapping = auto_detection.get("auto_mapping") or {}
            if mapping:
                self.mapping_service.register_mapping(
                    company_id=company_id,
                    source_type=connector_type,
                    mapping=mapping,
                )

            ingestion_job = AsyncJobService(self.db).submit_connector_ingestion(
                company_id=company_id,
                connector_type=connector_type,
                config=config,
                source_name=source_name or f"{connector_type}_source",
                connector_registry_id=connector_id,
                refresh_warehouse=refresh_warehouse,
                submitted_by="connector:auto_onboard",
            )
            if row is not None:
                self._set_registry_status(row, "syncing")
            self._upsert_health(
                connector_registry_id=connector_id,
                company_id=company_id,
                connector_type=connector_type,
                status="configured",
                sync_lag_minutes=0.0,
                error_rate_24h=0.0,
                rows_processed_24h=0,
                details={
                    "auto_mapping": mapping,
                    "mapping_confidence": auto_detection.get("mapping_confidence"),
                    "review_required": auto_detection.get("review_required"),
                    "ingestion_job_id": ingestion_job.get("job_id"),
                    "lifecycle_state": "SYNCING",
                    "auth": auth_metadata,
                },
            )
            return {
                "company_id": company_id,
                "connector": self._serialize_registry(row) if row is not None else registration,
                "schema_detected": detected,
                "auto_schema_detection": auto_detection,
                "ingestion_job": ingestion_job,
                "onboarding_time_target_minutes": self.ONBOARDING_TIME_TARGET_MINUTES,
                "onboarding_status": "queued",
                "connector_status": self.connector_onboarding_status(company_id=company_id, connector_id=connector_id),
            }
        except RuntimeError:
            raise
        except Exception as exc:  # noqa: BLE001
            error = self._connector_operation_error(
                company_id=company_id,
                row=row,
                connector_type=connector_type,
                connector_id=connector_id,
                stage="connection_validation",
                exc=exc,
            )
            if row is not None:
                self._set_registry_status(row, "failed")
            self._upsert_health(
                connector_registry_id=connector_id,
                company_id=company_id,
                connector_type=connector_type,
                status="failed",
                last_error_message=error.message,
                details={
                    "stage": "connection_validation",
                    "lifecycle_state": "SYNC_FAILED",
                    "error": error.payload.get("error"),
                    "trace_id": error.payload.get("trace_id"),
                },
            )
            if row is not None:
                error.payload["connector_status"] = self.connector_onboarding_status(
                    company_id=company_id,
                    connector_id=int(row.id),
                )
            raise error

    def _resolve_oauth_connector_row(
        self,
        *,
        company_id: int,
        provider: str,
        connector_id: int | None = None,
        display_name: str | None = None,
        source_name: str | None = None,
    ) -> FactConnectorRegistry:
        settings = self._oauth_provider_settings(provider)
        normalized_display_name = str(display_name or settings["display_name"]).strip()[:120]
        normalized_source_name = str(source_name or display_name or settings["display_name"]).strip()[:120]

        row = None
        if connector_id is not None:
            row = self._registry_row(company_id=company_id, connector_id=int(connector_id))
            if row is None:
                raise ValueError("Connector not found.")
            if row.connector_type != settings["connector_type"]:
                raise ValueError(f"OAuth start is only supported for {settings['display_name']} connectors.")
        else:
            row = (
                self.db.query(FactConnectorRegistry)
                .filter(
                    FactConnectorRegistry.company_id == company_id,
                    FactConnectorRegistry.connector_type == settings["connector_type"],
                    FactConnectorRegistry.display_name == normalized_display_name,
                )
                .order_by(FactConnectorRegistry.updated_at.desc(), FactConnectorRegistry.created_at.desc())
                .first()
            )
            if row is None:
                registration = self.register_connector(
                    company_id=company_id,
                    connector_type=settings["connector_type"],
                    display_name=normalized_display_name,
                    config={},
                    metadata={
                        "auto_onboarded": True,
                        "source_name": normalized_source_name,
                    },
                )
                row = self._registry_row(company_id=company_id, connector_id=int(registration["id"]))

        if row is None:
            raise ValueError(f"Unable to initialize {settings['display_name']} OAuth connector.")

        metadata = self._metadata_payload(row)
        if normalized_source_name:
            metadata["source_name"] = normalized_source_name
        row.display_name = normalized_display_name
        row.metadata_json = json.dumps(redact_secret_payload(metadata), sort_keys=True)
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)
        return row

    def _build_oauth_authorization_url(
        self,
        *,
        provider: str,
        authorize_base_url: str,
        callback_url: str,
        state: str,
        code_challenge: str | None = None,
    ) -> str:
        settings = self._oauth_provider_settings(provider)
        query_params: Dict[str, Any] = {
            "response_type": "code",
            "client_id": self._oauth_client_settings(provider)["client_id"],
            "redirect_uri": callback_url,
            "scope": " ".join(self._oauth_requested_scopes(provider)),
            "state": state,
            **(settings.get("auth_query") or {}),
        }
        if code_challenge:
            query_params["code_challenge"] = code_challenge
            query_params["code_challenge_method"] = "S256"
        return self._append_query_params(f"{authorize_base_url}{settings['authorize_path']}", query_params)

    def _exchange_oauth_code(
        self,
        *,
        provider: str,
        oauth_session: Dict[str, Any],
        code: str,
    ) -> Dict[str, Any]:
        settings = self._oauth_provider_settings(provider)
        client_settings = self._oauth_client_settings(provider)
        token_base_url = self._oauth_base_url(provider, "token", oauth_session.get("token_base_url"))
        callback_url = str(oauth_session.get("callback_url") or "").strip()
        request_data: Dict[str, Any] = {
            "grant_type": "authorization_code",
            "redirect_uri": callback_url,
            "code": code,
        }
        request_headers: Dict[str, str] = {"Accept": "application/json"}
        if settings.get("token_auth_mode") == "basic":
            basic_token = base64.b64encode(
                f"{client_settings['client_id']}:{client_settings['client_secret']}".encode("utf-8")
            ).decode("utf-8")
            request_headers["Authorization"] = f"Basic {basic_token}"
            request_headers["Content-Type"] = "application/x-www-form-urlencoded"
        else:
            request_data["client_id"] = client_settings["client_id"]
            request_data["client_secret"] = client_settings["client_secret"]
        if settings.get("use_pkce"):
            request_data["code_verifier"] = oauth_session.get("code_verifier")
        token_response = requests.post(
            f"{token_base_url}{settings['token_path']}",
            data=request_data,
            headers=request_headers,
            timeout=30,
        )
        token_response.raise_for_status()
        return token_response.json()

    def _oauth_completion_payload(
        self,
        *,
        provider: str,
        existing_config: Dict[str, Any],
        token_payload: Dict[str, Any],
        extra_params: Dict[str, Any] | None = None,
    ) -> tuple[Dict[str, Any], Dict[str, Any]]:
        normalized_existing = self._normalize_runtime_config(existing_config or {}, keep_internal=False)
        requested_scopes = self._oauth_requested_scopes(provider)
        token_scopes = self._scope_list(
            token_payload.get("scope")
            or token_payload.get("scopes")
            or normalized_existing.get("scopes")
            or requested_scopes
        )
        merged_config: Dict[str, Any] = {
            **normalized_existing,
            "access_token": token_payload.get("access_token"),
            "refresh_token": token_payload.get("refresh_token") or normalized_existing.get("refresh_token"),
            "scopes": token_scopes,
        }
        expires_in = token_payload.get("expires_in")
        if expires_in not in (None, ""):
            merged_config["expires_in_seconds"] = expires_in

        oauth_profile: Dict[str, Any] = {
            "provider": provider,
            "token_type": token_payload.get("token_type"),
            "scope": token_payload.get("scope") or token_payload.get("scopes"),
        }
        extra = dict(extra_params or {})

        if provider == "salesforce":
            merged_config["instance_url"] = token_payload.get("instance_url") or normalized_existing.get("instance_url")
            oauth_profile.update(
                {
                    "instance_url": token_payload.get("instance_url"),
                    "issued_at": token_payload.get("issued_at"),
                    "id_url": token_payload.get("id"),
                }
            )
        elif provider == "hubspot":
            merged_config["object_type"] = str(normalized_existing.get("object_type") or "deals").strip() or "deals"
            hub_id = token_payload.get("hub_id") or token_payload.get("hubId") or extra.get("hub_id")
            if hub_id not in (None, ""):
                oauth_profile["hub_id"] = hub_id
        elif provider == "quickbooks":
            realm_id = extra.get("realm_id") or token_payload.get("realmId") or normalized_existing.get("realm_id")
            if realm_id not in (None, ""):
                merged_config["realm_id"] = str(realm_id).strip()
                oauth_profile["realm_id"] = str(realm_id).strip()
            refresh_token_expires_in = token_payload.get("x_refresh_token_expires_in")
            if refresh_token_expires_in not in (None, ""):
                oauth_profile["refresh_token_expires_in"] = refresh_token_expires_in

        merged_config.pop("oauth_session", None)
        return merged_config, oauth_profile

    def _oauth_redirect_url(
        self,
        *,
        provider: str,
        status: str,
        message: str,
        frontend_return_url: str | None = None,
        connector_id: int | None = None,
    ) -> str:
        return self._append_query_params(
            frontend_return_url
            or self._build_frontend_return_url(frontend_origin=None, return_path="/dashboard/onboarding"),
            {
                "connector_oauth": status,
                "connector_type": provider,
                "connector_id": connector_id,
                "message": message,
            },
        )

    def _start_provider_oauth(
        self,
        *,
        provider: str,
        company_id: int,
        callback_url: str,
        frontend_origin: str | None = None,
        frontend_return_path: str | None = None,
        connector_id: int | None = None,
        display_name: str | None = None,
        source_name: str | None = None,
        authorize_base_url: str | None = None,
        config: Dict[str, Any] | None = None,
    ) -> Dict[str, Any]:
        settings = self._oauth_provider_settings(provider)
        self._oauth_client_settings(provider)
        frontend_return_url = self._build_frontend_return_url(
            frontend_origin=frontend_origin,
            return_path=frontend_return_path,
        )
        resolved_authorize_base_url = self._oauth_base_url(provider, "authorize", authorize_base_url)
        resolved_token_base_url = self._oauth_base_url(provider, "token")
        row = self._resolve_oauth_connector_row(
            company_id=company_id,
            provider=provider,
            connector_id=connector_id,
            display_name=display_name,
            source_name=source_name,
        )

        verifier = None
        challenge = None
        if settings.get("use_pkce"):
            verifier, challenge = self._pkce_pair()

        now = datetime.now(timezone.utc)
        expires_at = now + timedelta(minutes=self.OAUTH_SESSION_TTL_MINUTES)
        state = f"{settings['state_prefix']}-{row.id}-{secrets.token_urlsafe(24)}"
        runtime_config = self.connector_service.runtime_config_from_registry_row(row)
        for key, value in (config or {}).items():
            if value not in (None, "", {}, []):
                runtime_config[str(key)] = value
        if provider == "hubspot" and not str(runtime_config.get("object_type") or "").strip():
            runtime_config["object_type"] = "deals"
        runtime_config["oauth_session"] = {
            "provider": provider,
            "state": state,
            "callback_url": callback_url,
            "frontend_return_url": frontend_return_url,
            "authorize_base_url": resolved_authorize_base_url,
            "token_base_url": resolved_token_base_url,
            "requested_scopes": self._oauth_requested_scopes(provider),
            "issued_at": now.isoformat(),
            "expires_at": expires_at.isoformat(),
        }
        if verifier:
            runtime_config["oauth_session"]["code_verifier"] = verifier

        self._persist_runtime_config(row=row, config=runtime_config, keep_internal=True)
        self._set_registry_status(row, "configured")
        auth_metadata = self._apply_auth_metadata(
            row=row,
            config=runtime_config,
            extra_metadata={
                "auto_onboarded": True,
                "source_name": self._source_name_for_row(row),
                "oauth_profile": {
                    "provider": provider,
                    "flow_state": "authorization_requested",
                    "requested_scopes": self._oauth_requested_scopes(provider),
                },
            },
        )
        self._upsert_health(
            connector_registry_id=int(row.id),
            company_id=company_id,
            connector_type=row.connector_type,
            status="configured",
            details={
                "lifecycle_state": "CONFIGURING",
                "stage": "oauth_authorization",
                "auth": auth_metadata,
                "oauth_profile": {
                    "provider": provider,
                    "authorization_requested_at": now.isoformat(),
                },
            },
        )
        authorization_url = self._build_oauth_authorization_url(
            provider=provider,
            authorize_base_url=resolved_authorize_base_url,
            callback_url=callback_url,
            state=state,
            code_challenge=challenge,
        )
        return {
            "company_id": company_id,
            "connector": self._serialize_registry(row),
            "authorization_url": authorization_url,
            "oauth_state": {
                "provider": provider,
                "expires_at": expires_at.isoformat(),
                "callback_url": callback_url,
                "frontend_return_url": frontend_return_url,
            },
            "connector_status": self.connector_onboarding_status(
                company_id=company_id,
                connector_id=int(row.id),
            ),
        }

    def _complete_provider_oauth_callback(
        self,
        *,
        provider: str,
        state: str | None,
        code: str | None,
        error: str | None = None,
        error_description: str | None = None,
        extra_params: Dict[str, Any] | None = None,
    ) -> str:
        settings = self._oauth_provider_settings(provider)
        provider_label = settings["display_name"]
        normalized_state = str(state or "").strip()
        default_return_url = self._build_frontend_return_url(frontend_origin=None, return_path="/dashboard/onboarding")
        if not normalized_state.startswith(f"{settings['state_prefix']}-"):
            return self._oauth_redirect_url(
                provider=provider,
                status="error",
                message="OAuth state was missing or invalid.",
                frontend_return_url=default_return_url,
            )

        state_parts = normalized_state.split("-", 2)
        if len(state_parts) < 3:
            return self._oauth_redirect_url(
                provider=provider,
                status="error",
                message="OAuth state was malformed.",
                frontend_return_url=default_return_url,
            )

        try:
            connector_id = int(state_parts[1])
        except (TypeError, ValueError):
            connector_id = 0

        row = (
            self.db.query(FactConnectorRegistry)
            .filter(
                FactConnectorRegistry.id == connector_id,
                FactConnectorRegistry.connector_type == settings["connector_type"],
            )
            .first()
        )
        if row is None:
            return self._oauth_redirect_url(
                provider=provider,
                status="error",
                message=f"{provider_label} connector was not found for this OAuth callback.",
                frontend_return_url=default_return_url,
            )

        runtime_config = self.connector_service.runtime_config_from_registry_row(row)
        oauth_session = runtime_config.get("oauth_session") if isinstance(runtime_config.get("oauth_session"), dict) else {}
        frontend_return_url = str(oauth_session.get("frontend_return_url") or default_return_url)
        if oauth_session.get("provider") != provider or oauth_session.get("state") != normalized_state:
            return self._oauth_redirect_url(
                provider=provider,
                status="error",
                message=f"OAuth state verification failed. Start the {provider_label} connection again.",
                frontend_return_url=frontend_return_url,
                connector_id=int(row.id),
            )

        expires_at = self._parse_datetime(oauth_session.get("expires_at"))
        if expires_at is not None and expires_at <= datetime.now(timezone.utc):
            return self._oauth_redirect_url(
                provider=provider,
                status="error",
                message=f"OAuth authorization expired. Start the {provider_label} connection again.",
                frontend_return_url=frontend_return_url,
                connector_id=int(row.id),
            )

        if error:
            return self._oauth_redirect_url(
                provider=provider,
                status="error",
                message=error_description or error,
                frontend_return_url=frontend_return_url,
                connector_id=int(row.id),
            )
        if not code:
            return self._oauth_redirect_url(
                provider=provider,
                status="error",
                message=f"{provider_label} did not return an authorization code.",
                frontend_return_url=frontend_return_url,
                connector_id=int(row.id),
            )

        try:
            token_payload = self._exchange_oauth_code(
                provider=provider,
                oauth_session=oauth_session,
                code=str(code).strip(),
            )
            merged_config, oauth_profile = self._oauth_completion_payload(
                provider=provider,
                existing_config=runtime_config,
                token_payload=token_payload,
                extra_params=extra_params,
            )
            completion = self.complete_oauth_connection(
                company_id=int(row.company_id),
                connector_id=int(row.id),
                config=merged_config,
                oauth_profile=oauth_profile,
            )
            return self._oauth_redirect_url(
                provider=provider,
                status="success",
                message=completion.get("auth_status", {}).get("next_action") or f"{provider_label} authorization connected.",
                frontend_return_url=frontend_return_url,
                connector_id=int(row.id),
            )
        except Exception as exc:  # noqa: BLE001
            self._set_registry_status(row, "failed")
            self._upsert_health(
                connector_registry_id=int(row.id),
                company_id=int(row.company_id),
                connector_type=row.connector_type,
                status="failed",
                last_error_message=redact_secret_text(str(exc)),
                details={
                    "lifecycle_state": "SYNC_FAILED",
                    "stage": "oauth_token_exchange",
                    "oauth_profile": {
                        "provider": provider,
                        "flow_state": "token_exchange_failed",
                    },
                },
            )
            return self._oauth_redirect_url(
                provider=provider,
                status="error",
                message=redact_secret_text(str(exc)) or f"{provider_label} token exchange failed.",
                frontend_return_url=frontend_return_url,
                connector_id=int(row.id),
            )

    def start_salesforce_oauth(
        self,
        *,
        company_id: int,
        callback_url: str,
        frontend_origin: str | None = None,
        frontend_return_path: str | None = None,
        connector_id: int | None = None,
        display_name: str | None = None,
        source_name: str | None = None,
        login_base_url: str | None = None,
        config: Dict[str, Any] | None = None,
    ) -> Dict[str, Any]:
        return self._start_provider_oauth(
            provider="salesforce",
            company_id=company_id,
            callback_url=callback_url,
            frontend_origin=frontend_origin,
            frontend_return_path=frontend_return_path,
            connector_id=connector_id,
            display_name=display_name,
            source_name=source_name,
            authorize_base_url=login_base_url,
            config=config,
        )

    def complete_salesforce_oauth_callback(
        self,
        *,
        state: str | None,
        code: str | None,
        error: str | None = None,
        error_description: str | None = None,
    ) -> str:
        return self._complete_provider_oauth_callback(
            provider="salesforce",
            state=state,
            code=code,
            error=error,
            error_description=error_description,
        )

    def start_hubspot_oauth(
        self,
        *,
        company_id: int,
        callback_url: str,
        frontend_origin: str | None = None,
        frontend_return_path: str | None = None,
        connector_id: int | None = None,
        display_name: str | None = None,
        source_name: str | None = None,
        config: Dict[str, Any] | None = None,
    ) -> Dict[str, Any]:
        return self._start_provider_oauth(
            provider="hubspot",
            company_id=company_id,
            callback_url=callback_url,
            frontend_origin=frontend_origin,
            frontend_return_path=frontend_return_path,
            connector_id=connector_id,
            display_name=display_name,
            source_name=source_name,
            config=config,
        )

    def start_quickbooks_oauth(
        self,
        *,
        company_id: int,
        callback_url: str,
        frontend_origin: str | None = None,
        frontend_return_path: str | None = None,
        connector_id: int | None = None,
        display_name: str | None = None,
        source_name: str | None = None,
        config: Dict[str, Any] | None = None,
    ) -> Dict[str, Any]:
        return self._start_provider_oauth(
            provider="quickbooks",
            company_id=company_id,
            callback_url=callback_url,
            frontend_origin=frontend_origin,
            frontend_return_path=frontend_return_path,
            connector_id=connector_id,
            display_name=display_name,
            source_name=source_name,
            config=config,
        )

    def complete_hubspot_oauth_callback(
        self,
        *,
        state: str | None,
        code: str | None,
        error: str | None = None,
        error_description: str | None = None,
    ) -> str:
        return self._complete_provider_oauth_callback(
            provider="hubspot",
            state=state,
            code=code,
            error=error,
            error_description=error_description,
        )

    def complete_quickbooks_oauth_callback(
        self,
        *,
        state: str | None,
        code: str | None,
        realm_id: str | None = None,
        error: str | None = None,
        error_description: str | None = None,
    ) -> str:
        return self._complete_provider_oauth_callback(
            provider="quickbooks",
            state=state,
            code=code,
            error=error,
            error_description=error_description,
            extra_params={"realm_id": realm_id},
        )

    def complete_oauth_connection(
        self,
        *,
        company_id: int,
        connector_id: int,
        config: Dict[str, Any],
        oauth_profile: Dict[str, Any] | None = None,
    ) -> Dict[str, Any]:
        row = self._registry_row(company_id=company_id, connector_id=connector_id)
        if row is None:
            raise ValueError("Connector not found.")

        existing_config = self.connector_service.runtime_config_from_registry_row(row)
        merged_config = {**self._normalize_runtime_config(existing_config or {}, keep_internal=False), **(config or {})}
        self._persist_runtime_config(row=row, config=merged_config, keep_internal=False)
        row.status = "validating"
        row.last_tested_at = None
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)

        auth_metadata = self._apply_auth_metadata(
            row=row,
            config=merged_config,
            extra_metadata={"oauth_profile": oauth_profile or {}},
        )
        self._upsert_health(
            connector_registry_id=int(row.id),
            company_id=company_id,
            connector_type=row.connector_type,
            status="configured",
            details={
                "lifecycle_state": "VALIDATING",
                "auth": auth_metadata,
                "oauth_profile": oauth_profile or {},
            },
        )
        return {
            "company_id": company_id,
            "connector": self._serialize_registry(row),
            "auth_status": auth_metadata,
            "connector_status": self.connector_onboarding_status(company_id=company_id, connector_id=int(row.id)),
        }

    def test_connector(
        self,
        *,
        company_id: int,
        connector_id: int,
    ) -> Dict[str, Any]:
        row = (
            self.db.query(FactConnectorRegistry)
            .filter(
                FactConnectorRegistry.company_id == company_id,
                FactConnectorRegistry.id == connector_id,
            )
            .first()
        )
        if row is None:
            raise ValueError("Connector not found.")

        try:
            config = self.connector_service.runtime_config_from_registry_row(row)
            auth_metadata = self._apply_auth_metadata(row=row, config=config)
            detected = self.connector_service.detect_schema(
                connector_type=row.connector_type,
                config=config,
            )
            row.last_tested_at = datetime.now(timezone.utc)
            self.db.add(row)
            self.db.commit()
            self._upsert_health(
                connector_registry_id=int(row.id),
                company_id=company_id,
                connector_type=row.connector_type,
                status="healthy",
                sync_lag_minutes=0.0,
                details={
                    "row_count": detected.get("row_count"),
                    "columns": detected.get("columns"),
                    "auth": auth_metadata,
                    "lifecycle_state": "VALIDATING",
                },
            )
            return {
                "connector": self._serialize_registry(row),
                "detected_schema": detected,
                "status": "healthy",
            }
        except Exception as exc:  # noqa: BLE001
            error = self._connector_operation_error(
                company_id=company_id,
                row=row,
                connector_type=row.connector_type,
                connector_id=int(row.id),
                stage="health_check",
                exc=exc,
            )
            self._upsert_health(
                connector_registry_id=int(row.id),
                company_id=company_id,
                connector_type=row.connector_type,
                status="degraded",
                last_error_message=error.message,
                details={
                    "stage": "health_check",
                    "lifecycle_state": "VALIDATING",
                    "error": error.payload.get("error"),
                    "trace_id": error.payload.get("trace_id"),
                },
            )
            error.payload["connector_status"] = self.connector_onboarding_status(
                company_id=company_id,
                connector_id=int(row.id),
            )
            raise error

    @staticmethod
    def _serialize_registry(row: FactConnectorRegistry) -> Dict[str, Any]:
        return {
            "id": int(row.id),
            "company_id": int(row.company_id),
            "connector_type": row.connector_type,
            "display_name": row.display_name,
            "status": row.status,
            "has_encrypted_credentials": bool(getattr(row, "encrypted_credentials", None)),
            "metadata": _safe_json_loads(row.metadata_json, {}),
            "last_tested_at": str(row.last_tested_at) if row.last_tested_at else None,
            "created_at": str(row.created_at) if row.created_at else None,
            "updated_at": str(row.updated_at) if row.updated_at else None,
        }

    @staticmethod
    def _serialize_health(row: FactConnectorHealth | None) -> Dict[str, Any] | None:
        if row is None:
            return None
        return {
            "status": row.status,
            "sync_lag_minutes": row.sync_lag_minutes,
            "error_rate_24h": row.error_rate_24h,
            "rows_processed_24h": row.rows_processed_24h,
            "last_success_at": str(row.last_success_at) if row.last_success_at else None,
            "last_error_at": str(row.last_error_at) if row.last_error_at else None,
            "last_error_message": row.last_error_message,
            "details": _safe_json_loads(row.details_json, {}),
            "updated_at": str(row.updated_at) if row.updated_at else None,
        }
