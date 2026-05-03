from __future__ import annotations

from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from typing import Any, Dict

import pandas as pd
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.company import Company
from app.models.fact_daily_revenue import FactDailyRevenue
from app.models.fact_dataset_version import FactDatasetVersion
from app.models.fact_decision_log import FactDecisionLog
from app.models.fact_kpi_snapshot import FactKpiSnapshot
from app.models.fact_model_drift import FactModelDrift
from app.models.fact_model_weight import FactModelWeight
from app.models.fact_sales import FactSales
from app.services.alerting.alert_service import AlertService
from app.services.intelligence.hierarchical_risk_service import HierarchicalRiskService
from app.services.intelligence.rdi_explain_service import RdiExplainService
from app.services.intelligence.tenant_data_state_service import TenantDataStateService
from app.services.kpi_engine import KPIEngine
from app.services.warehouse.aggregation_service import recompute_daily_revenue
from app.services.warehouse.dataset_version_service import DatasetVersionService
from app.services.warehouse.ingestion_service import ingest_sales_dataframe
from app.services.warehouse.kpi_snapshot_service import generate_kpi_snapshot


class WorkspaceOnboardingService:
    def __init__(self, db: Session):
        self.db = db
        self.version_service = DatasetVersionService(db)

    def status(self, *, company_id: int) -> Dict[str, Any]:
        company = self.db.query(Company).filter(Company.id == company_id).first()
        if company is None:
            raise ValueError("Company not found.")

        completed_fields = {
            "industry": bool(company.industry),
            "country": bool(company.country),
            "subscription_plan": bool(company.subscription_plan),
        }
        completion_ratio = sum(1 for ok in completed_fields.values() if ok) / max(1, len(completed_fields))

        active_version = self.version_service.get_active_version(company_id=company_id)
        dataset_version_count = (
            self.db.query(FactDatasetVersion)
            .filter(FactDatasetVersion.company_id == company_id)
            .count()
        )
        sales_row_count = int(
            self.db.query(func.count(FactSales.id))
            .filter(FactSales.company_id == company_id)
            .scalar()
            or 0
        )

        data_state_meta = TenantDataStateService(self.db).workspace_state(company_id=company_id)
        has_data = bool(data_state_meta["has_data"])
        recommended_route = "/dashboard/business-health" if has_data else "/dashboard/onboarding"

        return {
            "company_id": company.id,
            "company_name": company.name,
            "completed_fields": completed_fields,
            "completion_percent": round(completion_ratio * 100, 2),
            "is_onboarding_completed": completion_ratio >= 1.0,
            "has_data": has_data,
            "data_state": data_state_meta["data_state"],
            "data_origin": data_state_meta.get("data_origin"),
            "data_state_reason": data_state_meta["data_state_reason"],
            "data_state_next_action": data_state_meta["data_state_next_action"],
            "has_sufficient_data": data_state_meta["has_sufficient_data"],
            "data_coverage_days": data_state_meta.get("data_coverage_days"),
            "latest_daily_revenue_date": data_state_meta["latest_daily_revenue_date"],
            "latest_snapshot_date": data_state_meta["latest_snapshot_date"],
            "dataset_version_count": dataset_version_count,
            "sales_row_count": sales_row_count,
            "active_dataset_version_id": active_version.id if active_version is not None else None,
            "active_dataset_version_label": active_version.version_label if active_version is not None else None,
            "active_dataset_source_name": active_version.source_name if active_version is not None else None,
            "active_dataset_created_at": active_version.created_at.isoformat() if active_version is not None and active_version.created_at else None,
            "active_dataset_activated_at": active_version.activated_at.isoformat() if active_version is not None and active_version.activated_at else None,
            "active_dataset_trust_status": active_version.trust_status if active_version is not None else None,
            "active_dataset_decision_ready": bool(active_version.decision_ready) if active_version is not None else None,
            "sample_dataset_available": self.sample_dataset_path() is not None,
            "recommended_route": recommended_route,
            "decision_os_destination": "/dashboard/business-health",
            "onboarding_destination": "/dashboard/onboarding",
        }

    def load_sample_dataset(self, *, company_id: int, user_id: int) -> Dict[str, Any]:
        current_status = self.status(company_id=company_id)
        if current_status["has_data"]:
            raise ValueError("Sample dataset cannot be loaded because this tenant already has business data.")

        sample_path = self.sample_dataset_path()
        if sample_path is None:
            raise ValueError("Sample dataset file is not available in this environment.")

        raw_bytes = sample_path.read_bytes()
        df, detected_format = self._read_dataframe(filename=sample_path.name, raw_bytes=raw_bytes)

        quality_score, quality_report, quality_issues = self.version_service.analyze_quality(df)
        semantic_guard = self.version_service.classify_dataset(df=df)
        self._reset_company_dataset(company_id=company_id)

        ingestion_result = ingest_sales_dataframe(
            db=self.db,
            company_id=company_id,
            df=df,
            source_type="sample_csv",
            source_name=sample_path.name,
        )

        recompute_daily_revenue(self.db, company_id)
        generate_kpi_snapshot(self.db, company_id)

        comparison_package = self._build_company_comparison_profile(company_id=company_id)
        sample_source_name = f"Sample Dataset ({sample_path.name})"
        dataset_version = self.version_service.create_version(
            company_id=company_id,
            user_id=user_id,
            source_name=sample_source_name,
            source_format=detected_format,
            dataset_mode="sample",
            raw_bytes=raw_bytes,
            rows_received=len(df),
            rows_parsed=int(self._to_float((ingestion_result or {}).get("rows_parsed", len(df)))),
            rows_canonical=int(self._to_float((ingestion_result or {}).get("rows_canonical", 0.0))),
            rows_modeled=int(self._to_float((ingestion_result or {}).get("rows_modeled", 0.0))),
            rows_rejected=int(self._to_float((ingestion_result or {}).get("rows_rejected", 0.0))),
            rows_inserted=int(self._to_float((ingestion_result or {}).get("rows_inserted", 0.0))),
            rows_skipped=int(self._to_float((ingestion_result or {}).get("rows_skipped", 0.0))),
            quality_score=quality_score,
            quality_report={**quality_report, "semantic_guard": semantic_guard},
            comparison_package=comparison_package,
            rejection_summary=(ingestion_result or {}).get("rejection_summary"),
            active=True,
            status="completed",
        )
        self.version_service.add_quality_issues(
            dataset_version_id=dataset_version.id,
            company_id=company_id,
            issues=quality_issues,
        )

        ingestion_run_id = int(self._to_float((ingestion_result or {}).get("ingestion_run_id", 0.0)))
        if ingestion_run_id > 0:
            (
                self.db.query(FactSales)
                .filter(
                    FactSales.company_id == company_id,
                    FactSales.ingestion_run_id == ingestion_run_id,
                )
                .update({"dataset_version_id": dataset_version.id}, synchronize_session=False)
            )
            self.db.commit()

        alerts = AlertService(self.db).evaluate_rules(company_id=company_id, user_id=user_id)

        return {
            "message": "Sample dataset loaded successfully.",
            "company_id": company_id,
            "dataset_origin": "sample",
            "dataset_version_id": dataset_version.id,
            "dataset_version_label": dataset_version.version_label,
            "rejection_report_download_url": f"/api/v1/kpi/warehouse/dataset-versions/{dataset_version.id}/rejection-report",
            "source_name": sample_source_name,
            "detected_format": detected_format,
            "rows_received": int(len(df)),
            "rows_inserted": int(self._to_float((ingestion_result or {}).get("rows_inserted", 0.0))),
            "rows_skipped": int(self._to_float((ingestion_result or {}).get("rows_skipped", 0.0))),
            "quality_score": quality_score,
            "source_quality_score": float(dataset_version.source_quality_score or quality_score),
            "modeling_coverage_score": float(dataset_version.modeling_coverage_score or 0.0),
            "trust_status": dataset_version.trust_status or "healthy",
            "decision_ready": bool(dataset_version.decision_ready),
            "rejection_rate": float(dataset_version.rejection_rate or 0.0),
            "top_rejection_reason": dataset_version.top_rejection_reason,
            "quality_issue_count": len(quality_issues),
            "alerts": self._json_safe(alerts),
            "workspace_status": self.status(company_id=company_id),
            "destination": "/dashboard/business-health",
        }

    @staticmethod
    def sample_dataset_path() -> Path | None:
        candidate_paths = [
            Path("/code/app/data/resilytics_decision_grade_sales_demo.csv"),
            Path(__file__).resolve().parents[2] / "data" / "resilytics_decision_grade_sales_demo.csv",
            Path("/code/app/data/sales.csv"),
            Path(__file__).resolve().parents[2] / "data" / "sales.csv",
        ]
        return next((path for path in candidate_paths if path.exists()), None)

    def _reset_company_dataset(self, *, company_id: int) -> Dict[str, int | bool]:
        deleted = {
            "fact_decision_log": self.db.query(FactDecisionLog)
            .filter(FactDecisionLog.company_id == company_id)
            .delete(synchronize_session=False),
            "fact_model_drift": self.db.query(FactModelDrift)
            .filter(FactModelDrift.company_id == company_id)
            .delete(synchronize_session=False),
            "fact_kpi_snapshot": self.db.query(FactKpiSnapshot)
            .filter(FactKpiSnapshot.company_id == company_id)
            .delete(synchronize_session=False),
            "fact_model_weight": self.db.query(FactModelWeight)
            .filter(FactModelWeight.company_id == company_id)
            .delete(synchronize_session=False),
            "fact_daily_revenue": self.db.query(FactDailyRevenue)
            .filter(FactDailyRevenue.company_id == company_id)
            .delete(synchronize_session=False),
            "fact_sales": self.db.query(FactSales)
            .filter(FactSales.company_id == company_id)
            .delete(synchronize_session=False),
        }
        self.db.commit()
        deleted["dataset_reset"] = True
        return deleted

    @staticmethod
    def _read_dataframe(*, filename: str, raw_bytes: bytes) -> tuple[pd.DataFrame, str]:
        lower_name = filename.lower()
        if lower_name.endswith(".csv"):
            try:
                return pd.read_csv(BytesIO(raw_bytes), low_memory=False), "csv"
            except UnicodeDecodeError:
                return pd.read_csv(BytesIO(raw_bytes), encoding="latin-1", low_memory=False), "csv"

        if lower_name.endswith(".xlsx") or lower_name.endswith(".xls"):
            return pd.read_excel(BytesIO(raw_bytes), sheet_name=0), "excel"

        raise ValueError("Unsupported sample dataset format.")

    def _build_company_comparison_profile(self, *, company_id: int) -> Dict[str, Any]:
        kpi = KPIEngine(self.db)
        snapshot = kpi.revenue_snapshot(company_id=company_id) or {}
        growth = kpi.growth_metrics(company_id=company_id) or {}
        monthly = kpi.monthly_trend(company_id=company_id) or []
        risk = HierarchicalRiskService(kpi).compute(company_id=company_id) or {}
        explain = RdiExplainService(self.db).explain(company_id=company_id) or {}

        last_month = monthly[-1] if monthly else {}
        last_month_label = None
        if last_month.get("year") is not None and last_month.get("month") is not None:
            last_month_label = f"{int(last_month['year'])}-{int(last_month['month']):02d}"

        metrics = {
            "total_revenue": round(self._to_float(snapshot.get("total_revenue", 0.0)), 4),
            "total_orders": round(self._to_float(snapshot.get("total_orders", 0.0)), 4),
            "average_order_value": round(self._to_float(snapshot.get("average_order_value", 0.0)), 4),
            "average_monthly_growth": round(self._to_float(growth.get("average_monthly_growth", 0.0)), 4),
            "growth_std_dev": round(self._to_float(growth.get("growth_std_dev", 0.0)), 4),
            "positive_growth_month_ratio_percent": round(
                self._to_float(growth.get("positive_growth_month_ratio_percent", 0.0)),
                4,
            ),
            "rdi_score": round(self._to_float(explain.get("rdi_score", 0.0)), 4),
            "structural_risk_index": round(self._to_float(risk.get("structural_risk_index", 0.0)), 4),
            "operational_risk_index": round(self._to_float(risk.get("operational_risk_index", 0.0)), 4),
            "concentration_risk_index": round(self._to_float(risk.get("concentration_risk_index", 0.0)), 4),
            "growth_fragility_index": round(self._to_float(risk.get("growth_fragility_index", 0.0)), 4),
            "portfolio_risk_index": round(self._to_float(risk.get("portfolio_risk_index", 0.0)), 4),
            "latest_month_revenue": round(self._to_float(last_month.get("revenue", 0.0)), 4),
            "latest_month_orders": round(self._to_float(last_month.get("orders", 0.0)), 4),
        }
        return {
            "schema_version": "RESILYTICS_COMPARISON_PROFILE_v1",
            "company_id": company_id,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "latest_month": last_month_label,
            "metrics": metrics,
            "risk_contribution_percent": explain.get("component_contribution_percent", {}),
        }

    @staticmethod
    def _to_float(value: object, fallback: float = 0.0) -> float:
        if isinstance(value, bool):
            return float(int(value))
        if isinstance(value, (int, float)):
            numeric = float(value)
            return numeric if pd.notna(numeric) else fallback
        if isinstance(value, str):
            try:
                numeric = float(value.strip())
                return numeric if pd.notna(numeric) else fallback
            except ValueError:
                return fallback
        return fallback

    @staticmethod
    def _json_safe(value: Any) -> Any:
        if value is None:
            return None
        if isinstance(value, (bool, int, float, str)):
            return value
        if isinstance(value, dict):
            return {str(key): WorkspaceOnboardingService._json_safe(item) for key, item in value.items()}
        if isinstance(value, (list, tuple, set)):
            return [WorkspaceOnboardingService._json_safe(item) for item in value]
        if isinstance(value, pd.Timestamp):
            return value.isoformat()
        if hasattr(value, "item"):
            try:
                return WorkspaceOnboardingService._json_safe(value.item())
            except Exception:  # noqa: BLE001
                pass
        try:
            if pd.isna(value):
                return None
        except Exception:  # noqa: BLE001
            pass
        return value
