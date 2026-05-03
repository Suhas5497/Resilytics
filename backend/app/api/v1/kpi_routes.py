from io import BytesIO
from datetime import datetime, timezone
import math

from fastapi import APIRouter, Depends, Query, HTTPException, UploadFile, File, Form
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
import pandas as pd
from pathlib import Path
import json

from app.auth import get_current_user, require_admin
from app.database import get_db
from app.models.fact_ingestion_issue import FactIngestionIssue
from app.models.fact_ingestion_run import FactIngestionRun
from app.models.fact_daily_revenue import FactDailyRevenue
from app.models.fact_decision_log import FactDecisionLog
from app.models.fact_dataset_version import FactDatasetVersion
from app.models.fact_kpi_snapshot import FactKpiSnapshot
from app.models.fact_model_drift import FactModelDrift
from app.models.fact_model_weight import FactModelWeight
from app.models.fact_sales import FactSales
from app.security import require_internal_api_key
from app.services.alerting.alert_service import AlertService
from app.services.async_job_service import AsyncJobService
from app.services.intelligence.hierarchical_risk_service import HierarchicalRiskService
from app.services.intelligence.rdi_explain_service import RdiExplainService
from app.services.kpi_engine import KPIEngine
from app.services.feature_store.feature_builder import CompanySchemaAdapter
from app.services.onboarding.workspace_onboarding_service import WorkspaceOnboardingService
from app.services.onboarding.upload_workflow_service import UploadWorkflowError, UploadWorkflowService
from app.services.warehouse.dataset_version_service import DatasetVersionService
from app.services.warehouse.aggregation_service import recompute_daily_revenue
from app.services.warehouse.ingestion_service import (
    ingest_sales_csv_folder,
    ingest_sales_dataframe,
)
from app.services.warehouse.kpi_snapshot_service import generate_kpi_snapshot
from app.services.warehouse.snapshot_drift_service import compare_latest_snapshots

router = APIRouter(prefix="/kpi", tags=["KPI"])


def _template_dataframe() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "Order Date": "2026-01-01 10:30:00",
                "Product": "SKU-ALPHA",
                "Quantity Ordered": 3,
                "Price Each": 120.5,
                "Sales": 361.5,
                "Margin": 90.38,
                "Discount Rate": 0.05,
                "Marketing Spend": 25.0,
                "City": "New York",
                "channel": "online",
                "currency": "USD",
                "customer_id": "CUST-1001",
            },
            {
                "Order Date": "2026-01-03 14:15:00",
                "Product": "SKU-BETA",
                "Quantity Ordered": 1,
                "Price Each": 450.0,
                "Sales": 450.0,
                "Margin": 112.5,
                "Discount Rate": 0.0,
                "Marketing Spend": 40.0,
                "City": "San Francisco",
                "channel": "retail",
                "currency": "USD",
                "customer_id": "CUST-1002",
            },
        ]
    )


def _json_safe(value):
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        return {str(key): _json_safe(val) for key, val in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_safe(item) for item in value]
    if isinstance(value, pd.Timestamp):
        return value.isoformat()

    # Handle pandas/numpy scalar values.
    if hasattr(value, "item"):
        try:
            return _json_safe(value.item())
        except Exception:  # noqa: BLE001
            pass

    try:
        if pd.isna(value):
            return None
    except Exception:  # noqa: BLE001
        pass
    return value


def _read_uploaded_dataframe(filename: str, raw_bytes: bytes) -> tuple[pd.DataFrame, str]:
    lower_name = filename.lower()
    if lower_name.endswith(".csv"):
        try:
            return pd.read_csv(BytesIO(raw_bytes), low_memory=False), "csv"
        except UnicodeDecodeError:
            return pd.read_csv(BytesIO(raw_bytes), encoding="latin-1", low_memory=False), "csv"

    if lower_name.endswith(".xlsx") or lower_name.endswith(".xls"):
        return pd.read_excel(BytesIO(raw_bytes), sheet_name=0), "excel"

    raise ValueError("Unsupported file type. Upload .csv, .xlsx, or .xls.")


def _ingestion_source_type(detected_format: str) -> str:
    return "upload_csv" if str(detected_format).lower() == "csv" else "upload_excel"


def _extract_version_mapping(version: FactDatasetVersion) -> dict | None:
    if not version.quality_report_json:
        return None
    try:
        payload = json.loads(version.quality_report_json)
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(payload, dict):
        return None
    mapping = payload.get("applied_mapping")
    return mapping if isinstance(mapping, dict) else None


def _persist_upload_mapping(*, db: Session, company_id: int, detected_format: str, applied_mapping: dict | None) -> None:
    if not applied_mapping:
        return
    for source_key in {"csv", _ingestion_source_type(detected_format)}:
        CompanySchemaAdapter.register(
            company_id=company_id,
            source_type=source_key,
            canonical_to_raw_mapping=applied_mapping,
            db=db,
        )


def _reset_company_dataset(db: Session, company_id: int) -> dict:
    """
    Replace-mode reset: keep dimensions and audit history, clear analytical fact layers
    so the next upload becomes the active dataset for dashboards.
    """
    deleted = {
        "fact_decision_log": db.query(FactDecisionLog)
        .filter(FactDecisionLog.company_id == company_id)
        .delete(synchronize_session=False),
        "fact_model_drift": db.query(FactModelDrift)
        .filter(FactModelDrift.company_id == company_id)
        .delete(synchronize_session=False),
        "fact_kpi_snapshot": db.query(FactKpiSnapshot)
        .filter(FactKpiSnapshot.company_id == company_id)
        .delete(synchronize_session=False),
        "fact_model_weight": db.query(FactModelWeight)
        .filter(FactModelWeight.company_id == company_id)
        .delete(synchronize_session=False),
        "fact_daily_revenue": db.query(FactDailyRevenue)
        .filter(FactDailyRevenue.company_id == company_id)
        .delete(synchronize_session=False),
        "fact_sales": db.query(FactSales)
        .filter(FactSales.company_id == company_id)
        .delete(synchronize_session=False),
    }
    db.commit()
    deleted["dataset_reset"] = True
    return deleted


def _restore_from_active_dataset_version(
    *,
    db: Session,
    company_id: int,
    active_version: FactDatasetVersion | None,
) -> dict | None:
    if active_version is None or not active_version.file_payload:
        return None

    source_name = active_version.source_name or f"dataset_version_{active_version.id}.{active_version.source_format or 'csv'}"
    df, detected_format = _read_uploaded_dataframe(source_name, bytes(active_version.file_payload))
    applied_mapping = _extract_version_mapping(active_version)

    _reset_company_dataset(db=db, company_id=company_id)
    ingestion_result = ingest_sales_dataframe(
        db=db,
        company_id=company_id,
        df=df,
        source_type=_ingestion_source_type(detected_format),
        source_name=f"{source_name} (rollback)",
        dataset_version_id=active_version.id,
        mapping_override=applied_mapping,
    )
    recompute_daily_revenue(db, company_id)
    generate_kpi_snapshot(db, company_id)

    ingestion_run_id = int(_to_float((ingestion_result or {}).get("ingestion_run_id", 0.0)))
    if ingestion_run_id > 0:
        (
            db.query(FactSales)
            .filter(
                FactSales.company_id == company_id,
                FactSales.ingestion_run_id == ingestion_run_id,
            )
            .update({"dataset_version_id": active_version.id}, synchronize_session=False)
        )
        db.commit()

    return {
        "dataset_version_id": active_version.id,
        "dataset_version_label": active_version.version_label,
        "rows_restored": int(len(df)),
        "detected_format": detected_format,
    }


def _backup_company_dataset(*, db: Session, company_id: int) -> dict:
    """
    Lightweight rollback checkpoint for activation flow.
    We persist only active dataset version reference and use its stored payload
    for full restore if activation fails.
    """
    active_version = DatasetVersionService(db).get_active_version(company_id=company_id)
    return {
        "active_version_id": int(active_version.id) if active_version is not None else None,
    }


def _restore_company_dataset(*, db: Session, company_id: int, backup_payload: dict) -> dict:
    active_version_id = (backup_payload or {}).get("active_version_id")
    if active_version_id is None:
        raise ValueError("No active dataset version available for rollback.")

    version_service = DatasetVersionService(db)
    active_version = version_service.get_version(
        company_id=company_id,
        version_id=int(active_version_id),
    )
    if active_version is None:
        raise ValueError(f"Rollback dataset version {active_version_id} not found.")

    restored = _restore_from_active_dataset_version(
        db=db,
        company_id=company_id,
        active_version=active_version,
    )
    if restored is None:
        raise ValueError("Rollback failed: active dataset payload is unavailable.")

    # Ensure the restored version is explicitly marked active again.
    version_service.set_active_version(company_id=company_id, version_id=active_version.id)
    return restored


def _to_float(value: object, fallback: float = 0.0) -> float:
    if isinstance(value, bool):
        return float(int(value))
    if isinstance(value, (int, float)):
        numeric = float(value)
        return numeric if math.isfinite(numeric) else fallback
    if isinstance(value, str):
        try:
            numeric = float(value.strip())
            return numeric if math.isfinite(numeric) else fallback
        except ValueError:
            return fallback
    return fallback


def _extract_upload_date_range(df: pd.DataFrame) -> dict | None:
    candidate_columns = [
        column
        for column in df.columns
        if any(token in str(column).strip().lower() for token in ("date", "time", "timestamp"))
    ]
    for column in candidate_columns:
        try:
            parsed = pd.to_datetime(df[column], errors="coerce", format="mixed")
        except TypeError:
            parsed = pd.to_datetime(df[column], errors="coerce")
        valid = parsed.dropna()
        if valid.empty:
            continue
        return {
            "field": str(column),
            "start": valid.min().isoformat(),
            "end": valid.max().isoformat(),
        }
    return None


def _build_company_comparison_profile(db: Session, company_id: int) -> dict:
    kpi = KPIEngine(db)
    snapshot = kpi.revenue_snapshot(company_id=company_id) or {}
    growth = kpi.growth_metrics(company_id=company_id) or {}
    monthly = kpi.monthly_trend(company_id=company_id) or []
    risk = HierarchicalRiskService(kpi).compute(company_id=company_id) or {}
    explain = RdiExplainService(db).explain(company_id=company_id) or {}

    last_month = monthly[-1] if monthly else {}
    last_month_label = None
    if last_month.get("year") is not None and last_month.get("month") is not None:
        last_month_label = f"{int(last_month['year'])}-{int(last_month['month']):02d}"

    metrics = {
        "total_revenue": round(_to_float(snapshot.get("total_revenue", 0.0)), 4),
        "total_orders": round(_to_float(snapshot.get("total_orders", 0.0)), 4),
        "average_order_value": round(_to_float(snapshot.get("average_order_value", 0.0)), 4),
        "average_monthly_growth": round(_to_float(growth.get("average_monthly_growth", 0.0)), 4),
        "growth_std_dev": round(_to_float(growth.get("growth_std_dev", 0.0)), 4),
        "positive_growth_month_ratio_percent": round(
            _to_float(growth.get("positive_growth_month_ratio_percent", 0.0)), 4
        ),
        "rdi_score": round(_to_float(explain.get("rdi_score", 0.0)), 4),
        "structural_risk_index": round(_to_float(risk.get("structural_risk_index", 0.0)), 4),
        "operational_risk_index": round(_to_float(risk.get("operational_risk_index", 0.0)), 4),
        "concentration_risk_index": round(_to_float(risk.get("concentration_risk_index", 0.0)), 4),
        "growth_fragility_index": round(_to_float(risk.get("growth_fragility_index", 0.0)), 4),
        "portfolio_risk_index": round(_to_float(risk.get("portfolio_risk_index", 0.0)), 4),
        "latest_month_revenue": round(_to_float(last_month.get("revenue", 0.0)), 4),
        "latest_month_orders": round(_to_float(last_month.get("orders", 0.0)), 4),
    }
    return {
        "schema_version": "RESILYTICS_COMPARISON_PROFILE_v1",
        "company_id": company_id,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "latest_month": last_month_label,
        "metrics": metrics,
        "risk_contribution_percent": explain.get("component_contribution_percent", {}),
    }


def _compute_profile_comparison(previous_profile: dict, current_profile: dict) -> dict:
    previous_metrics = previous_profile.get("metrics", {}) if isinstance(previous_profile, dict) else {}
    current_metrics = current_profile.get("metrics", {}) if isinstance(current_profile, dict) else {}
    metric_keys = sorted(set(previous_metrics.keys()) | set(current_metrics.keys()))

    comparison_rows = []
    for key in metric_keys:
        previous_value = _to_float(previous_metrics.get(key, 0.0))
        current_value = _to_float(current_metrics.get(key, 0.0))
        delta = current_value - previous_value
        pct_delta = ((delta / previous_value) * 100.0) if previous_value != 0 else None
        comparison_rows.append(
            {
                "metric": key,
                "previous_value": round(previous_value, 4),
                "current_value": round(current_value, 4),
                "delta": round(delta, 4),
                "delta_percent": round(pct_delta, 4) if pct_delta is not None and math.isfinite(pct_delta) else None,
            }
        )

    return {
        "baseline_generated_at": previous_profile.get("generated_at") if isinstance(previous_profile, dict) else None,
        "current_generated_at": current_profile.get("generated_at") if isinstance(current_profile, dict) else None,
        "metrics_compared": len(comparison_rows),
        "comparison": comparison_rows,
    }


def _parse_baseline_profile(filename: str, raw_bytes: bytes) -> dict:
    if not filename.lower().endswith(".json"):
        raise ValueError("Baseline profile must be a .json file.")
    try:
        payload = json.loads(raw_bytes.decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"Invalid baseline JSON: {exc}")
    if not isinstance(payload, dict):
        raise ValueError("Baseline profile JSON must be an object.")
    if not isinstance(payload.get("metrics"), dict):
        raise ValueError("Baseline profile missing 'metrics' object.")
    return payload


def _parse_version_profile(version: FactDatasetVersion) -> dict:
    if not version.comparison_package_json:
        raise ValueError("Selected dataset version has no comparison package.")
    try:
        payload = json.loads(version.comparison_package_json)
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"Failed to parse version comparison package: {exc}")
    if not isinstance(payload, dict) or not isinstance(payload.get("metrics"), dict):
        raise ValueError("Stored comparison package is invalid.")
    return payload


# -------------------------------------------------------
# KPI ENDPOINTS
# -------------------------------------------------------
@router.get("/snapshot")
def snapshot(db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    engine = KPIEngine(db)
    return engine.revenue_snapshot(company_id=current_user.company_id)


@router.get("/monthly-trend")
def monthly_trend(
    year: int | None = Query(default=None, ge=2000, le=2100),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    engine = KPIEngine(db)
    return engine.monthly_trend(company_id=current_user.company_id, year=year)


@router.get("/top-products")
def top_products(
    limit: int = Query(default=5, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    engine = KPIEngine(db)
    return engine.top_products(company_id=current_user.company_id, limit=limit)


@router.get("/revenue-by-city")
def revenue_by_city(db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    engine = KPIEngine(db)
    return engine.revenue_by_city(company_id=current_user.company_id)


@router.get("/hourly-distribution")
def hourly_distribution(db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    engine = KPIEngine(db)
    return engine.hourly_distribution(company_id=current_user.company_id)


@router.get("/growth-metrics")
def growth_metrics(db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    engine = KPIEngine(db)
    return engine.growth_metrics(company_id=current_user.company_id)


# -------------------------------------------------------
# WAREHOUSE TEST ENDPOINTS
# -------------------------------------------------------
@router.post("/warehouse/test-ingestion")
def test_warehouse_ingestion(
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
    _auth: None = Depends(require_internal_api_key),
):

    candidate_paths = [
        Path("/code/app/data/resilytics_decision_grade_sales_demo.csv"),  # Docker container
        Path(__file__).resolve().parents[2] / "data" / "resilytics_decision_grade_sales_demo.csv",  # local run
        Path("/code/app/data/sales.csv"),  # Docker container
        Path(__file__).resolve().parents[2] / "data" / "sales.csv",  # local run
    ]
    file_path = next((str(path) for path in candidate_paths if path.exists()), None)

    if not file_path:
        raise HTTPException(
            status_code=400,
            detail="CSV file not found. Expected at /code/app/data/resilytics_decision_grade_sales_demo.csv or backend/app/data/resilytics_decision_grade_sales_demo.csv"
        )

    df = pd.read_csv(file_path)

    result = ingest_sales_dataframe(db, current_user.company_id, df)

    return {
        "message": "Warehouse ingestion completed",
        "company_id": current_user.company_id,
        "csv_path": file_path,
        **result,
    }


@router.post("/warehouse/upload-csv")
@router.post("/warehouse/upload-file")
async def upload_csv_and_analyze(
    analyze: bool = Query(default=True),
    refresh_warehouse: bool = Query(default=True),
    dataset_mode: str = Query(default="replace", pattern="^(replace|append)$"),
    file: UploadFile = File(...),
    mapping_override_json: str | None = Form(default=None),
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
):
    filename = (file.filename or "upload.csv").strip()
    raw_bytes = await file.read()
    await file.close()

    workflow_service = UploadWorkflowService(db)
    try:
        mapping_override = workflow_service.parse_mapping_override(mapping_override_json)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    try:
        return workflow_service.execute_upload(
            company_id=current_user.company_id,
            user_id=current_user.id,
            filename=filename,
            raw_bytes=raw_bytes,
            mapping_override=mapping_override,
            dataset_mode=dataset_mode,
            refresh_warehouse=refresh_warehouse,
            analyze=analyze,
        )
    except UploadWorkflowError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.to_detail())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/warehouse/upload-template")
def download_upload_template(
    format: str = Query(default="csv", pattern="^(csv|xlsx)$"),
    _current_user=Depends(get_current_user),
):
    template_df = _template_dataframe()
    requested = format.strip().lower()

    if requested == "csv":
        payload = template_df.to_csv(index=False).encode("utf-8")
        return StreamingResponse(
            BytesIO(payload),
            media_type="text/csv",
            headers={
                "Content-Disposition": 'attachment; filename="resilytics_upload_template.csv"',
            },
        )

    output = BytesIO()
    template_df.to_excel(output, index=False, sheet_name="sales_data")
    output.seek(0)
    return StreamingResponse(
        output,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": 'attachment; filename="resilytics_upload_template.xlsx"',
        },
    )


@router.get("/warehouse/current-comparison-package")
def download_current_comparison_package(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    package = _build_company_comparison_profile(db=db, company_id=current_user.company_id)
    payload = json.dumps(_json_safe(package), indent=2).encode("utf-8")
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return StreamingResponse(
        BytesIO(payload),
        media_type="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="resilytics_comparison_package_{timestamp}.json"',
        },
    )


@router.get("/warehouse/dataset-versions")
def list_dataset_versions(
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    versions = DatasetVersionService(db).list_versions(
        company_id=current_user.company_id,
        limit=limit,
    )
    return {
        "company_id": current_user.company_id,
        "count": len(versions),
        "items": versions,
    }


@router.delete("/warehouse/dataset-versions/archived")
def clear_archived_dataset_versions(
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
):
    result = DatasetVersionService(db).clear_archived_versions(company_id=current_user.company_id)
    deleted_count = int(result.get("deleted_count") or 0)
    skipped_count = int(result.get("skipped_count") or 0)
    return {
        "message": f"Cleared {deleted_count} archived dataset version(s).",
        "deleted_count": deleted_count,
        "deleted_version_ids": result.get("deleted_version_ids", []),
        "deleted_version_labels": result.get("deleted_version_labels", []),
        "skipped_count": skipped_count,
        "skipped": result.get("skipped", []),
    }


@router.delete("/warehouse/dataset-versions/{version_id}")
def delete_dataset_version(
    version_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
):
    service = DatasetVersionService(db)
    try:
        result = service.delete_version(company_id=current_user.company_id, version_id=version_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if result is None:
        raise HTTPException(status_code=404, detail="Dataset version not found.")

    deleted_label = result.get("deleted_version_label") or f"v-{version_id}"
    return {
        "message": f"Deleted dataset version {deleted_label}.",
        **result,
    }


@router.get("/warehouse/dataset-versions/{version_id}/quality-report")
def get_dataset_version_quality_report(
    version_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    payload = DatasetVersionService(db).get_quality_report(
        company_id=current_user.company_id,
        version_id=version_id,
    )
    if payload is None:
        raise HTTPException(status_code=404, detail="Dataset version not found.")
    return payload


@router.get("/warehouse/dataset-versions/{version_id}/rejection-report")
def download_dataset_version_rejection_report(
    version_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    payload = DatasetVersionService(db).build_rejection_report_csv(
        company_id=current_user.company_id,
        version_id=version_id,
    )
    if payload is None:
        raise HTTPException(status_code=404, detail="Dataset version not found.")
    filename, file_bytes = payload
    return StreamingResponse(
        BytesIO(file_bytes),
        media_type="text/csv",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
        },
    )


@router.post("/warehouse/compare-versions")
def compare_dataset_versions(
    base_version_id: int = Query(..., ge=1),
    target_version_id: int = Query(..., ge=1),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    service = DatasetVersionService(db)
    base_version = service.get_version(company_id=current_user.company_id, version_id=base_version_id)
    target_version = service.get_version(company_id=current_user.company_id, version_id=target_version_id)
    if base_version is None or target_version is None:
        raise HTTPException(status_code=404, detail="One or both dataset versions were not found.")

    try:
        base_profile = _parse_version_profile(base_version)
        target_profile = _parse_version_profile(target_version)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    return {
        "company_id": current_user.company_id,
        "base_version_id": base_version.id,
        "target_version_id": target_version.id,
        "comparison": _compute_profile_comparison(
            previous_profile=base_profile,
            current_profile=target_profile,
        ),
    }


@router.post("/warehouse/dataset-versions/{version_id}/activate")
def activate_dataset_version(
    version_id: int,
    refresh_warehouse: bool = Query(default=True),
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
):
    service = DatasetVersionService(db)
    version = service.get_version(company_id=current_user.company_id, version_id=version_id)
    if version is None:
        raise HTTPException(status_code=404, detail="Dataset version not found.")
    if not version.file_payload:
        raise HTTPException(status_code=400, detail="Dataset version has no stored file payload.")

    source_name = version.source_name or f"dataset_version_{version.id}.{version.source_format or 'csv'}"
    try:
        df, detected_format = _read_uploaded_dataframe(source_name, bytes(version.file_payload))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=f"Failed to parse stored payload: {exc}")
    applied_mapping = _extract_version_mapping(version)

    dataset_backup = _backup_company_dataset(db=db, company_id=current_user.company_id)
    try:
        _reset_company_dataset(db=db, company_id=current_user.company_id)
        ingestion_result = ingest_sales_dataframe(
            db=db,
            company_id=current_user.company_id,
            df=df,
            source_type=_ingestion_source_type(detected_format),
            source_name=source_name,
            dataset_version_id=version.id,
            mapping_override=applied_mapping,
        )
    except Exception as exc:  # noqa: BLE001
        try:
            _restore_company_dataset(
                db=db,
                company_id=current_user.company_id,
                backup_payload=dataset_backup,
            )
        except Exception as restore_exc:  # noqa: BLE001
            raise HTTPException(
                status_code=500,
                detail=(
                    "Activation failed and restore also failed. "
                    f"Activation error: {exc}; restore error: {restore_exc}"
                ),
            )
        raise HTTPException(status_code=400, detail=f"Activation failed: {exc}")

    if refresh_warehouse:
        recompute_daily_revenue(db, current_user.company_id)
        generate_kpi_snapshot(db, current_user.company_id)

    activated = service.set_active_version(company_id=current_user.company_id, version_id=version.id)
    if activated is None:
        raise HTTPException(status_code=500, detail="Failed to activate selected dataset version.")

    alerts_summary = AlertService(db).evaluate_rules(company_id=current_user.company_id, user_id=current_user.id)
    current_profile = _build_company_comparison_profile(db=db, company_id=current_user.company_id)

    return {
        "message": "Dataset version activated successfully.",
        "company_id": current_user.company_id,
        "dataset_version_id": activated.id,
        "dataset_version_label": activated.version_label,
        "rows_received": int(len(df)),
        "ingestion": _json_safe(ingestion_result),
        "comparison_package": _json_safe(current_profile),
        "alerts": _json_safe(alerts_summary),
    }


@router.post("/warehouse/compare-current-with-baseline")
async def compare_current_with_baseline(
    baseline_file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    filename = (baseline_file.filename or "baseline.json").strip()
    raw_bytes = await baseline_file.read()
    await baseline_file.close()
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="Uploaded baseline file is empty.")

    try:
        baseline_profile = _parse_baseline_profile(filename=filename, raw_bytes=raw_bytes)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    current_profile = _build_company_comparison_profile(db=db, company_id=current_user.company_id)
    comparison = _compute_profile_comparison(
        previous_profile=baseline_profile,
        current_profile=current_profile,
    )
    return {
        "message": "Baseline comparison generated against current dataset.",
        "company_id": current_user.company_id,
        "baseline_file_name": filename,
        "baseline_profile": _json_safe(baseline_profile),
        "current_profile": _json_safe(current_profile),
        "comparison": _json_safe(comparison),
    }


@router.post("/warehouse/test-ingestion-folder")
def test_warehouse_ingestion_folder(
    dataset: str = Query(default="sales_batches", pattern="^[a-zA-Z0-9_-]+$"),
    source_type: str = Query(default="csv", min_length=2, max_length=40),
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
    _auth: None = Depends(require_internal_api_key),
):
    if source_type.strip().lower() == "shopify_apps":
        raise HTTPException(
            status_code=400,
            detail=(
                "shopify_apps dataset is now isolated in a dedicated domain. "
                "Use POST /api/v1/shopify/apps/ingest-marketplace instead."
            ),
        )

    candidate_dirs = [
        Path(f"/code/app/data/{dataset}"),  # Docker container
        Path(__file__).resolve().parents[2] / "data" / dataset,  # local run
    ]
    folder = next((path for path in candidate_dirs if path.exists() and path.is_dir()), None)

    if folder is None:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Dataset folder '{dataset}' not found. "
                f"Expected at /code/app/data/{dataset} or backend/app/data/{dataset}"
            ),
        )

    try:
        result = ingest_sales_csv_folder(
            db=db,
            company_id=current_user.company_id,
            folder_path=str(folder),
            source_type=source_type,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    return {
        "message": "Warehouse folder ingestion completed",
        "company_id": current_user.company_id,
        "dataset": dataset,
        **result,
    }


@router.post("/warehouse/recompute-daily")
def test_daily_aggregation(
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
    _auth: None = Depends(require_internal_api_key),
):

    return recompute_daily_revenue(db, current_user.company_id)


@router.post("/warehouse/generate-snapshot")
def generate_snapshot(
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
    _auth: None = Depends(require_internal_api_key),
):

    return generate_kpi_snapshot(db, current_user.company_id)

@router.get("/warehouse/snapshot-drift")
def snapshot_drift(db: Session = Depends(get_db), current_user=Depends(get_current_user)):

    return compare_latest_snapshots(db, current_user.company_id)


@router.post("/warehouse/jobs/run-pipeline")
def run_pipeline_async(
    include_ingestion: bool = Query(default=False),
    dataset: str = Query(default="sales_batches", pattern="^[a-zA-Z0-9_-]+$"),
    source_type: str = Query(default="csv", min_length=2, max_length=40),
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
    _auth: None = Depends(require_internal_api_key),
):
    service = AsyncJobService(db)
    return service.submit_warehouse_pipeline(
        company_id=current_user.company_id,
        dataset=dataset,
        source_type=source_type,
        include_ingestion=include_ingestion,
    )


@router.get("/warehouse/jobs/{job_id}")
def get_async_job(
    job_id: str,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    service = AsyncJobService(db)
    result = service.get_job(company_id=current_user.company_id, job_id=job_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return result


@router.get("/warehouse/ingestion-runs")
def list_ingestion_runs(
    limit: int = Query(default=20, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    rows = (
        db.query(FactIngestionRun)
        .filter(FactIngestionRun.company_id == current_user.company_id)
        .order_by(FactIngestionRun.started_at.desc())
        .limit(limit)
        .all()
    )
    return [
        {
            "id": row.id,
            "run_kind": row.run_kind,
            "source_type": row.source_type,
            "source_name": row.source_name,
            "status": row.status,
            "rows_input": row.rows_input,
            "rows_output": row.rows_output,
            "rows_inserted": row.rows_inserted,
            "rows_skipped": row.rows_skipped,
            "started_at": str(row.started_at) if row.started_at else None,
            "completed_at": str(row.completed_at) if row.completed_at else None,
        }
        for row in rows
    ]


@router.get("/warehouse/ingestion-runs/{run_id}")
def get_ingestion_run(
    run_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    run = (
        db.query(FactIngestionRun)
        .filter(
            FactIngestionRun.id == run_id,
            FactIngestionRun.company_id == current_user.company_id,
        )
        .first()
    )
    if run is None:
        raise HTTPException(status_code=404, detail="Ingestion run not found")

    issues = (
        db.query(FactIngestionIssue)
        .filter(FactIngestionIssue.ingestion_run_id == run.id)
        .order_by(FactIngestionIssue.id.asc())
        .all()
    )
    return {
        "id": run.id,
        "run_kind": run.run_kind,
        "source_type": run.source_type,
        "source_name": run.source_name,
        "status": run.status,
        "rows_input": run.rows_input,
        "rows_output": run.rows_output,
        "rows_inserted": run.rows_inserted,
        "rows_skipped": run.rows_skipped,
        "validation": json.loads(run.validation_json) if run.validation_json else None,
        "summary": json.loads(run.summary_json) if run.summary_json else None,
        "error_message": run.error_message,
        "started_at": str(run.started_at) if run.started_at else None,
        "completed_at": str(run.completed_at) if run.completed_at else None,
        "issues": [
            {
                "id": issue.id,
                "issue_type": issue.issue_type,
                "severity": issue.severity,
                "field_name": issue.field_name,
                "message": issue.message,
                "affected_rows": issue.affected_rows,
                "created_at": str(issue.created_at) if issue.created_at else None,
            }
            for issue in issues
        ],
    }
