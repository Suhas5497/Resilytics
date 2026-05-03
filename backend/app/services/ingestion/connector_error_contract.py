from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Any

import requests


STAGE_LABELS = {
    "connection_validation": "Connection validation",
    "authentication_handshake": "Authentication handshake",
    "sync_initialization": "Sync initialization",
    "entity_synchronization": "Entity synchronization",
    "post_sync_modeling": "Post-sync modeling",
    "health_check": "Connector health check",
}

CONNECTOR_LABELS = {
    "shopify": "Shopify",
    "stripe": "Stripe",
    "quickbooks": "QuickBooks",
    "hubspot": "HubSpot",
    "salesforce": "Salesforce",
    "postgresql": "PostgreSQL",
    "mysql": "MySQL",
    "snowflake": "Snowflake",
    "bigquery": "BigQuery",
    "rest_api": "REST API",
    "csv_upload": "CSV upload",
    "excel_upload": "Excel upload",
    "rows_inline": "Inline rows",
}


@dataclass(frozen=True)
class ConnectorRecoveryAction:
    kind: str
    label: str


@dataclass(frozen=True)
class ConnectorErrorPayload:
    code: str
    title: str
    message: str
    stage: str
    stage_label: str
    recoverable: bool
    auto_retrying: bool
    retries_remaining: int
    trace_id: str
    connector_type: str
    connector_label: str
    actions: list[dict[str, str]]


class ConnectorOperationError(ValueError):
    def __init__(self, *, message: str, payload: dict[str, Any], status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.payload = payload
        self.status_code = int(status_code)

    def to_detail(self) -> dict[str, Any]:
        return {**self.payload, "message": self.message}


def connector_label(connector_type: str) -> str:
    key = str(connector_type or "").strip().lower()
    if not key:
        return "Connector"
    return CONNECTOR_LABELS.get(key, key.replace("_", " ").title())


def build_trace_id(*, connector_type: str, connector_registry_id: int | None = None, prefix: str = "conn") -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    suffix = f"{connector_registry_id}" if connector_registry_id is not None else (connector_type or "connector")
    return f"{prefix}-{suffix}-{stamp}"


def _actions_for_code(code: str, *, auto_retrying: bool) -> list[ConnectorRecoveryAction]:
    if code == "CONNECTOR_AUTH_FAILED":
        return [
            ConnectorRecoveryAction("edit_credentials", "Edit credentials"),
            ConnectorRecoveryAction("retry_validation", "Retry validation"),
            ConnectorRecoveryAction("switch_to_file_upload", "Switch to file upload"),
        ]
    if code == "CONNECTOR_PERMISSION_DENIED":
        return [
            ConnectorRecoveryAction("edit_credentials", "Review permissions"),
            ConnectorRecoveryAction("open_advanced_workspace", "Open advanced connector workspace"),
            ConnectorRecoveryAction("switch_to_file_upload", "Switch to file upload"),
        ]
    if code == "CONNECTOR_RATE_LIMITED":
        if auto_retrying:
            return [ConnectorRecoveryAction("wait_for_retry", "Wait for automatic retry")]
        return [
            ConnectorRecoveryAction("retry_sync", "Retry sync"),
            ConnectorRecoveryAction("switch_to_file_upload", "Switch to file upload"),
        ]
    if code == "CONNECTOR_SOURCE_UNREACHABLE":
        if auto_retrying:
            return [ConnectorRecoveryAction("wait_for_retry", "Wait for automatic retry")]
        return [
            ConnectorRecoveryAction("retry_validation", "Retry connection"),
            ConnectorRecoveryAction("switch_to_file_upload", "Switch to file upload"),
        ]
    if code == "CONNECTOR_SCHEMA_MISMATCH":
        return [
            ConnectorRecoveryAction("open_advanced_workspace", "Open advanced connector workspace"),
            ConnectorRecoveryAction("switch_to_file_upload", "Switch to file upload"),
        ]
    if code == "CONNECTOR_MODELING_FAILED":
        return [
            ConnectorRecoveryAction("retry_sync", "Retry sync"),
            ConnectorRecoveryAction("open_advanced_workspace", "Open advanced connector workspace"),
        ]
    return [
        ConnectorRecoveryAction("retry_sync", "Retry sync"),
        ConnectorRecoveryAction("switch_to_file_upload", "Switch to file upload"),
    ]


def _normalize_stage(stage: str, *, code: str) -> str:
    stage_key = str(stage or "sync_initialization").strip().lower() or "sync_initialization"
    if code in {"CONNECTOR_AUTH_FAILED", "CONNECTOR_PERMISSION_DENIED"} and stage_key == "connection_validation":
        return "authentication_handshake"
    return stage_key if stage_key in STAGE_LABELS else "sync_initialization"


def classify_connector_error(
    *,
    connector_type: str,
    stage: str,
    exc: Exception,
    trace_id: str,
    retries_remaining: int = 0,
) -> ConnectorErrorPayload:
    label = connector_label(connector_type)
    retries_remaining = max(0, int(retries_remaining or 0))
    auto_retrying = retries_remaining > 0
    raw_message = str(exc or "").strip() or "Connector operation failed."
    lowered = raw_message.lower()

    code = "CONNECTOR_VALIDATION_FAILED"
    title = "Connector action failed"
    message = f"{label} onboarding could not continue. Review the connector configuration and try again."
    recoverable = True

    response = exc.response if isinstance(exc, requests.HTTPError) else None
    status_code = int(getattr(response, "status_code", 0) or 0)

    if status_code == 401:
        code = "CONNECTOR_AUTH_FAILED"
        title = "Authentication failed"
        message = f"Authentication failed. Please verify your {label} credentials and try again."
    elif status_code == 403:
        code = "CONNECTOR_PERMISSION_DENIED"
        title = "Missing connector permissions"
        message = f"{label} connected, but the account does not have permission to access the required data for this sync."
    elif status_code == 429:
        code = "CONNECTOR_RATE_LIMITED"
        title = "Connector rate limit reached"
        message = (
            f"{label} rate limited this sync. Resilytics will automatically retry."
            if auto_retrying
            else f"{label} rate limited this sync. Retry the connection in a moment."
        )
    elif status_code >= 500:
        code = "CONNECTOR_SOURCE_UNREACHABLE"
        title = "Source system unavailable"
        message = (
            f"{label} is temporarily unavailable. Resilytics will automatically retry."
            if auto_retrying
            else f"{label} is temporarily unavailable. Retry the connection when the source is reachable."
        )
    elif isinstance(exc, (requests.ConnectionError, requests.Timeout)):
        code = "CONNECTOR_SOURCE_UNREACHABLE"
        title = "Source system unavailable"
        message = (
            f"Resilytics could not reach {label}. An automatic retry is queued."
            if auto_retrying
            else f"Resilytics could not reach {label}. Check network access or the source status and try again."
        )
    elif "rate limit" in lowered or "too many requests" in lowered:
        code = "CONNECTOR_RATE_LIMITED"
        title = "Connector rate limit reached"
        message = (
            f"{label} rate limited this sync. Resilytics will automatically retry."
            if auto_retrying
            else f"{label} rate limited this sync. Retry the connection in a moment."
        )
    elif "permission" in lowered or "forbidden" in lowered or "scope" in lowered:
        code = "CONNECTOR_PERMISSION_DENIED"
        title = "Missing connector permissions"
        message = f"{label} connected, but the account does not have the required permissions or scopes for this sync."
    elif "auth" in lowered or "unauthorized" in lowered or "invalid api key" in lowered or "access token" in lowered or "secret key" in lowered:
        code = "CONNECTOR_AUTH_FAILED"
        title = "Authentication failed"
        message = f"Authentication failed. Please verify your {label} credentials and try again."
    elif "requires payload" in lowered or "requires" in lowered or "connection uri" in lowered or "not found" in lowered and "dataset folder" not in lowered:
        code = "CONNECTOR_INVALID_CONFIGURATION"
        title = "Connector configuration is incomplete"
        message = f"{label} setup is incomplete or invalid. Review the required connector fields and try again."
    elif "schema" in lowered or "json array" in lowered or "unsupported record" in lowered or "column" in lowered and "missing" in lowered:
        code = "CONNECTOR_SCHEMA_MISMATCH"
        title = "Connector data could not be mapped"
        message = f"{label} returned data that could not be mapped into the Resilytics canonical model."
    elif stage == "post_sync_modeling":
        code = "CONNECTOR_MODELING_FAILED"
        title = "Modeling could not complete"
        message = f"{label} synced data, but Resilytics could not finish building the company model from this source."

    normalized_stage = _normalize_stage(stage, code=code)
    actions = [asdict(action) for action in _actions_for_code(code, auto_retrying=auto_retrying)]
    return ConnectorErrorPayload(
        code=code,
        title=title,
        message=message,
        stage=normalized_stage,
        stage_label=STAGE_LABELS.get(normalized_stage, "Connector stage"),
        recoverable=recoverable,
        auto_retrying=auto_retrying,
        retries_remaining=retries_remaining,
        trace_id=trace_id,
        connector_type=str(connector_type or "").strip().lower(),
        connector_label=label,
        actions=actions,
    )


def serialize_connector_error(payload: ConnectorErrorPayload | None) -> dict[str, Any] | None:
    if payload is None:
        return None
    return asdict(payload)
