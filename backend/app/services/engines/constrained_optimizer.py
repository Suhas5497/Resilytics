import numpy as np
from scipy.optimize import minimize
from typing import Dict
from app.services.engines.forward_decision_engine import (
    ForwardDecisionEngine,
    ScoreComponents,
    DecisionImpact,
)


class ConstrainedCapitalOptimizer:

    def __init__(self, baseline: ScoreComponents):
        self.baseline = baseline
        self.forward_engine = ForwardDecisionEngine(baseline)
        self.base_rrs = self.forward_engine.base_rrs

    # ----------------------------
    # Objective Function (maximize)
    # ----------------------------
    def _objective(self, x):

        shift = x[0]
        sku_boost = x[1]

        impact = DecisionImpact(
            name="Optimized Portfolio",
            delta_growth=shift * 15 + sku_boost * 10,
            delta_stability=shift * 8,
            delta_concentration=-sku_boost * 25,
            revenue_delta_percent=shift * 12 + sku_boost * 7,
            margin_delta=(shift + sku_boost) * 20000,
            confidence=0.85 - shift * 0.2
        )

        result = self.forward_engine.simulate(impact)

        delta_rrs = result["delta_rrs"]
        revenue = result["expected_revenue_delta_percent"]
        confidence = result["confidence"]

        # maximize structural score
        score = delta_rrs * (1 + revenue / 100) * confidence

        return -score  # minimize negative for maximize behavior

    # ----------------------------
    # Constraint: revenue must grow
    # ----------------------------
    def _revenue_constraint(self, x):

        shift, sku_boost = x

        impact = DecisionImpact(
            name="Revenue Constraint",
            delta_growth=shift * 15 + sku_boost * 10,
            revenue_delta_percent=shift * 12 + sku_boost * 7,
        )

        result = self.forward_engine.simulate(impact)

        return result["expected_revenue_delta_percent"]

    # ----------------------------
    # Constraint: concentration risk must improve
    # ----------------------------
    def _risk_constraint(self, x):

        shift, sku_boost = x

        impact = DecisionImpact(
            name="Risk Constraint",
            delta_concentration=-sku_boost * 25
        )

        result = self.forward_engine.simulate(impact)

        return result["projected_rrs"] - self.base_rrs

    # ----------------------------
    # Run Optimizer
    # ----------------------------
    def optimize(self) -> Dict:

        x0 = np.array([0.15, 0.10])  # initial guess

        bounds = [
            (0.05, 0.40),  # budget shift bounds
            (0.05, 0.30),  # sku diversification bounds
        ]

        constraints = [
            {"type": "ineq", "fun": self._revenue_constraint},
            {"type": "ineq", "fun": self._risk_constraint},
        ]

        result = minimize(
            self._objective,
            x0,
            bounds=bounds,
            constraints=constraints,
            method="SLSQP"
        )

        shift_opt, sku_opt = result.x

        final_impact = DecisionImpact(
            name="Constrained Optimal Strategy",
            delta_growth=shift_opt * 15 + sku_opt * 10,
            delta_stability=shift_opt * 8,
            delta_concentration=-sku_opt * 25,
            revenue_delta_percent=shift_opt * 12 + sku_opt * 7,
            margin_delta=(shift_opt + sku_opt) * 20000,
            confidence=0.85 - shift_opt * 0.2
        )

        final_result = self.forward_engine.simulate(final_impact)

        final_result["optimal_shift"] = round(float(shift_opt), 3)
        final_result["optimal_sku_diversification"] = round(float(sku_opt), 3)
        final_result["optimization_success"] = result.success

        return final_result
