from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.models.fact_async_job import FactAsyncJob
from app.services.async_job_service import AsyncJobService
from app.services.intelligence.composite_intelligence_service import CompositeIntelligenceService
from app.services.pipeline.instant_insight_pipeline_service import InstantInsightPipelineService
from app.services.platform.mart_refresh_service import MartRefreshService
from app.services.streaming.event_recalculation_service import EventRecalculationService
from app.services.streaming.event_stream_service import EventStreamService
from app.services.warehouse.aggregation_service import recompute_daily_revenue
from app.services.warehouse.duckdb_warehouse_service import DuckDBWarehouseService
from app.services.warehouse.ingestion_service import ingest_sales_csv_folder
from app.services.warehouse.kpi_snapshot_service import generate_kpi_snapshot
from app.workers._job_runtime import run_job


def _execute_warehouse(
    *,
    db: Session,
    row: FactAsyncJob,
    payload: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    dataset = str(payload.get("dataset") or "sales_batches")
    source_type = str(payload.get("source_type") or "csv")
    include_ingestion = bool(payload.get("include_ingestion", False))
    result: dict[str, Any] = {}

    if include_ingestion:
        dataset_dir = AsyncJobService.resolve_dataset_dir(dataset)
        if dataset_dir is None:
            raise ValueError(f"Dataset folder '{dataset}' not found.")
        result["ingestion"] = ingest_sales_csv_folder(
            db=db,
            company_id=int(row.company_id),
            folder_path=str(dataset_dir),
            source_type=source_type,
        )

    result["daily_aggregation"] = recompute_daily_revenue(db, int(row.company_id))
    result["kpi_snapshot"] = generate_kpi_snapshot(db, int(row.company_id))
    result["analytics_warehouse_sync"] = DuckDBWarehouseService(db).sync_company(company_id=int(row.company_id))
    result["instant_insight"] = InstantInsightPipelineService(db).run(
        company_id=int(row.company_id),
        reason="warehouse_pipeline_completed",
    )
    result["stream"] = EventStreamService.publish_analytics_update(
        company_id=int(row.company_id),
        update_type="analytics.warehouse.refreshed",
        payload={
            "dataset": dataset,
            "source_type": source_type,
            "include_ingestion": include_ingestion,
        },
    )
    result["intelligence_recompute_event"] = EventRecalculationService.request_intelligence_recompute(
        db=db,
        company_id=int(row.company_id),
        reason="warehouse_pipeline_completed",
        payload={"dataset": dataset, "source_type": source_type},
        submitted_by="warehouse-pipeline:fallback",
    )
    return result, None


def _execute_intelligence_recompute(
    *,
    db: Session,
    row: FactAsyncJob,
    payload: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    reason = str(payload.get("reason") or "async_job")
    recompute_payload = payload.get("payload") or {}
    intelligence = CompositeIntelligenceService(db).compute(company_id=int(row.company_id), persist=True)
    marts = MartRefreshService(db).refresh(concurrent=False, company_id=int(row.company_id))
    update = EventStreamService.publish_analytics_update(
        company_id=int(row.company_id),
        update_type="analytics.intelligence.recomputed",
        payload={
            "reason": reason,
            "payload": recompute_payload,
            "snapshot_date": intelligence.get("snapshot_date"),
            "composite_intelligence_score": (intelligence.get("metrics") or {}).get("composite_intelligence_score"),
        },
    )
    return {
        "reason": reason,
        "payload": recompute_payload,
        "intelligence": intelligence,
        "mart_refresh": marts,
        "analytics_update": update,
    }, None


def execute_warehouse_pipeline(job_id: str) -> dict[str, Any]:
    return run_job(job_id=job_id, expected_job_type="warehouse_pipeline", executor=_execute_warehouse)


def execute_intelligence_recompute(job_id: str) -> dict[str, Any]:
    return run_job(
        job_id=job_id,
        expected_job_type="intelligence_recompute",
        executor=_execute_intelligence_recompute,
    )
