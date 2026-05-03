from app.services.engines.forward_decision_engine import DecisionImpact, ScoreComponents
from app.services.simulation.strategic_shock_simulation_service import StrategicShockSimulationService
from app.services.simulation.simulation_calibration_service import CalibrationArtifact


def test_infer_shock_type_from_customer_churn_prompt():
    shock_type = StrategicShockSimulationService._infer_shock_type(
        "What happens if we lose our largest customer?",
        assumptions={},
    )
    assert shock_type == "customer_churn"


def test_infer_percentage_change_for_price_decrease_prompt():
    pct = StrategicShockSimulationService._infer_percentage_change(
        shock_type="price_change",
        question="What if we decrease price by 12%?",
        assumptions={},
        explicit_percentage_change=None,
    )
    assert pct == -12.0


def test_run_returns_ranked_mitigation_output_without_persistence():
    service = StrategicShockSimulationService(db=None)  # type: ignore[arg-type]

    service._build_baseline = lambda **kwargs: ScoreComponents(  # type: ignore[assignment]
        growth=60.0,
        stability=62.0,
        concentration_risk=42.0,
        geo=55.0,
        ops=58.0,
        stress_resistance=57.0,
    )
    service._strategy_learning_priors = lambda **kwargs: {}  # type: ignore[assignment]
    service._top_product_exposure = lambda **kwargs: ("SKU-A", 37.0)  # type: ignore[assignment]
    service._risk_impact_analysis = lambda **kwargs: {  # type: ignore[assignment]
        "baseline": {"business_health_score": 70.0},
        "simulated": {"business_health_score": 55.0},
        "metric_deltas": {"business_health_score": -15.0},
    }

    result = service.run(
        company_id=1,
        user_id=1,
        question="What happens if demand for our top product collapses 30%?",
        assumptions={},
        iterations=2000,
        persist=False,
    )

    assert result["status"] == "completed"
    assert result["shock_run_id"]
    assert result["problem"]
    assert result["cause"]
    assert "projected_revenue_delta_pct" in result["impact"]
    assert len(result["ranked_strategies"]) >= 3
    assert result["ranked_strategies"][0]["rank"] == 1
    assert result["recommended_decision"] == result["ranked_strategies"][0]["strategy_name"]


def test_cost_increase_shock_reports_negative_revenue_delta_even_with_positive_baseline_growth(monkeypatch):
    calibration = CalibrationArtifact(
        company_id=1,
        model_scope="shock",
        model_version="test",
        distribution_family="normal",
        train_start_date=None,
        train_end_date=None,
        sample_size=180,
        reliability_score=0.8,
        output_confidence_label="auditable",
        status="ready",
        parameter_json={
            "trimmed_mean_return": 0.18,
            "robust_volatility": 0.02,
            "seasonality_factors": {str(idx): 1.0 for idx in range(7)},
            "distribution_parameters": {
                "normal": {"loc": 0.18, "scale": 0.02},
            },
        },
        backtest_metrics_json={"coverage_90": 0.9, "coverage_95": 0.95},
    )

    monkeypatch.setattr(
        "app.services.simulation.simulation_calibration_service.SimulationCalibrationService.get_calibration",
        lambda self, company_id, model_scope, force_refresh=False: calibration,
    )

    service = StrategicShockSimulationService(db=None)  # type: ignore[arg-type]
    service._build_baseline = lambda **kwargs: ScoreComponents(  # type: ignore[assignment]
        growth=60.0,
        stability=62.0,
        concentration_risk=42.0,
        geo=55.0,
        ops=58.0,
        stress_resistance=57.0,
    )
    service._strategy_learning_priors = lambda **kwargs: {}  # type: ignore[assignment]
    service._top_product_exposure = lambda **kwargs: ("SKU-A", 37.0)  # type: ignore[assignment]
    service._risk_impact_analysis = lambda **kwargs: {  # type: ignore[assignment]
        "baseline": {"business_health_score": 70.0},
        "simulated": {"business_health_score": 55.0},
        "metric_deltas": {"business_health_score": -15.0},
    }

    result = service.run(
        company_id=1,
        user_id=1,
        question="What happens if costs increase 20%?",
        shock_type="cost_increase",
        percentage_change=20,
        assumptions={},
        iterations=2000,
        persist=False,
    )

    assert result["impact"]["projected_revenue_delta_pct"] < 0.0
    assert result["revenue_distribution"]["expected_revenue_impact_pct"] < 0.0
