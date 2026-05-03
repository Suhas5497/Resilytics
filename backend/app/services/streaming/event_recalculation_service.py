from __future__ import annotations

from typing import Any, Dict

from sqlalchemy.orm import Session

from app.services.async_job_service import AsyncJobService
from app.services.streaming.event_stream_service import EventStreamService


class EventRecalculationService:
    @staticmethod
    def request_data_refresh(
        *,
        db: Session,
        company_id: int,
        trigger: str,
        payload: Dict[str, Any] | None = None,
        submitted_by: str = "stream:fallback:data_refresh",
    ) -> Dict[str, Any]:
        normalized_payload = payload or {}
        stream = EventStreamService.publish_data_refresh(
            company_id=company_id,
            trigger=trigger,
            payload=normalized_payload,
        )
        fallback_job = None
        if EventStreamService.requires_fallback(stream):
            fallback_job = AsyncJobService(db).submit_warehouse_pipeline(
                company_id=company_id,
                dataset=str(normalized_payload.get("dataset") or "sales_batches"),
                source_type=str(normalized_payload.get("source_type") or "stream"),
                include_ingestion=bool(normalized_payload.get("include_ingestion", False)),
                submitted_by=submitted_by,
            )
        return {
            "stream": stream,
            "fallback_job": fallback_job,
            "fallback_used": fallback_job is not None,
        }

    @staticmethod
    def request_intelligence_recompute(
        *,
        db: Session,
        company_id: int,
        reason: str,
        payload: Dict[str, Any] | None = None,
        submitted_by: str = "stream:fallback:intelligence",
    ) -> Dict[str, Any]:
        normalized_payload = payload or {}
        stream = EventStreamService.publish_intelligence_recompute(
            company_id=company_id,
            reason=reason,
            payload=normalized_payload,
        )
        fallback_job = None
        if EventStreamService.requires_fallback(stream):
            fallback_job = AsyncJobService(db).submit_intelligence_recompute(
                company_id=company_id,
                reason=reason,
                payload=normalized_payload,
                submitted_by=submitted_by,
            )
        return {
            "stream": stream,
            "fallback_job": fallback_job,
            "fallback_used": fallback_job is not None,
        }
