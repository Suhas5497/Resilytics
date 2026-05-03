from __future__ import annotations

from typing import Any, Dict

from sqlalchemy.orm import Session

from app.services.intelligence.composite_intelligence_service import CompositeIntelligenceService
from app.services.intelligence.insight_narration_engine import InsightNarrationEngine
from app.services.kpi_engine import KPIEngine
from app.services.platform.mart_refresh_service import MartRefreshService
from app.services.warehouse.kpi_snapshot_service import generate_kpi_snapshot


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


class InstantInsightPipelineService:
    """
    Auto-generates executive intelligence immediately after ingestion refresh.
    """

    MODEL_VERSION = "INSTANT_INSIGHT_PIPELINE_v1"

    def __init__(self, db: Session):
        self.db = db
        self.kpi = KPIEngine(db)
        self.intelligence = CompositeIntelligenceService(db)
        self.narration = InsightNarrationEngine(db)

    def run(self, *, company_id: int, reason: str = "ingestion_refresh") -> Dict[str, Any]:
        kpi_snapshot = generate_kpi_snapshot(self.db, company_id)
        intelligence = self.intelligence.compute(company_id=company_id, persist=True)
        narrative = self.narration.generate(company_id=company_id, include_strategy=False)
        marts = MartRefreshService(self.db).refresh(concurrent=False, company_id=company_id)

        growth_metrics = self.kpi.growth_metrics(company_id=company_id)
        top_products = self.kpi.top_products(company_id=company_id)
        volatility = _safe_float((self.kpi.hourly_distribution(company_id=company_id) or {}).get("timing_insight", {}).get("revenue_volatility_index"))

        core_metrics = {
            "business_health_score": _safe_float((intelligence.get("metrics") or {}).get("business_health_score")),
            "revenue_durability_index": _safe_float(kpi_snapshot.get("rdi_score")),
            "revenue_fragility_index": _safe_float((intelligence.get("metrics") or {}).get("revenue_fragility_index")),
            "concentration_risk": _safe_float((top_products.get("concentration_summary") or {}).get("top_1_product_share_percent")),
            "growth_volatility": volatility,
            "average_monthly_growth": _safe_float(growth_metrics.get("average_monthly_growth")),
        }

        return {
            "model_version": self.MODEL_VERSION,
            "company_id": company_id,
            "reason": reason,
            "status": "completed",
            "core_metrics": core_metrics,
            "problem": narrative.get("problem"),
            "cause": narrative.get("cause"),
            "impact": narrative.get("impact"),
            "recommended_decision": narrative.get("recommended_decision"),
            "expected_outcome": narrative.get("expected_outcome"),
            "kpi_snapshot": kpi_snapshot,
            "intelligence_snapshot_id": intelligence.get("persisted_snapshot_id"),
            "marts": marts,
        }
