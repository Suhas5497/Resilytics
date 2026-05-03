from __future__ import annotations

from typing import Dict, List, Optional

from app.services.engines.forward_decision_engine import (
    DecisionImpact,
    ForwardDecisionEngine,
    ScoreComponents,
)
from app.services.engines.monte_carlo_engine import MonteCarloDecisionEngine
from app.services.simulation.simulation_calibration_service import CalibrationArtifact


class ScenarioRankingService:
    def __init__(self, baseline: ScoreComponents, calibration: Optional[CalibrationArtifact] = None):
        self.forward = ForwardDecisionEngine(baseline)
        self.monte_carlo = MonteCarloDecisionEngine(baseline, calibration=calibration)

    def rank(
        self,
        impacts: List[DecisionImpact],
        lambda_risk: float = 0.6,
        iterations: int = 10000,
        top_k: int = 3,
    ) -> Dict:
        rows = []
        for impact in impacts:
            deterministic = self.forward.simulate(impact)
            risk_profile = self.monte_carlo.simulate_risk_profile(
                impact=impact, iterations=iterations
            )

            expected_gain = (
                float(deterministic.get("delta_rrs", 0.0))
                * (1 + float(deterministic.get("expected_revenue_delta_percent", 0.0)) / 100.0)
                * float(deterministic.get("confidence", 0.0))
            )
            risk = float(risk_profile.get("std_dev", 0.0))
            downside_prob = float(risk_profile.get("downside_probability", 1.0))
            score = expected_gain - (lambda_risk * risk) - (downside_prob * 5.0)

            rows.append(
                {
                    "decision": impact.name,
                    "strategy_score": round(score, 4),
                    "expected_gain": round(expected_gain, 4),
                    "risk_std_dev": round(risk, 4),
                    "downside_probability": round(downside_prob, 4),
                    "deterministic_result": deterministic,
                    "risk_profile": risk_profile,
                }
            )

        ranked = sorted(rows, key=lambda r: r["strategy_score"], reverse=True)

        return {
            "total_candidates": len(ranked),
            "top_k": top_k,
            "ranked_strategies": ranked[:top_k],
            "lambda_risk": lambda_risk,
            "iterations": iterations,
        }
