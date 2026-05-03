from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
import os
from typing import Any, Dict, Literal

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.fact_daily_revenue import FactDailyRevenue
from app.models.fact_dataset_version import FactDatasetVersion
from app.models.fact_kpi_snapshot import FactKpiSnapshot
from app.models.fact_sales import FactSales
from app.services.warehouse.dataset_version_service import DatasetVersionService

TenantDataState = Literal["no_data", "insufficient_data", "sample_data", "live_data", "stale_data"]


@dataclass(frozen=True)
class ModuleRequirement:
    key: str
    min_sales_rows: int = 0
    min_daily_points: int = 0
    min_snapshots: int = 0
    stale_after_days: int = 14
    no_data_reason: str = "No company dataset uploaded."
    no_data_next_action: str = "Upload a company dataset or connect a live source."
    insufficient_reason_template: str = "Insufficient business history for this module."
    insufficient_next_action: str = "Upload more historical business data and refresh intelligence."


class TenantDataStateService:
    DEFAULT_MAX_FUTURE_DATA_DAYS = 90
    MODULE_REQUIREMENTS: dict[str, ModuleRequirement] = {
        "workspace": ModuleRequirement(
            key="workspace",
            min_sales_rows=0,
            min_daily_points=1,
            stale_after_days=14,
            no_data_reason="No company dataset uploaded.",
            no_data_next_action="Upload a CSV/XLSX file, connect a data source, or load the sample dataset.",
            insufficient_reason_template="Dataset is present but not yet sufficient to activate the full workspace.",
            insufficient_next_action="Upload more rows or allow ingestion analysis to finish.",
        ),
        "executive": ModuleRequirement(
            key="executive",
            min_sales_rows=0,
            min_daily_points=30,
            min_snapshots=1,
            stale_after_days=14,
            no_data_reason="No company dataset uploaded.",
            no_data_next_action="Upload sales data to unlock Business Health and executive intelligence.",
            insufficient_reason_template="Less than {min_daily_points} daily revenue points or no KPI snapshot available.",
            insufficient_next_action="Upload at least one month of dated revenue history and refresh intelligence.",
        ),
        "risk": ModuleRequirement(
            key="risk",
            min_sales_rows=0,
            min_daily_points=20,
            min_snapshots=1,
            stale_after_days=14,
            no_data_reason="No company dataset uploaded.",
            no_data_next_action="Upload sales data to unlock structural risk diagnosis.",
            insufficient_reason_template="Risk Drivers need at least {min_daily_points} daily revenue points and one KPI snapshot.",
            insufficient_next_action="Upload more historical sales data and refresh risk analysis.",
        ),
        "drift": ModuleRequirement(
            key="drift",
            min_sales_rows=0,
            min_daily_points=20,
            stale_after_days=14,
            no_data_reason="No company dataset uploaded.",
            no_data_next_action="Upload sales data to activate drift monitoring.",
            insufficient_reason_template="Drift monitoring needs at least {min_daily_points} daily revenue points.",
            insufficient_next_action="Continue daily ingestion until drift history becomes available.",
        ),
        "growth": ModuleRequirement(
            key="growth",
            min_sales_rows=0,
            min_daily_points=30,
            stale_after_days=14,
            no_data_reason="No company dataset uploaded.",
            no_data_next_action="Upload sales data to generate growth and forecast intelligence.",
            insufficient_reason_template="Forecasting needs at least {min_daily_points} daily revenue points.",
            insufficient_next_action="Upload more dated revenue history to unlock forecasting.",
        ),
        "simulation": ModuleRequirement(
            key="simulation",
            min_sales_rows=0,
            min_daily_points=30,
            stale_after_days=14,
            no_data_reason="No company dataset uploaded.",
            no_data_next_action="Upload sales data before running decision scenarios.",
            insufficient_reason_template="Decision Scenarios need at least {min_daily_points} daily revenue points.",
            insufficient_next_action="Upload more dated revenue history to enable scenario simulation.",
        ),
        "decisions": ModuleRequirement(
            key="decisions",
            min_sales_rows=0,
            min_daily_points=30,
            stale_after_days=14,
            no_data_reason="No company dataset uploaded.",
            no_data_next_action="Upload sales data to unlock strategy ranking and decision intelligence.",
            insufficient_reason_template="Decision intelligence needs at least {min_daily_points} daily revenue points.",
            insufficient_next_action="Upload more historical revenue data before requesting decision rankings.",
        ),
        "executive_reports": ModuleRequirement(
            key="executive_reports",
            min_sales_rows=0,
            min_daily_points=30,
            min_snapshots=1,
            stale_after_days=14,
            no_data_reason="No company dataset uploaded.",
            no_data_next_action="Upload sales data to generate executive reports.",
            insufficient_reason_template="Executive reports need at least {min_daily_points} daily revenue points and one KPI snapshot.",
            insufficient_next_action="Upload more dated revenue history and generate a KPI snapshot.",
        ),
    }

    def __init__(self, db: Session):
        self.db = db
        self.version_service = DatasetVersionService(db)
        self.max_future_data_days = self._configured_future_data_days()

    @classmethod
    def _configured_future_data_days(cls) -> int:
        raw_value = os.getenv("MAX_FUTURE_DATA_DAYS")
        if raw_value is None or str(raw_value).strip() == "":
            return cls.DEFAULT_MAX_FUTURE_DATA_DAYS
        try:
            return max(0, int(str(raw_value).strip()))
        except ValueError:
            return cls.DEFAULT_MAX_FUTURE_DATA_DAYS

    def workspace_state(self, *, company_id: int) -> Dict[str, Any]:
        return self.evaluate(company_id=company_id, module_key="workspace")

    def evaluate(self, *, company_id: int, module_key: str) -> Dict[str, Any]:
        requirement = self.MODULE_REQUIREMENTS.get(module_key, self.MODULE_REQUIREMENTS["workspace"])
        stats = self._collect_stats(company_id=company_id)
        return self._build_state(company_id=company_id, requirement=requirement, stats=stats)

    def _collect_stats(self, *, company_id: int) -> Dict[str, Any]:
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
        daily_revenue_points = int(
            self.db.query(func.count(FactDailyRevenue.id))
            .filter(FactDailyRevenue.company_id == company_id)
            .scalar()
            or 0
        )
        latest_daily_revenue_date = (
            self.db.query(func.max(FactDailyRevenue.date))
            .filter(FactDailyRevenue.company_id == company_id)
            .scalar()
        )
        earliest_daily_revenue_date = (
            self.db.query(func.min(FactDailyRevenue.date))
            .filter(FactDailyRevenue.company_id == company_id)
            .scalar()
        )
        kpi_snapshot_count = int(
            self.db.query(func.count(FactKpiSnapshot.id))
            .filter(FactKpiSnapshot.company_id == company_id)
            .scalar()
            or 0
        )
        latest_snapshot_date = (
            self.db.query(func.max(FactKpiSnapshot.snapshot_date))
            .filter(FactKpiSnapshot.company_id == company_id)
            .scalar()
        )
        return {
            "active_version": active_version,
            "dataset_version_count": dataset_version_count,
            "sales_row_count": sales_row_count,
            "daily_revenue_points": daily_revenue_points,
            "earliest_daily_revenue_date": earliest_daily_revenue_date,
            "latest_daily_revenue_date": latest_daily_revenue_date,
            "kpi_snapshot_count": kpi_snapshot_count,
            "latest_snapshot_date": latest_snapshot_date,
            "is_sample_dataset": self._is_sample_dataset(active_version),
        }

    def _build_state(
        self,
        *,
        company_id: int,
        requirement: ModuleRequirement,
        stats: Dict[str, Any],
    ) -> Dict[str, Any]:
        active_version = stats["active_version"]
        dataset_version_count = int(stats["dataset_version_count"])
        sales_row_count = int(stats["sales_row_count"])
        daily_revenue_points = int(stats["daily_revenue_points"])
        earliest_daily_revenue_date = stats["earliest_daily_revenue_date"]
        latest_daily_revenue_date = stats["latest_daily_revenue_date"]
        kpi_snapshot_count = int(stats["kpi_snapshot_count"])
        latest_snapshot_date = stats["latest_snapshot_date"]
        is_sample_dataset = bool(stats["is_sample_dataset"])
        data_coverage_days = None
        if earliest_daily_revenue_date is not None and latest_daily_revenue_date is not None:
            data_coverage_days = max(1, int((latest_daily_revenue_date - earliest_daily_revenue_date).days) + 1)

        has_any_dataset = bool(dataset_version_count > 0 or sales_row_count > 0 or daily_revenue_points > 0)
        latest_operational_date = latest_daily_revenue_date or latest_snapshot_date
        stale_cutoff = datetime.now(timezone.utc).date() - timedelta(days=requirement.stale_after_days)
        future_cutoff = datetime.now(timezone.utc).date() + timedelta(days=self.max_future_data_days)

        state: TenantDataState
        reason: str
        next_action: str
        blocking = False

        if not has_any_dataset:
            state = "no_data"
            reason = requirement.no_data_reason
            next_action = requirement.no_data_next_action
            blocking = True
        elif is_sample_dataset:
            state = "sample_data"
            reason = "Showing the bundled sample dataset. These outputs are demo intelligence, not live company insight."
            next_action = "Upload your real company data or connect a live source to replace the sample dataset."
        elif (
            sales_row_count < requirement.min_sales_rows
            or daily_revenue_points < requirement.min_daily_points
            or kpi_snapshot_count < requirement.min_snapshots
        ):
            state = "insufficient_data"
            reason = requirement.insufficient_reason_template.format(
                min_sales_rows=requirement.min_sales_rows,
                min_daily_points=requirement.min_daily_points,
                min_snapshots=requirement.min_snapshots,
                sales_row_count=sales_row_count,
                daily_revenue_points=daily_revenue_points,
                kpi_snapshot_count=kpi_snapshot_count,
            )
            next_action = requirement.insufficient_next_action
            blocking = True
        elif active_version is not None and active_version.decision_ready is False:
            state = "insufficient_data"
            reason = (
                "The active dataset has degraded modeling coverage or critical ingestion issues. "
                "Refresh the dataset or upload a cleaner source before relying on executive intelligence."
            )
            next_action = "Review the dataset trust report, inspect rejected rows, and upload a healthier dataset."
            blocking = True
        elif latest_operational_date is not None and latest_operational_date > future_cutoff:
            state = "insufficient_data"
            reason = (
                f"Latest company data is dated {latest_operational_date.isoformat()}, which is beyond the "
                f"allowed {self.max_future_data_days}-day future window for sales intelligence."
            )
            next_action = (
                "Inspect uploaded date columns for malformed years or timezone errors, then refresh the dataset "
                "before relying on executive intelligence."
            )
            blocking = True
        elif latest_operational_date is not None and latest_operational_date < stale_cutoff:
            state = "stale_data"
            reason = (
                f"Latest company data is from {latest_operational_date.isoformat()}, "
                f"older than the {requirement.stale_after_days}-day freshness target."
            )
            next_action = "Refresh ingestion or upload newer data before relying on the latest executive intelligence."
        else:
            state = "live_data"
            reason = "Executive intelligence is based on uploaded company data."
            next_action = "Continue monitoring, refresh ingestion regularly, and run scenarios as conditions change."

        return {
            "company_id": company_id,
            "module": requirement.key,
            "data_state": state,
            "data_state_reason": reason,
            "data_state_next_action": next_action,
            "data_origin": "sample" if is_sample_dataset else ("live" if has_any_dataset else "none"),
            "has_data": has_any_dataset,
            "has_sufficient_data": not blocking,
            "is_blocking_data_state": blocking,
            "dataset_version_count": dataset_version_count,
            "sales_row_count": sales_row_count,
            "daily_revenue_points": daily_revenue_points,
            "earliest_daily_revenue_date": (
                earliest_daily_revenue_date.isoformat() if earliest_daily_revenue_date else None
            ),
            "kpi_snapshot_count": kpi_snapshot_count,
            "latest_daily_revenue_date": latest_daily_revenue_date.isoformat() if latest_daily_revenue_date else None,
            "latest_snapshot_date": latest_snapshot_date.isoformat() if latest_snapshot_date else None,
            "data_coverage_days": data_coverage_days,
            "active_dataset_version_id": active_version.id if active_version is not None else None,
            "active_dataset_version_label": active_version.version_label if active_version is not None else None,
            "active_dataset_source_name": active_version.source_name if active_version is not None else None,
            "minimum_required_sales_rows": requirement.min_sales_rows,
            "minimum_required_daily_points": requirement.min_daily_points,
            "minimum_required_snapshots": requirement.min_snapshots,
            "stale_after_days": requirement.stale_after_days,
            "evaluated_at": datetime.now(timezone.utc).isoformat(),
        }

    @staticmethod
    def _is_sample_dataset(active_version: FactDatasetVersion | None) -> bool:
        if active_version is None:
            return False
        dataset_mode = str(active_version.dataset_mode or "").strip().lower()
        source_name = str(active_version.source_name or "").strip().lower()
        if dataset_mode.startswith("sample"):
            return True
        return source_name.startswith("sample dataset") or source_name == "sales.csv"
