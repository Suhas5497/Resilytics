import numpy as np
from typing import Dict
from scipy.optimize import minimize

from app.services.engines.forward_decision_engine import (
    ForwardDecisionEngine,
    ScoreComponents,
    DecisionImpact,
)
from app.services.engines.adaptive_engine import BayesianAdaptiveModel


class EliteRobustOptimizer:
    """
    Institutional-grade optimizer:
    - Constrained nonlinear optimization
    - Monte Carlo robustness
    - Variance penalty
    - Adaptive elasticities
    """

    def __init__(
        self,
        baseline: ScoreComponents,
        adaptive_model: BayesianAdaptiveModel,
        lambda_risk: float = 0.5
    ):
        self.baseline = baseline
        self.forward_engine = ForwardDecisionEngine(baseline)
        self.adaptive_model = adaptive_model
        self.lambda_risk = lambda_risk
        self.base_rrs = self.forward_engine.base_rrs

    # -----------------------------
    # Deterministic score
    # -----------------------------
    def _score_function(self, shift: float, sku_boost: float) -> float:

        coefs = self.adaptive_model.get_current_coefficients()

        impact = DecisionImpact(
            name="Adaptive Strategy",
            delta_growth=shift * coefs["growth_coef"] + sku_boost * 8,
            delta_stability=shift * 8,
            delta_concentration=-sku_boost * 20,
            revenue_delta_percent=shift * coefs["revenue_coef"] + sku_boost * 6,
            margin_delta=(shift + sku_boost) * 20000,
            confidence=max(0.6, 0.85 - shift * 0.2),
        )

        result = self.forward_engine.simulate(impact)

        return (
            result.get("delta_rrs", 0.0)
            * (1 + result.get("expected_revenue_delta_percent", 0.0) / 100)
            * result.get("confidence", 0.0)
        )

    # -----------------------------
    # Robust objective (E - λVar)
    # -----------------------------
    def _robust_objective(self, x):

        shift, sku_boost = x
        samples = []

        for _ in range(40):
            noise_shift = shift + np.random.normal(0, 0.01)
            noise_sku = sku_boost + np.random.normal(0, 0.01)

            score = self._score_function(noise_shift, noise_sku)
            samples.append(score)

        expected = np.mean(samples)
        variance = np.var(samples)

        robust_score = expected - self.lambda_risk * variance

        return -robust_score

    # -----------------------------
    # Revenue must stay positive
    # -----------------------------
    def _revenue_constraint(self, x):

        shift, sku_boost = x

        coefs = self.adaptive_model.get_current_coefficients()

        impact = DecisionImpact(
            name="Revenue Constraint",
            revenue_delta_percent=shift * coefs["revenue_coef"] + sku_boost * 6,
        )

        result = self.forward_engine.simulate(impact)

        return result.get("expected_revenue_delta_percent", 0.0)

    # -----------------------------
    # Run optimization
    # -----------------------------
    def optimize(self) -> Dict:

        x0 = np.array([0.15, 0.10])

        bounds = [(0.05, 0.40), (0.05, 0.30)]

        constraints = [
            {"type": "ineq", "fun": self._revenue_constraint}
        ]

        result = minimize(
            self._robust_objective,
            x0,
            bounds=bounds,
            constraints=constraints,
            method="SLSQP"
        )

        shift_opt, sku_opt = result.x

        final_score = self._score_function(shift_opt, sku_opt)

        return {
            "optimal_shift": round(float(shift_opt), 3),
            "optimal_sku_diversification": round(float(sku_opt), 3),
            "robust_optimization_score": round(float(final_score), 3),
            "optimization_success": bool(result.success),
        }