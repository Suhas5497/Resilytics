from __future__ import annotations

from datetime import date
from typing import Dict

from app.services.kpi_engine import KPIEngine
from app.services.scoring_engine import ScoringEngine


def _clamp(v: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, v))


class HierarchicalRiskService:
    def __init__(self, kpi_engine: KPIEngine):
        self.kpi = kpi_engine
        self.scoring = ScoringEngine()

    def compute(self, company_id: int, as_of_date: date | None = None) -> Dict:
        growth_metrics = self.kpi.growth_metrics(company_id=company_id, as_of_date=as_of_date)
        top_products = self.kpi.top_products(company_id=company_id, as_of_date=as_of_date)
        geo_data = self.kpi.revenue_by_city(company_id=company_id, as_of_date=as_of_date)
        hourly_data = self.kpi.hourly_distribution(company_id=company_id, as_of_date=as_of_date)

        growth_score = self.scoring.growth_score(growth_metrics)
        stability_score = self.scoring.stability_score(hourly_data, growth_metrics)
        concentration_score = self.scoring.product_diversification_score(top_products)
        geo_score = self.scoring.geographic_score(geo_data)
        ops_score = self.scoring.operational_efficiency(hourly_data)

        growth_std = float(growth_metrics.get("growth_std_dev", 0.0))
        positive_ratio = float(growth_metrics.get("positive_growth_month_ratio_percent", 0.0))
        top1 = float(top_products.get("concentration_summary", {}).get("top_1_product_share_percent", 0.0))
        top3 = float(top_products.get("concentration_summary", {}).get("top_3_product_share_percent", 0.0))
        volatility = float(hourly_data.get("timing_insight", {}).get("revenue_volatility_index", 0.0))

        structural_risk_index = _clamp((100 - concentration_score) * 0.6 + (100 - geo_score) * 0.4)
        operational_risk_index = _clamp((100 - ops_score) * 0.6 + (volatility * 100) * 0.4)
        concentration_risk_index = _clamp((top1 * 0.55) + (top3 * 0.35))
        growth_fragility_index = _clamp((growth_std * 4.0) + ((100 - positive_ratio) * 0.35))

        portfolio_risk_index = round(
            (structural_risk_index + operational_risk_index + concentration_risk_index + growth_fragility_index) / 4,
            2,
        )

        return {
            "structural_risk_index": round(structural_risk_index, 2),
            "operational_risk_index": round(operational_risk_index, 2),
            "concentration_risk_index": round(concentration_risk_index, 2),
            "growth_fragility_index": round(growth_fragility_index, 2),
            "portfolio_risk_index": portfolio_risk_index,
            "component_scores": {
                "growth_score": growth_score,
                "stability_score": stability_score,
                "concentration_score": concentration_score,
                "geo_score": geo_score,
                "ops_score": ops_score,
            },
        }
