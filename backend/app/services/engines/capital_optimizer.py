import numpy as np
from typing import Dict

from app.services.engines.forward_decision_engine import (
    ForwardDecisionEngine,
    ScoreComponents,
    DecisionImpact,
)


class CapitalAllocationOptimizer:
    """
    Deterministic capital optimizer (grid search).
    Stable, predictable, production-safe.
    """

    def __init__(self, baseline: ScoreComponents):
        self.baseline = baseline
        self.forward_engine = ForwardDecisionEngine(baseline)
        self.base_rrs = self.forward_engine.base_rrs

    def _objective(self, result: Dict) -> float:
        delta_rrs = result.get("delta_rrs", 0.0)
        revenue = result.get("expected_revenue_delta_percent", 0.0)
        confidence = result.get("confidence", 0.0)

        return delta_rrs * (1 + revenue / 100) * confidence

    def optimize_budget_shift(
        self,
        max_shift: float = 0.40,
        steps: int = 20
    ) -> Dict:

        best_result = None
        best_score = -1.0

        shift_values = np.linspace(0.05, max_shift, steps)

        for shift in shift_values:

            impact = DecisionImpact(
                name=f"Budget Shift {round(shift*100)}%",
                delta_growth=shift * 15,
                delta_stability=shift * 8,
                revenue_delta_percent=shift * 10,
                margin_delta=shift * 15000,
                confidence=max(0.6, 0.85 - shift * 0.2),
            )

            result = self.forward_engine.simulate(impact)

            score = self._objective(result)

            if score > best_score:
                best_score = score
                best_result = result

        if best_result is None:
            return {
                "current_rrs": round(self.base_rrs, 2),
                "optimization_score": 0.0,
            }

        best_result["optimization_score"] = round(best_score, 2)
        return best_result