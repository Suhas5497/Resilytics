from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.models.fact_async_job import FactAsyncJob
from app.services.async_job_service import AsyncJobService
from app.services.ingestion.connector_ingestion_service import ConnectorIngestionService
from app.services.platform.secret_manager import redact_secret_text
from app.services.shopify_apps_marketplace_service import ShopifyAppsMarketplaceService
from app.workers._job_runtime import run_job


def _execute_connector_ingestion(
    *,
    db: Session,
    row: FactAsyncJob,
    payload: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    result = ConnectorIngestionService(db).run_ingestion(
        company_id=int(row.company_id),
        connector_type=str(payload.get("connector_type") or ""),
        config=payload.get("config") or {},
        source_name=str(payload.get("source_name") or "connector_source"),
        connector_registry_id=payload.get("connector_registry_id"),
        refresh_warehouse=bool(payload.get("refresh_warehouse", True)),
    )
    ingestion_payload = result.get("ingestion") or {}
    ingestion_run_id = ingestion_payload.get("ingestion_run_id")
    result_ref = None
    if ingestion_run_id is not None:
        result_ref = {"type": "ingestion_run", "ingestion_run_id": int(ingestion_run_id)}
    return result, result_ref


def _execute_shopify_marketplace(
    *,
    db: Session,
    row: FactAsyncJob,
    payload: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    dataset = str(payload.get("dataset") or "shopify_apps")
    dataset_dir = AsyncJobService.resolve_dataset_dir(dataset)
    if dataset_dir is None:
        raise ValueError(f"Dataset folder '{dataset}' not found.")

    result = ShopifyAppsMarketplaceService(db).ingest_dataset(
        company_id=int(row.company_id),
        dataset_dir=str(dataset_dir),
        include_reviews=bool(payload.get("include_reviews", False)),
        reviews_chunk_size=int(payload.get("reviews_chunk_size") or 50000),
        max_review_rows=payload.get("max_review_rows"),
    )
    if "error" in result:
        raise ValueError(redact_secret_text(str(result["error"])) or "Shopify marketplace ingestion failed.")
    return result, None


def execute_connector_ingestion(job_id: str) -> dict[str, Any]:
    return run_job(job_id=job_id, expected_job_type="connector_ingestion", executor=_execute_connector_ingestion)


def execute_shopify_marketplace_ingestion(job_id: str) -> dict[str, Any]:
    return run_job(
        job_id=job_id,
        expected_job_type="shopify_marketplace_ingestion",
        executor=_execute_shopify_marketplace,
    )
