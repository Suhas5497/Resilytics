from __future__ import annotations

from typing import Any, Dict, List

from sqlalchemy.orm import Session

from app.services.intelligence.composite_intelligence_service import CompositeIntelligenceService
from app.services.intelligence.strategy_optimization_service import StrategyOptimizationService


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


class InsightNarrationEngine:
    """
    Executive narration layer that converts model outputs into
    Situation -> Problem -> Cause -> Impact -> Recommended Action.
    """

    MODEL_VERSION = "INSIGHT_NARRATION_v1"

    def __init__(self, db: Session):
        self.db = db
        self.intelligence = CompositeIntelligenceService(db)
        self.strategy = StrategyOptimizationService(db)

    @staticmethod
    def _risk_driver_line(drivers: List[Dict[str, Any]]) -> str:
        if not drivers:
            return "No dominant structural driver identified."
        top = sorted(
            drivers,
            key=lambda item: _safe_float(item.get("contribution_score")),
            reverse=True,
        )[0]
        label = str(top.get("driver_label") or top.get("driver_key") or "Unknown Driver")
        score = round(_safe_float(top.get("contribution_score")), 2)
        return f"{label} is currently the dominant structural driver ({score})."

    def generate(
        self,
        *,
        company_id: int,
        question: str | None = None,
        assumptions: Dict[str, Any] | None = None,
        include_strategy: bool = True,
    ) -> Dict[str, Any]:
        intelligence = self.intelligence.latest_with_details(company_id=company_id)
        if intelligence is None:
            intelligence = self.intelligence.compute(company_id=company_id, persist=False)

        metrics = intelligence.get("metrics") or {}
        composite = _safe_float(metrics.get("composite_intelligence_score"))
        fragility = _safe_float(metrics.get("revenue_fragility_index"))
        concentration = _safe_float(metrics.get("sku_dependency_risk"))
        growth_volatility = _safe_float(metrics.get("operational_volatility_score"))
        downside = _safe_float((intelligence.get("impact") or {}).get("downside_probability_3m"))

        situation = (
            f"Composite intelligence is {composite:.1f}/100 with "
            f"fragility at {fragility:.1f} and concentration risk at {concentration:.1f}."
        )
        problem = str(intelligence.get("problem") or "Structural risk pressure has increased.")
        cause = str(intelligence.get("cause") or self._risk_driver_line(intelligence.get("driver_contributions") or []))
        impact = (
            f"Downside probability is {downside:.2f}; operational volatility score is {growth_volatility:.1f}. "
            "This raises near-term revenue variance and increases planning uncertainty."
        )

        recommended_action = str((intelligence.get("recommended_decision") or {}).get("primary") or "")
        expected_outcome = str(intelligence.get("expected_outcome") or "")
        strategy_payload = None

        if include_strategy:
            q = question or "What strategy reduces risk fastest?"
            strategy_payload = self.strategy.optimize(
                company_id=company_id,
                user_id=None,
                question=q,
                assumptions=assumptions or {},
                iterations=5000,
                lambda_risk=0.7,
            )
            top = (strategy_payload.get("ranked_strategies") or [{}])[0]
            recommended_action = str(top.get("strategy_name") or recommended_action)
            expected_outcome = (
                f"Expected revenue impact {float(top.get('expected_revenue_impact_pct', 0.0)):.2f}% "
                f"with success probability {float(top.get('probability_of_success', 0.0)):.2f}."
            )

        return {
            "model_version": self.MODEL_VERSION,
            "company_id": company_id,
            "situation": situation,
            "problem": problem,
            "cause": cause,
            "impact": impact,
            "recommended_action": recommended_action,
            "recommended_decision": recommended_action,
            "expected_outcome": expected_outcome,
            "evidence": {
                "metrics": metrics,
                "driver_contributions": intelligence.get("driver_contributions") or [],
                "impact": intelligence.get("impact") or {},
            },
            "strategy_context": strategy_payload,
        }
