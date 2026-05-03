from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict

from sqlalchemy import text

from app.database import SessionLocal, engine
from app.models.fact_async_job import FactAsyncJob
from app.models.fact_connector_health import FactConnectorHealth
from app.models.fact_ingestion_run import FactIngestionRun
from app.models.fact_stream_dlq import FactStreamDlq
from app.security_controls import security_controls
from app.services.assistant.assistant_metrics_service import AssistantMetricsService
from app.services.streaming.event_stream_service import EventStreamService


class MonitoringService:
    STARTED_AT = datetime.now(timezone.utc)

    @classmethod
    def live(cls) -> Dict:
        uptime = (datetime.now(timezone.utc) - cls.STARTED_AT).total_seconds()
        return {
            "status": "ok",
            "service": "resilytics-backend",
            "started_at": cls.STARTED_AT.isoformat(),
            "uptime_seconds": round(uptime, 2),
        }

    @staticmethod
    def ready(include_error_detail: bool = False) -> Dict:
        ready = True
        db_error = None
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
        except Exception as exc:  # noqa: BLE001
            ready = False
            db_error = str(exc)

        error_value = None
        if not ready:
            error_value = db_error if include_error_detail else "database_unavailable"

        return {
            "ready": ready,
            "database": {"ok": ready, "error": error_value},
        }

    @staticmethod
    def metrics() -> Dict:
        queue = {"queued": 0, "running": 0, "failed": 0}
        ingestion = {"running": 0, "failed": 0}
        streaming = {"dlq": 0}
        connectors = {"healthy": 0, "degraded": 0, "failed": 0}
        database_metrics = {"ok": True, "error": None}
        db = None
        try:
            db = SessionLocal()
            queue["queued"] = int(
                db.query(FactAsyncJob).filter(FactAsyncJob.status == "queued").count()
            )
            queue["running"] = int(
                db.query(FactAsyncJob).filter(FactAsyncJob.status == "running").count()
            )
            queue["failed"] = int(
                db.query(FactAsyncJob).filter(FactAsyncJob.status == "failed").count()
            )
            ingestion["running"] = int(
                db.query(FactIngestionRun).filter(FactIngestionRun.status == "running").count()
            )
            ingestion["failed"] = int(
                db.query(FactIngestionRun).filter(FactIngestionRun.status == "failed").count()
            )
            streaming["dlq"] = int(db.query(FactStreamDlq).count())
            connectors["healthy"] = int(
                db.query(FactConnectorHealth).filter(FactConnectorHealth.status == "healthy").count()
            )
            connectors["degraded"] = int(
                db.query(FactConnectorHealth).filter(FactConnectorHealth.status == "degraded").count()
            )
            connectors["failed"] = int(
                db.query(FactConnectorHealth).filter(FactConnectorHealth.status == "failed").count()
            )
        except Exception as exc:  # noqa: BLE001
            database_metrics = {"ok": False, "error": str(exc)}
        finally:
            if db is not None:
                db.close()
        stream_status = EventStreamService.status()

        return {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "security": security_controls.snapshot(),
            "assistant": AssistantMetricsService.snapshot(),
            "database_metrics": database_metrics,
            "queue": queue,
            "ingestion": ingestion,
            "streaming": {
                **streaming,
                "status": stream_status,
                "backlog_proxy": {
                    "dlq": streaming["dlq"],
                    "retry_events": stream_status.get("telemetry", {}).get("backlog_proxy", {}).get("retry_events", 0),
                },
            },
            "connectors": connectors,
            "uptime_seconds": round(
                (datetime.now(timezone.utc) - MonitoringService.STARTED_AT).total_seconds(),
                2,
            ),
        }
