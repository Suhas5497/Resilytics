from __future__ import annotations

from datetime import date
from typing import Dict

from sqlalchemy.orm import Session

from app.models.fact_kpi_snapshot import FactKpiSnapshot
from app.services.intelligence.adaptive_weight_service import AdaptiveWeightService
from app.services.kpi_engine import KPIEngine
from app.services.scoring_engine import ScoringEngine


class RdiExplainService:
    def __init__(self, db: Session):
        self.db = db
        self.kpi = KPIEngine(db)
        self.scoring = ScoringEngine()
        self.weights_service = AdaptiveWeightService(db)

    def _current_components(self, company_id: int, as_of_date: date | None = None) -> Dict[str, float]:
        growth_metrics = self.kpi.growth_metrics(company_id=company_id, as_of_date=as_of_date)
        top_products = self.kpi.top_products(company_id=company_id, as_of_date=as_of_date)
        geo_data = self.kpi.revenue_by_city(company_id=company_id, as_of_date=as_of_date)
        hourly_data = self.kpi.hourly_distribution(company_id=company_id, as_of_date=as_of_date)

        growth = self.scoring.growth_score(growth_metrics)
        stability = self.scoring.stability_score(hourly_data, growth_metrics)
        concentration = self.scoring.product_diversification_score(top_products)
        geo = self.scoring.geographic_score(geo_data)
        ops = self.scoring.operational_efficiency(hourly_data)

        weights = self.weights_service.get_company_weights(
            company_id=company_id,
            growth_metrics=growth_metrics,
            top_products=top_products,
            geo_data=geo_data,
            hourly_data=hourly_data,
            persist=False,
        )

        return {
            "growth": growth,
            "stability": stability,
            "concentration": concentration,
            "geo": geo,
            "ops": ops,
            "weights": weights,
        }

    def _latest_snapshot_deltas(self, company_id: int, as_of_date: date | None = None) -> Dict:
        query = self.db.query(FactKpiSnapshot).filter(FactKpiSnapshot.company_id == company_id)
        if as_of_date is not None:
            query = query.filter(FactKpiSnapshot.snapshot_date <= as_of_date)
        latest = query.order_by(FactKpiSnapshot.snapshot_date.desc()).first()
        if latest is None:
            return {"message": "Not enough snapshots to compute day-over-day RDI deltas."}

        # Only compare against a snapshot on the same model_version — different
        # versions use incompatible RDI scales, so a cross-version delta would
        # show a spurious jump that isn't a real day-over-day change.
        previous = (
            query
            .filter(
                FactKpiSnapshot.model_version == latest.model_version,
                FactKpiSnapshot.snapshot_date < latest.snapshot_date,
            )
            .order_by(FactKpiSnapshot.snapshot_date.desc())
            .first()
        )
        if previous is None:
            return {"message": "Not enough snapshots to compute day-over-day RDI deltas."}
        return {
            "latest_snapshot_date": str(latest.snapshot_date),
            "previous_snapshot_date": str(previous.snapshot_date),
            "delta_growth_score": round(float((latest.growth_score or 0.0) - (previous.growth_score or 0.0)), 4),
            "delta_stability_score": round(float((latest.stability_score or 0.0) - (previous.stability_score or 0.0)), 4),
            "delta_concentration_score": round(float((latest.concentration_score or 0.0) - (previous.concentration_score or 0.0)), 4),
            "delta_geo_score": round(float((latest.geo_score or 0.0) - (previous.geo_score or 0.0)), 4),
            "delta_ops_score": round(float((latest.ops_score or 0.0) - (previous.ops_score or 0.0)), 4),
            "delta_rdi_score": round(float((latest.rdi_score or 0.0) - (previous.rdi_score or 0.0)), 4),
        }

    def explain(self, company_id: int, finite_diff_step: float = 1.0, as_of_date: date | None = None) -> Dict:
        c = self._current_components(company_id, as_of_date=as_of_date)
        weights = c["weights"]

        rdi_now = self.scoring.compute_rdi(
            c["growth"], c["stability"], c["concentration"], c["geo"], c["ops"], weights=weights
        )

        contributions = {
            "growth": round(weights["growth"] * c["growth"], 4),
            "stability": round(weights["stability"] * c["stability"], 4),
            "concentration": round(weights["concentration"] * c["concentration"], 4),
            "geo": round(weights["geo"] * c["geo"], 4),
            "ops": round(weights["ops"] * c["ops"], 4),
        }
        contribution_total = sum(float(value or 0.0) for value in contributions.values())
        contribution_percent = {
            key: round((float(value) / contribution_total) * 100.0, 2) if contribution_total > 0 else 0.0
            for key, value in contributions.items()
        }
        contribution_summary = sorted(
            [
                {
                    "factor": key,
                    "score": round(float(c.get(key, 0.0)), 4),
                    "weight": round(float(weights.get(key, 0.0)), 4),
                    "contribution": round(float(contributions.get(key, 0.0)), 4),
                    "contribution_percent": round(float(contribution_percent.get(key, 0.0)), 2),
                }
                for key in ["growth", "stability", "concentration", "geo", "ops"]
            ],
            key=lambda item: item["contribution_percent"],
            reverse=True,
        )

        # Finite-difference sensitivity dRDI / dComponent
        sensitivities = {}
        for key in ["growth", "stability", "concentration", "geo", "ops"]:
            plus = dict(c)
            minus = dict(c)
            plus[key] += finite_diff_step
            minus[key] -= finite_diff_step

            r_plus = self.scoring.compute_rdi(
                plus["growth"], plus["stability"], plus["concentration"], plus["geo"], plus["ops"], weights=weights
            )
            r_minus = self.scoring.compute_rdi(
                minus["growth"], minus["stability"], minus["concentration"], minus["geo"], minus["ops"], weights=weights
            )
            sensitivities[key] = round((r_plus - r_minus) / (2 * finite_diff_step), 4)

        dominant_positive = max(contributions, key=contributions.get)
        dominant_sensitivity = max(sensitivities, key=lambda k: abs(sensitivities[k]))

        return {
            "rdi_score": rdi_now,
            "component_scores": {
                "growth": c["growth"],
                "stability": c["stability"],
                "concentration": c["concentration"],
                "geo": c["geo"],
                "ops": c["ops"],
            },
            "weights": weights,
            "component_contributions": contributions,
            "component_contribution_percent": contribution_percent,
            "contribution_summary": contribution_summary,
            "sensitivity": sensitivities,
            "dominant_contributor": dominant_positive,
            "dominant_sensitivity_driver": dominant_sensitivity,
            "snapshot_deltas": self._latest_snapshot_deltas(company_id, as_of_date=as_of_date),
        }
