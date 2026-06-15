from __future__ import annotations

from datetime import date
from typing import Any, Dict

from sqlalchemy.orm import Session

from app.models.fact_kpi_snapshot import FactKpiSnapshot
from app.services.intelligence.adaptive_weight_service import AdaptiveWeightService
from app.services.intelligence.drift_service import DriftService
from app.services.intelligence.forecast_service import ForecastService
from app.services.intelligence.hierarchical_risk_service import HierarchicalRiskService
from app.services.intelligence.narrative_service import NarrativeService
from app.services.intelligence.rdi_explain_service import RdiExplainService
from app.services.kpi_engine import KPIEngine


class IntelligenceModuleService:
    """
    Facade for frontend intelligence module.
    Keeps dashboard integration stable while internal engines evolve.
    """

    def __init__(self, db: Session, company_id: int):
        self.db = db
        self.company_id = company_id
        self.kpi = KPIEngine(db)

    def overview(self, as_of_date: date | None = None) -> Dict[str, Any]:
        snapshot = self.kpi.revenue_snapshot(company_id=self.company_id, as_of_date=as_of_date)
        growth_metrics = self.kpi.growth_metrics(company_id=self.company_id, as_of_date=as_of_date)
        risk = HierarchicalRiskService(self.kpi).compute(company_id=self.company_id, as_of_date=as_of_date)
        weights = AdaptiveWeightService(self.db).get_company_weights(
            company_id=self.company_id,
            growth_metrics=growth_metrics,
            top_products=self.kpi.top_products(company_id=self.company_id, as_of_date=as_of_date),
            geo_data=self.kpi.revenue_by_city(company_id=self.company_id, as_of_date=as_of_date),
            hourly_data=self.kpi.hourly_distribution(company_id=self.company_id, as_of_date=as_of_date),
            persist=False,
        )
        return {
            "snapshot": snapshot,
            "growth_metrics": growth_metrics,
            "risk_summary": risk,
            "adaptive_weights": weights,
        }

    def structural_risk(self, as_of_date: date | None = None) -> Dict[str, Any]:
        return {
            "hierarchical_risk": HierarchicalRiskService(self.kpi).compute(
                company_id=self.company_id,
                as_of_date=as_of_date,
            ),
            "rdi_explain": RdiExplainService(self.db).explain(
                company_id=self.company_id,
                as_of_date=as_of_date,
            ),
        }

    def _rdi_history(self, limit: int = 36, as_of_date: date | None = None) -> list[Dict[str, Any]]:
        query = self.db.query(
            FactKpiSnapshot.snapshot_date,
            FactKpiSnapshot.rdi_score,
            FactKpiSnapshot.model_version,
        ).filter(FactKpiSnapshot.company_id == self.company_id)
        if as_of_date is not None:
            query = query.filter(FactKpiSnapshot.snapshot_date <= as_of_date)

        rows = (
            query
            .order_by(FactKpiSnapshot.snapshot_date.desc(), FactKpiSnapshot.id.desc())
            .limit(max(1, min(365, limit)))
            .all()
        )
        return [
            {
                "snapshot_date": str(row.snapshot_date),
                "rdi_score": round(float(row.rdi_score or 0.0), 4),
                "model_version": row.model_version,
            }
            for row in reversed(rows)
        ]

    def executive_report(self, as_of_date: date | None = None) -> Dict[str, Any]:
        risk = HierarchicalRiskService(self.kpi).compute(company_id=self.company_id, as_of_date=as_of_date)
        drift = DriftService(self.db).detect(company_id=self.company_id, persist=False, as_of_date=as_of_date)
        forecast = ForecastService(self.db).forecast_3m(company_id=self.company_id, as_of_date=as_of_date)
        explain = RdiExplainService(self.db).explain(company_id=self.company_id, as_of_date=as_of_date)
        explain["rdi_score"] = risk["rdi_score"]
        narrative = NarrativeService.generate(
            risk=risk,
            drift=drift,
            forecast=forecast,
            explain=explain,
        )
        return {
            "risk": risk,
            "drift": drift,
            "forecast": forecast,
            "explain": explain,
            "rdi_history": self._rdi_history(limit=36, as_of_date=as_of_date),
            "narrative": narrative,
        }
