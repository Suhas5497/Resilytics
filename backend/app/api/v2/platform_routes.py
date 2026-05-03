from __future__ import annotations

import os

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import get_current_user, require_admin
from app.database import get_db
from app.models.fact_stream_dlq import FactStreamDlq
from app.security import require_internal_api_key
from app.services.platform.mart_refresh_service import MartRefreshService
from app.services.platform.redis_cache_service import RedisCacheService
from app.services.streaming.event_stream_service import EventStreamService
from app.services.warehouse.duckdb_warehouse_service import DuckDBWarehouseService

router = APIRouter(prefix="/platform", tags=["Platform v2"])


class WarehouseQueryRequest(BaseModel):
    sql: str = Field(min_length=12, max_length=8000)
    max_rows: int = Field(default=500, ge=1, le=2000)


@router.post("/marts/refresh")
def refresh_marts(
    concurrent: bool = Query(default=False),
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
    _auth: None = Depends(require_internal_api_key),
):
    result = MartRefreshService(db).refresh(
        concurrent=concurrent,
        company_id=current_user.company_id,
    )
    result["requested_by_user_id"] = current_user.id
    result["company_id"] = current_user.company_id
    return result


@router.post("/cache/invalidate")
def invalidate_cache(
    prefix: str = Query(default="resilytics:v2:"),
    current_user=Depends(require_admin),
    _auth: None = Depends(require_internal_api_key),
):
    removed = RedisCacheService.delete_prefix(prefix)
    return {
        "company_id": current_user.company_id,
        "prefix": prefix,
        "removed_keys": removed,
    }


@router.get("/cache/status")
def cache_status(current_user=Depends(get_current_user)):
    # Non-sensitive lightweight status endpoint.
    return {
        "company_id": current_user.company_id,
        "redis_configured": bool(os.getenv("REDIS_URL")),
        "cache_key_prefix": f"resilytics:v2:c{current_user.company_id}:",
    }


@router.get("/stream/status")
def stream_status(current_user=Depends(get_current_user)):
    return {"company_id": current_user.company_id, **EventStreamService.status()}


@router.get("/stream/dlq")
def stream_dlq(
    limit: int = Query(default=100, ge=1, le=1000),
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
    _auth: None = Depends(require_internal_api_key),
):
    rows = (
        db.query(FactStreamDlq)
        .filter(
            (FactStreamDlq.company_id == current_user.company_id)
            | (FactStreamDlq.company_id.is_(None))
        )
        .order_by(FactStreamDlq.created_at.desc())
        .limit(limit)
        .all()
    )
    return {
        "company_id": current_user.company_id,
        "items": [
            {
                "id": int(row.id),
                "topic": row.topic,
                "event_id": row.event_id,
                "event_type": row.event_type,
                "error_message": row.error_message,
                "retry_count": int(row.retry_count or 0),
                "source_service": row.source_service,
                "created_at": str(row.created_at) if row.created_at else None,
            }
            for row in rows
        ],
    }


@router.get("/warehouse/status")
def warehouse_status(current_user=Depends(get_current_user)):
    return {
        "company_id": current_user.company_id,
        **DuckDBWarehouseService.status(),
    }


@router.post("/warehouse/sync")
def warehouse_sync(
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
    _auth: None = Depends(require_internal_api_key),
):
    result = DuckDBWarehouseService(db).sync_company(company_id=current_user.company_id)
    result["requested_by_user_id"] = current_user.id
    return result


@router.post("/warehouse/query")
def warehouse_query(
    payload: WarehouseQueryRequest,
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
    _auth: None = Depends(require_internal_api_key),
):
    try:
        result = DuckDBWarehouseService(db).query(
            sql=payload.sql,
            max_rows=payload.max_rows,
            company_id=current_user.company_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    result["company_id"] = current_user.company_id
    result["query_user_id"] = current_user.id
    return result
