from app.services.intelligence.strategy_optimization_service import StrategyOptimizationService


class StubPolicyEngine:
    def __init__(self, db, company_id, config):  # noqa: ANN001
        self.db = db
        self.company_id = company_id
        self.config = config

    def recommend(self, persist: bool = False):  # noqa: FBT002
        assert persist is False
        return {
            "regime": "stability_recovery",
            "baseline_rrs": 42.7,
            "safe_candidate_count": 2,
            "used_safe_filter": True,
            "baseline_components": {
                "concentration_risk": 71.3,
                "stress_resistance": 44.0,
            },
            "recommendations": [
                {
                    "decision": "Concentration Risk Reduction Program",
                    "rationale": "Primary response when the business is brittle or over-concentrated.",
                    "strategy_score": 3.18,
                    "is_safe_policy": True,
                    "deterministic_result": {
                        "expected_revenue_delta_percent": 2.5,
                        "expected_margin_delta": 2.0,
                        "delta_rrs": 8.4,
                        "confidence": 0.82,
                    },
                    "risk_profile": {
                        "downside_probability": 0.18,
                        "std_dev": 0.91,
                    },
                },
                {
                    "decision": "Operational Volatility Compression",
                    "rationale": "Stabilize execution first before forcing aggressive growth.",
                    "strategy_score": 2.94,
                    "is_safe_policy": True,
                    "deterministic_result": {
                        "expected_revenue_delta_percent": 2.0,
                        "expected_margin_delta": 3.5,
                        "delta_rrs": 7.1,
                        "confidence": 0.84,
                    },
                    "risk_profile": {
                        "downside_probability": 0.22,
                        "std_dev": 0.88,
                    },
                },
            ],
        }


def test_strategy_optimization_uses_decision_scenarios_policy_ordering():
    service = StrategyOptimizationService(db=None)  # type: ignore[arg-type]
    service.policy_engine_factory = StubPolicyEngine

    result = service.optimize(
        company_id=1,
        user_id=2,
        question="Which strategy should we prioritize?",
        assumptions={},
        iterations=1000,
    )

    assert result["recommended_decision"] == "Concentration Risk Reduction Program"
    assert result["impact"]["regime"] == "stability_recovery"
    assert result["ranked_strategies"][0]["rank"] == 1
    assert result["ranked_strategies"][0]["strategy_name"] == "Concentration Risk Reduction Program"
    assert result["ranked_strategies"][0]["strategy_score"] == 3.18
    assert result["ranked_strategies"][0]["expected_margin_impact_pct"] == 2.0
    assert result["ranked_strategies"][0]["playbook"]["summary"].startswith("Reduce dependence on a small set")
    assert result["ranked_strategies"][0]["playbook"]["primary_actions"][0].startswith("Shift demand toward secondary SKUs")
    assert result["ranked_strategies"][1]["rank"] == 2
    assert result["ranked_strategies"][1]["strategy_name"] == "Operational Volatility Compression"
