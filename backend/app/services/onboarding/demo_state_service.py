from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, Iterable, Type

from sqlalchemy.orm import Session

from app.models.company import Company
from app.models.dim_customer import DimCustomer
from app.models.dim_product import DimProduct
from app.models.dim_region import DimRegion
from app.models.fact_alert_event import FactAlertEvent
from app.models.fact_alert_rule import FactAlertRule
from app.models.fact_assistant_message import FactAssistantMessage
from app.models.fact_assistant_trace import FactAssistantTrace
from app.models.fact_async_job import FactAsyncJob
from app.models.fact_connector_health import FactConnectorHealth
from app.models.fact_connector_registry import FactConnectorRegistry
from app.models.fact_daily_revenue import FactDailyRevenue
from app.models.fact_dataset_quality_issue import FactDatasetQualityIssue
from app.models.fact_dataset_version import FactDatasetVersion
from app.models.fact_decision_log import FactDecisionLog
from app.models.fact_decision_memory import FactDecisionMemory
from app.models.fact_executive_report import FactExecutiveReport
from app.models.fact_feature_mapping import FactFeatureMapping
from app.models.fact_ingestion_event import FactIngestionEvent
from app.models.fact_ingestion_issue import FactIngestionIssue
from app.models.fact_ingestion_run import FactIngestionRun
from app.models.fact_intelligence_snapshot import FactIntelligenceSnapshot
from app.models.fact_kpi_snapshot import FactKpiSnapshot
from app.models.fact_model_drift import FactModelDrift
from app.models.fact_model_weight import FactModelWeight
from app.models.fact_risk_driver_contribution import FactRiskDriverContribution
from app.models.fact_root_cause_graph import FactRootCauseGraph
from app.models.fact_sales import FactSales
from app.models.fact_scenario_option import FactScenarioOption
from app.models.fact_scenario_run import FactScenarioRun
from app.models.fact_shock_simulation_run import FactShockSimulationRun
from app.models.fact_shock_strategy_option import FactShockStrategyOption
from app.models.fact_simulation_calibration import FactSimulationCalibration
from app.models.fact_stream_dlq import FactStreamDlq
from app.models.shopify_app import ShopifyApp
from app.models.shopify_app_category import ShopifyAppCategory
from app.models.shopify_app_key_benefit import ShopifyAppKeyBenefit
from app.models.shopify_app_pricing_feature import ShopifyAppPricingFeature
from app.models.shopify_app_pricing_plan import ShopifyAppPricingPlan
from app.models.shopify_app_review import ShopifyAppReview
from app.models.shopify_category import ShopifyCategory
from app.models.user import User
from app.services.onboarding.upload_workflow_service import UploadWorkflowService
from app.services.onboarding.workspace_onboarding_service import WorkspaceOnboardingService
from app.services.warehouse.duckdb_warehouse_service import DuckDBWarehouseService


class DemoStateError(ValueError):
    pass


class DemoStateService:
    PRESET_ZERO_DATA = "zero-data"
    PRESET_SAMPLE_DATA = "sample-data"
    PRESET_LIVE_DATA = "live-data"

    RESET_MODEL_ORDER: tuple[Type[Any], ...] = (
        ShopifyAppPricingFeature,
        ShopifyAppCategory,
        ShopifyAppKeyBenefit,
        ShopifyAppReview,
        ShopifyAppPricingPlan,
        ShopifyApp,
        ShopifyCategory,
        FactShockStrategyOption,
        FactShockSimulationRun,
        FactScenarioOption,
        FactScenarioRun,
        FactDatasetQualityIssue,
        FactSales,
        FactDailyRevenue,
        FactKpiSnapshot,
        FactIntelligenceSnapshot,
        FactRiskDriverContribution,
        FactRootCauseGraph,
        FactModelDrift,
        FactModelWeight,
        FactSimulationCalibration,
        FactExecutiveReport,
        FactDecisionMemory,
        FactDecisionLog,
        FactIngestionIssue,
        FactIngestionEvent,
        FactIngestionRun,
        FactFeatureMapping,
        FactAssistantMessage,
        FactAssistantTrace,
        FactAsyncJob,
        FactStreamDlq,
        FactConnectorHealth,
        FactConnectorRegistry,
        FactAlertEvent,
        FactAlertRule,
        DimProduct,
        DimCustomer,
        DimRegion,
        FactDatasetVersion,
    )

    def __init__(self, db: Session):
        self.db = db
        self.workspace_service = WorkspaceOnboardingService(db)
        self.upload_service = UploadWorkflowService(db)

    def list_companies(self) -> list[dict[str, Any]]:
        rows = self.db.query(Company).order_by(Company.id.asc()).all()
        return [
            {
                "company_id": row.id,
                "company_name": row.name,
                "industry": row.industry,
                "country": row.country,
            }
            for row in rows
        ]

    def reset_tenant(self, *, company_id: int) -> dict[str, Any]:
        company = self._require_company(company_id)
        deleted_counts: dict[str, int] = {}
        for model in self.RESET_MODEL_ORDER:
            deleted_counts[model.__tablename__] = int(
                self.db.query(model)
                .filter(model.company_id == company_id)
                .delete(synchronize_session=False)
            )

        company.shopify_store_url = None
        company.shopify_credentials_encrypted = None
        self.db.add(company)
        self.db.commit()

        warehouse_sync = self._sync_warehouse(company_id=company_id)

        return {
            "company_id": company.id,
            "company_name": company.name,
            "preset": self.PRESET_ZERO_DATA,
            "deleted_counts": deleted_counts,
            "warehouse_sync": warehouse_sync,
            "workspace_status": self.workspace_service.status(company_id=company_id),
        }

    def prepare_preset(
        self,
        *,
        company_id: int,
        preset: str,
        user_id: int | None = None,
        dataset_path: str | Path | None = None,
    ) -> dict[str, Any]:
        normalized_preset = str(preset or "").strip().lower()
        if normalized_preset not in {
            self.PRESET_ZERO_DATA,
            self.PRESET_SAMPLE_DATA,
            self.PRESET_LIVE_DATA,
        }:
            raise DemoStateError(
                f"Unsupported preset '{preset}'. Use zero-data, sample-data, or live-data."
            )

        reset_summary = self.reset_tenant(company_id=company_id)
        if normalized_preset == self.PRESET_ZERO_DATA:
            return reset_summary

        actor_user_id = self._resolve_actor_user_id(company_id=company_id, user_id=user_id)

        if normalized_preset == self.PRESET_SAMPLE_DATA:
            payload = self.workspace_service.load_sample_dataset(
                company_id=company_id,
                user_id=actor_user_id,
            )
            payload["workspace_transition_mode"] = "sample"
            payload["warehouse_sync"] = self._sync_warehouse(company_id=company_id)
            payload["reset_summary"] = reset_summary
            return payload

        resolved_dataset_path = self._resolve_dataset_path(dataset_path=dataset_path)
        raw_bytes = resolved_dataset_path.read_bytes()
        payload = self.upload_service.execute_upload(
            company_id=company_id,
            user_id=actor_user_id,
            filename=resolved_dataset_path.name,
            raw_bytes=raw_bytes,
            dataset_mode="replace",
            refresh_warehouse=True,
        )
        payload["workspace_transition_mode"] = "live"
        payload["seeded_dataset_path"] = str(resolved_dataset_path)
        payload["warehouse_sync"] = self._sync_warehouse(company_id=company_id)
        payload["reset_summary"] = reset_summary
        return payload

    def _require_company(self, company_id: int) -> Company:
        company = self.db.query(Company).filter(Company.id == int(company_id)).first()
        if company is None:
            raise DemoStateError(f"Company {company_id} was not found.")
        return company

    def _resolve_actor_user_id(self, *, company_id: int, user_id: int | None) -> int:
        if user_id is not None:
            user = (
                self.db.query(User)
                .filter(User.id == int(user_id), User.company_id == company_id)
                .first()
            )
            if user is None:
                raise DemoStateError(
                    f"User {user_id} does not belong to company {company_id}."
                )
            return int(user.id)

        admin = (
            self.db.query(User)
            .filter(User.company_id == company_id, User.role == "admin")
            .order_by(User.id.asc())
            .first()
        )
        if admin is not None:
            return int(admin.id)

        fallback_user = (
            self.db.query(User)
            .filter(User.company_id == company_id)
            .order_by(User.id.asc())
            .first()
        )
        if fallback_user is None:
            raise DemoStateError(
                f"Company {company_id} has no users. A demo preset cannot be prepared."
            )
        return int(fallback_user.id)

    @staticmethod
    def _resolve_dataset_path(*, dataset_path: str | Path | None) -> Path:
        candidate = dataset_path
        if candidate is None:
            configured = os.getenv("DEMO_LIVE_DATASET_PATH", "").strip()
            candidate = configured or None
        if not candidate:
            raise DemoStateError(
                "Live-data preset requires --file or DEMO_LIVE_DATASET_PATH."
            )
        path = Path(candidate).expanduser().resolve()
        if not path.exists() or not path.is_file():
            raise DemoStateError(f"Dataset file '{path}' was not found.")
        return path

    @staticmethod
    def _sync_warehouse(*, company_id: int) -> dict[str, Any]:
        try:
            return DuckDBWarehouseService().sync_company(company_id=company_id)
        except Exception as exc:  # noqa: BLE001
            return {
                "backend": "duckdb",
                "company_id": int(company_id),
                "status": "skipped",
                "reason": str(exc),
            }
