from __future__ import annotations

import json

from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.database import get_db
from app.models.fact_alert_event import FactAlertEvent
from app.models.fact_decision_log import FactDecisionLog
from app.services.ingestion.connector_intelligence_service import ConnectorIntelligenceService
from app.services.onboarding.workspace_onboarding_service import WorkspaceOnboardingService
from app.services.warehouse.dataset_version_service import DatasetVersionService

router = APIRouter(prefix="/data", tags=["Data Intelligence v2"])


def _latest_iso(values: list[str | None]) -> str | None:
    items = [value for value in values if isinstance(value, str) and value.strip()]
    return max(items) if items else None


def _safe_json_loads(payload, default):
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


@router.get("/freshness")
def data_freshness(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    company_id = current_user.company_id
    workspace_status = WorkspaceOnboardingService(db).status(company_id=company_id)
    version_service = DatasetVersionService(db)
    active_version = version_service.get_active_version(company_id=company_id)
    active_quality_report = (
        version_service.get_quality_report(company_id=company_id, version_id=active_version.id)
        if active_version is not None
        else None
    )

    connectors_payload = ConnectorIntelligenceService(db).connectors(company_id=company_id)
    connector_items = connectors_payload.get("items") if isinstance(connectors_payload, dict) else []
    connector_items = connector_items if isinstance(connector_items, list) else []

    healthy = 0
    degraded = 0
    failed = 0
    attention_required = 0
    serialized_connectors = []
    connector_success_times: list[str | None] = []
    connector_failure_times: list[str | None] = []
    for item in connector_items:
        if not isinstance(item, dict):
            continue
        health = item.get("health") if isinstance(item.get("health"), dict) else {}
        health_details = _safe_json_loads((health or {}).get("details"), {}) if isinstance((health or {}).get("details"), str) else ((health or {}).get("details") or {})
        error_payload = health_details.get("error") if isinstance(health_details, dict) and isinstance(health_details.get("error"), dict) else {}
        status = str((health or {}).get("status") or item.get("status") or "unknown").strip().lower()
        if status == "healthy":
            healthy += 1
        elif status in {"degraded", "warning", "retrying"}:
            degraded += 1
        elif status in {"failed", "error"}:
            failed += 1
        if status in {"degraded", "warning", "retrying", "failed", "error"} or (health or {}).get("last_error_message"):
            attention_required += 1
        connector_success_times.append((health or {}).get("last_success_at"))
        connector_failure_times.append((health or {}).get("last_error_at"))
        serialized_connectors.append(
            {
                "id": item.get("id"),
                "display_name": item.get("display_name"),
                "connector_type": item.get("connector_type"),
                "status": item.get("status"),
                "health": {
                    "status": (health or {}).get("status"),
                    "sync_lag_minutes": (health or {}).get("sync_lag_minutes"),
                    "error_rate_24h": (health or {}).get("error_rate_24h"),
                    "rows_processed_24h": (health or {}).get("rows_processed_24h"),
                    "last_success_at": (health or {}).get("last_success_at"),
                    "last_error_at": (health or {}).get("last_error_at"),
                    "last_error_message": (health or {}).get("last_error_message"),
                    "last_failure_reason": error_payload.get("title"),
                    "trace_id": error_payload.get("trace_id"),
                    "recovery_action_count": len(error_payload.get("actions") or []),
                },
            }
        )

    pending_approvals = int(
        db.query(func.count(FactDecisionLog.id))
        .filter(
            FactDecisionLog.company_id == company_id,
            FactDecisionLog.decision_status.in_(["recommended", "pending", "proposed", "in_review"]),
        )
        .scalar()
        or 0
    )
    open_alerts = int(
        db.query(func.count(FactAlertEvent.id))
        .filter(FactAlertEvent.company_id == company_id, FactAlertEvent.status == "open")
        .scalar()
        or 0
    )

    latest_live_signal_at = _latest_iso(
        [
            workspace_status.get("latest_daily_revenue_date"),
            workspace_status.get("latest_snapshot_date"),
            workspace_status.get("active_dataset_activated_at"),
            _latest_iso(connector_success_times),
        ]
    )

    return {
        "company_id": company_id,
        "workspace_status": workspace_status,
        "freshness": {
            "data_state": workspace_status.get("data_state"),
            "data_state_reason": workspace_status.get("data_state_reason"),
            "refresh_required": workspace_status.get("data_state") in {"stale_data", "no_data"},
            "latest_live_signal_at": latest_live_signal_at,
            "latest_dataset_activated_at": workspace_status.get("active_dataset_activated_at"),
            "latest_daily_revenue_date": workspace_status.get("latest_daily_revenue_date"),
            "latest_snapshot_date": workspace_status.get("latest_snapshot_date"),
            "data_coverage_days": workspace_status.get("data_coverage_days"),
        },
        "active_dataset": {
            "version_id": workspace_status.get("active_dataset_version_id"),
            "version_label": workspace_status.get("active_dataset_version_label"),
            "source_name": workspace_status.get("active_dataset_source_name"),
            "trust_status": workspace_status.get("active_dataset_trust_status"),
            "decision_ready": workspace_status.get("active_dataset_decision_ready"),
            "quality_report": active_quality_report,
        },
        "connectors": {
            "total": len(serialized_connectors),
            "healthy": healthy,
            "degraded": degraded,
            "failed": failed,
            "attention_required": attention_required,
            "last_successful_sync_at": _latest_iso(connector_success_times),
            "latest_failure_at": _latest_iso(connector_failure_times),
            "items": serialized_connectors,
        },
        "governance": {
            "pending_approvals": pending_approvals,
            "open_alerts": open_alerts,
        },
    }


@router.get("/trust-report")
def data_trust_report(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    company_id = current_user.company_id
    version_service = DatasetVersionService(db)
    active_version = version_service.get_active_version(company_id=company_id)
    return {
        "company_id": company_id,
        "active_dataset": (
            version_service.get_quality_report(company_id=company_id, version_id=active_version.id)
            if active_version is not None
            else None
        ),
    }
