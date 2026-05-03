from __future__ import annotations

from datetime import date, timedelta
from typing import Dict, Iterable, List

from sqlalchemy.orm import Session

from app.models.fact_decision_log import FactDecisionLog
from app.models.fact_model_weight import FactModelWeight
from app.services.scoring_engine import ScoringEngine


def _clip(value: float, min_v: float = 0.0, max_v: float = 1.0) -> float:
    return max(min_v, min(max_v, value))


class AdaptiveWeightService:
    COMPONENTS = ["growth", "stability", "concentration", "geo", "ops"]

    COMPONENT_KEYWORDS = {
        "growth": ["growth", "acquisition", "scale"],
        "stability": ["stability", "volatility", "operations", "ops", "margin"],
        "concentration": ["concentration", "sku", "portfolio", "mix"],
        "geo": ["geo", "region", "city", "market"],
        "ops": ["ops", "operation", "cost", "efficiency"],
    }

    def __init__(self, db: Session):
        self.db = db

    @staticmethod
    def _base_weights() -> Dict[str, float]:
        return ScoringEngine.DEFAULT_WEIGHTS.copy()

    def _collect_recent_decisions(self, company_id: int, days: int = 90) -> List[FactDecisionLog]:
        cutoff = date.today() - timedelta(days=days)
        return (
            self.db.query(FactDecisionLog)
            .filter(
                FactDecisionLog.company_id == company_id,
                FactDecisionLog.evaluation_date.isnot(None),
                FactDecisionLog.created_at >= cutoff,
            )
            .all()
        )

    @staticmethod
    def _mean(values: Iterable[float], default: float = 0.0) -> float:
        values = list(values)
        if not values:
            return default
        return sum(values) / len(values)

    def _component_accuracy(self, company_id: int) -> Dict[str, float]:
        decisions = self._collect_recent_decisions(company_id)
        if not decisions:
            return {c: 0.75 for c in self.COMPONENTS}

        accuracy_by_component: Dict[str, List[float]] = {c: [] for c in self.COMPONENTS}
        for row in decisions:
            decision_type = (row.decision_type or "").lower()
            directional = float(row.direction_accuracy or 0.0)
            for component, keywords in self.COMPONENT_KEYWORDS.items():
                if any(k in decision_type for k in keywords):
                    accuracy_by_component[component].append(directional)

        overall = self._mean((float(r.direction_accuracy or 0.0) for r in decisions), default=0.70)
        return {
            c: _clip(self._mean(accuracy_by_component[c], default=overall), 0.30, 1.0)
            for c in self.COMPONENTS
        }

    @staticmethod
    def _context_confidence(
        growth_metrics: Dict,
        top_products: Dict,
        geo_data: Dict,
        hourly_data: Dict,
    ) -> Dict[str, float]:
        growth_std = float(growth_metrics.get("growth_std_dev", 0.0))
        positive_ratio = float(growth_metrics.get("positive_growth_month_ratio_percent", 50.0))
        top1 = float(top_products.get("concentration_summary", {}).get("top_1_product_share_percent", 0.0))
        geo_top = float(geo_data.get("geographic_summary", {}).get("top_city_share_percent", 0.0))
        volatility = float(hourly_data.get("timing_insight", {}).get("revenue_volatility_index", 0.0))

        growth_conf = _clip((positive_ratio / 100.0) * (1 - min(growth_std / 20.0, 0.9)), 0.35, 1.0)
        stability_conf = _clip(1 - min(volatility * 1.5, 0.8), 0.35, 1.0)
        concentration_conf = _clip(1 - min(top1 / 100.0, 0.8), 0.35, 1.0)
        geo_conf = _clip(1 - min(geo_top / 100.0, 0.8), 0.35, 1.0)
        ops_conf = _clip(1 - min(volatility * 1.8, 0.9), 0.30, 1.0)

        return {
            "growth": growth_conf,
            "stability": stability_conf,
            "concentration": concentration_conf,
            "geo": geo_conf,
            "ops": ops_conf,
        }

    def get_company_weights(
        self,
        company_id: int,
        growth_metrics: Dict,
        top_products: Dict,
        geo_data: Dict,
        hourly_data: Dict,
        persist: bool = False,
    ) -> Dict[str, float]:
        base = self._base_weights()
        accuracy = self._component_accuracy(company_id)
        context = self._context_confidence(growth_metrics, top_products, geo_data, hourly_data)

        raw = {}
        for component in self.COMPONENTS:
            # Blends historical directional accuracy with current data confidence.
            reliability = (0.55 * accuracy[component]) + (0.45 * context[component])
            raw[component] = base[component] * (0.6 + reliability)

        weights = ScoringEngine.normalize_weights(raw)

        if persist:
            reliability_score = round(sum((accuracy[c] + context[c]) / 2.0 for c in self.COMPONENTS) / 5, 4)
            existing = (
                self.db.query(FactModelWeight)
                .filter(
                    FactModelWeight.company_id == company_id,
                    FactModelWeight.snapshot_date == date.today(),
                    FactModelWeight.model_version == "WEIGHTS_v1",
                )
                .first()
            )
            if existing:
                existing.growth_weight = weights["growth"]
                existing.stability_weight = weights["stability"]
                existing.concentration_weight = weights["concentration"]
                existing.geo_weight = weights["geo"]
                existing.ops_weight = weights["ops"]
                existing.reliability_score = reliability_score
                existing.method = "adaptive_ema"
            else:
                self.db.add(
                    FactModelWeight(
                        company_id=company_id,
                        snapshot_date=date.today(),
                        growth_weight=weights["growth"],
                        stability_weight=weights["stability"],
                        concentration_weight=weights["concentration"],
                        geo_weight=weights["geo"],
                        ops_weight=weights["ops"],
                        reliability_score=reliability_score,
                        method="adaptive_ema",
                        model_version="WEIGHTS_v1",
                    )
                )
            self.db.commit()

        return weights
