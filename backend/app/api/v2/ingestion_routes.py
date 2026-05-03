from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import get_current_user, require_admin
from app.database import get_db
from app.security import require_internal_api_key
from app.services.async_job_service import AsyncJobService
from app.services.ingestion.connector_ingestion_service import ConnectorIngestionService
from app.services.ingestion.ingestion_event_service import IngestionEventService

router = APIRouter(prefix="/ingestion", tags=["Ingestion v2"])


class IngestionEventRequest(BaseModel):
    source_name: str = Field(default="unknown", min_length=2, max_length=120)
    event_type: str = Field(default="ingestion.received", min_length=3, max_length=80)
    payload: Dict[str, Any] = Field(default_factory=dict)
    trigger_pipeline: bool = True


class ConnectorSchemaDetectRequest(BaseModel):
    connector_type: str = Field(min_length=2, max_length=40)
    config: Dict[str, Any] = Field(default_factory=dict)


class ConnectorRunRequest(BaseModel):
    connector_type: str = Field(min_length=2, max_length=40)
    source_name: str = Field(default="connector_source", min_length=2, max_length=120)
    config: Dict[str, Any] = Field(default_factory=dict)
    refresh_warehouse: bool = True


@router.post("/events")
def publish_ingestion_event(
    payload: IngestionEventRequest,
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
    _auth: None = Depends(require_internal_api_key),
):
    return IngestionEventService(db).publish_event(
        company_id=current_user.company_id,
        source_name=payload.source_name,
        event_type=payload.event_type,
        payload=payload.payload,
        trigger_pipeline=payload.trigger_pipeline,
    )


@router.get("/events")
def list_ingestion_events(
    limit: int = Query(default=50, ge=1, le=500),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return IngestionEventService(db).list_events(
        company_id=current_user.company_id,
        limit=limit,
    )


@router.post("/connectors/detect-schema")
def detect_connector_schema(
    payload: ConnectorSchemaDetectRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    service = ConnectorIngestionService(db)
    try:
        result = service.detect_schema(
            connector_type=payload.connector_type,
            config=payload.config,
        )
        return {"company_id": current_user.company_id, **result}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/connectors/run")
def run_connector_ingestion(
    payload: ConnectorRunRequest,
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
    _auth: None = Depends(require_internal_api_key),
):
    try:
        return AsyncJobService(db).submit_connector_ingestion(
            company_id=current_user.company_id,
            connector_type=payload.connector_type,
            config=payload.config,
            source_name=payload.source_name,
            refresh_warehouse=payload.refresh_warehouse,
            submitted_by=f"user:{current_user.id}",
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
