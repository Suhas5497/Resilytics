from __future__ import annotations

from typing import Any, Dict, List

from sqlalchemy.orm import Session

from app.services.intelligence.phase11_policy_engine import (
    Phase11PolicyConfig,
    Phase11PolicyEngine,
)
from app.services.intelligence.strategy_playbook_service import StrategyPlaybookService


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, float(value)))


class StrategyOptimizationService:
    MODEL_VERSION = "STRATEGY_OPT_v1"

    def __init__(self, db: Session):
        self.db = db
        self.policy_engine_factory = Phase11PolicyEngine

    @staticmethod
    def _operational_feasibility(option_name: str) -> float:
        normalized = (option_name or "").lower()
        if "rapid" in normalized or "compression" in normalized:
            return 0.62
        if "diversification" in normalized:
            return 0.71
        if "retention" in normalized or "pricing" in normalized:
            return 0.79
        return 0.68

    def optimize(
        self,
        *,
        company_id: int,
        user_id: int | None,
        question: str,
        assumptions: Dict[str, Any] | None = None,
        iterations: int = 10000,
        lambda_risk: float = 0.6,
    ) -> Dict[str, Any]:
        _ = user_id
        assumptions = assumptions or {}
        config = Phase11PolicyConfig(
            risk_aversion_lambda=lambda_risk,
            iterations=iterations,
        )
        preview = self.policy_engine_factory(
            db=self.db,
            company_id=company_id,
            config=config,
        ).recommend(persist=False)

        options = preview.get("recommendations") or []
        ranking_rows: List[Dict[str, Any]] = []

        for option in options:
            deterministic = option.get("deterministic_result") or {}
            risk_profile = option.get("risk_profile") or {}
            strategy_name = str(option.get("decision") or "")
            expected_revenue_delta = _safe_float(deterministic.get("expected_revenue_delta_percent"))
            downside_probability = _safe_float(risk_profile.get("downside_probability"), 1.0)
            risk_reduction = max(0.0, _safe_float(deterministic.get("delta_rrs")))
            confidence = _clamp(_safe_float(deterministic.get("confidence")))
            feasibility = self._operational_feasibility(strategy_name)
            probability_success = _clamp(
                (0.50 * confidence) + (0.35 * (1.0 - downside_probability)) + (0.15 * feasibility)
            )
            score = _safe_float(option.get("strategy_score"))

            ranking_rows.append(
                {
                    "strategy_name": strategy_name,
                    "regime": option.get("regime") or preview.get("regime"),
                    "expected_revenue_impact_pct": round(expected_revenue_delta, 4),
                    "expected_margin_impact_pct": round(_safe_float(deterministic.get("expected_margin_delta")), 4),
                    "risk_reduction_score": round(risk_reduction, 4),
                    "confidence_score": round(confidence, 4),
                    "operational_feasibility": round(feasibility, 4),
                    "probability_of_success": round(probability_success, 4),
                    "strategy_score": round(score, 4),
                    "downside_probability": round(downside_probability, 4),
                    "current_rrs": round(_safe_float(deterministic.get("current_rrs")), 4),
                    "projected_rrs": round(_safe_float(deterministic.get("projected_rrs")), 4),
                    "recommended_mitigation": {
                        "rationale": option.get("rationale"),
                        "safe_policy": bool(option.get("is_safe_policy")),
                    },
                    "risk_delta": {
                        "delta_rrs": round(risk_reduction, 4),
                        "downside_probability": round(downside_probability, 4),
                        "risk_std_dev": round(_safe_float(risk_profile.get("std_dev")), 4),
                    },
                    "delta_component_contributions": dict(deterministic.get("delta_component_contributions") or {}),
                    "playbook": StrategyPlaybookService.annotate_option(strategy_name=strategy_name, option=option),
                }
            )

        for idx, row in enumerate(ranking_rows, start=1):
            row["rank"] = idx

        top = ranking_rows[0] if ranking_rows else None
        baseline_components = preview.get("baseline_components") or {}
        concentration_risk = _safe_float(baseline_components.get("concentration_risk"))
        stress_resistance = _safe_float(baseline_components.get("stress_resistance"))
        regime = str(preview.get("regime") or "balanced").replace("_", " ")
        if concentration_risk >= 60.0:
            problem = "Concentration-driven fragility is constraining durable growth."
        elif stress_resistance <= 40.0:
            problem = "Operational resilience is weak and requires a controlled response."
        else:
            problem = "The business needs a risk-adjusted strategic response for the current regime."
        return {
            "model_version": self.MODEL_VERSION,
            "company_id": company_id,
            "question": question,
            "assumptions": assumptions,
            "iterations": int(iterations),
            "problem": problem,
            "cause": f"Decision Scenarios classified the business as {regime} and ranked policy-safe responses against downside exposure.",
            "impact": {
                "regime": preview.get("regime"),
                "baseline_rrs": preview.get("baseline_rrs"),
                "safe_candidate_count": preview.get("safe_candidate_count"),
                "used_safe_filter": preview.get("used_safe_filter"),
            },
            "recommended_decision": (top or {}).get("strategy_name"),
            "expected_outcome": {
                "probability_of_success": (top or {}).get("probability_of_success"),
                "expected_revenue_impact_pct": (top or {}).get("expected_revenue_impact_pct"),
                "risk_reduction_score": (top or {}).get("risk_reduction_score"),
                "downside_probability": (top or {}).get("downside_probability"),
            },
            "ranked_strategies": ranking_rows,
        }
