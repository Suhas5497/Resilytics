from app.services.intelligence.insight_narration_engine import InsightNarrationEngine


class _StubIntelligence:
    def latest_with_details(self, company_id: int):  # noqa: ARG002
        return {
            "problem": "Revenue fragility is elevated.",
            "cause": "Top products are over-concentrated.",
            "impact": {"downside_probability_3m": 0.31},
            "recommended_decision": {"primary": "Diversify SKU concentration."},
            "expected_outcome": {"projected_downside_reduction_pct": 18.0},
            "metrics": {
                "composite_intelligence_score": 68.2,
                "revenue_fragility_index": 61.3,
                "sku_dependency_risk": 57.7,
                "operational_volatility_score": 44.0,
            },
            "driver_contributions": [
                {"driver_label": "Revenue Fragility Index", "contribution_score": 61.3}
            ],
        }

    def compute(self, company_id: int, persist: bool = False):  # noqa: ARG002
        return self.latest_with_details(company_id)


class _StubStrategy:
    def optimize(self, **kwargs):  # noqa: ANN003, ANN201
        return {
            "ranked_strategies": [
                {
                    "strategy_name": "Retention + Pricing Defense",
                    "expected_revenue_impact_pct": 3.7,
                    "probability_of_success": 0.78,
                }
            ]
        }


def test_insight_narration_engine_generates_structured_output():
    engine = InsightNarrationEngine.__new__(InsightNarrationEngine)
    engine.intelligence = _StubIntelligence()
    engine.strategy = _StubStrategy()

    result = InsightNarrationEngine.generate(
        engine,
        company_id=1,
        question="What strategy reduces risk fastest?",
        assumptions={},
        include_strategy=True,
    )

    assert result["situation"]
    assert result["problem"]
    assert result["cause"]
    assert result["impact"]
    assert result["recommended_action"] == "Retention + Pricing Defense"
