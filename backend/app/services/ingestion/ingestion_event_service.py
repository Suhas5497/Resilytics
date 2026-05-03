from __future__ import annotations

from datetime import datetime, timezone
import json
import uuid
from typing import Any, Dict

from sqlalchemy.orm import Session

from app.models.fact_ingestion_event import FactIngestionEvent
from app.services.async_job_service import AsyncJobService
from app.services.streaming.event_stream_service import EventStreamService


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


class IngestionEventService:
    MODEL_VERSION = "INGEST_EVENT_v1"

    def __init__(self, db: Session):
        self.db = db

    def publish_event(
        self,
        *,
        company_id: int,
        source_name: str,
        event_type: str,
        payload: Dict[str, Any] | None,
        trigger_pipeline: bool = True,
    ) -> Dict[str, Any]:
        event_id = uuid.uuid4().hex
        source = (source_name or "unknown").strip()[:120] or "unknown"
        normalized_event_type = (event_type or "ingestion.received").strip()[:80] or "ingestion.received"
        normalized_payload = payload or {}
        row = FactIngestionEvent(
            event_id=event_id,
            company_id=company_id,
            source_name=source,
            event_type=normalized_event_type,
            status="received",
            payload_json=json.dumps(normalized_payload, sort_keys=True),
        )
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)

        stream_result = EventStreamService.publish_ingestion_event(
            company_id=company_id,
            source_name=source,
            event_type=normalized_event_type,
            payload=normalized_payload,
        )

        pipeline_job = None
        should_fallback_pipeline = (
            trigger_pipeline
            and EventStreamService.enabled()
            and EventStreamService.requires_fallback(stream_result)
        )

        if trigger_pipeline and (not EventStreamService.enabled() or should_fallback_pipeline):
            try:
                pipeline_job = AsyncJobService(self.db).submit_warehouse_pipeline(
                    company_id=company_id,
                    dataset=str(normalized_payload.get("dataset", "sales_batches")),
                    source_type=str(normalized_payload.get("source_type", "csv")),
                    include_ingestion=bool(normalized_payload.get("include_ingestion", True)),
                    submitted_by="ingestion:event",
                )
                row.status = "queued"
                row.processed_at = datetime.now(timezone.utc)
                self.db.commit()
            except Exception as exc:  # noqa: BLE001
                row.status = "failed"
                row.error_message = str(exc)
                row.processed_at = datetime.now(timezone.utc)
                self.db.commit()
        elif trigger_pipeline and EventStreamService.enabled():
            row.status = "queued"
            row.processed_at = datetime.now(timezone.utc)
            self.db.commit()

        return {
            "event_id": row.event_id,
            "company_id": company_id,
            "source_name": row.source_name,
            "event_type": row.event_type,
            "status": row.status,
            "payload": normalized_payload,
            "pipeline_job": pipeline_job,
            "stream": stream_result,
            "created_at": str(row.created_at) if row.created_at else None,
            "processed_at": str(row.processed_at) if row.processed_at else None,
        }

    def list_events(self, *, company_id: int, limit: int = 50) -> Dict[str, Any]:
        rows = (
            self.db.query(FactIngestionEvent)
            .filter(FactIngestionEvent.company_id == company_id)
            .order_by(FactIngestionEvent.created_at.desc())
            .limit(max(1, min(limit, 500)))
            .all()
        )
        return {
            "company_id": company_id,
            "items": [
                {
                    "event_id": row.event_id,
                    "source_name": row.source_name,
                    "event_type": row.event_type,
                    "status": row.status,
                    "payload": _safe_json_loads(row.payload_json, {}),
                    "error_message": row.error_message,
                    "created_at": str(row.created_at) if row.created_at else None,
                    "processed_at": str(row.processed_at) if row.processed_at else None,
                }
                for row in rows
            ],
        }
