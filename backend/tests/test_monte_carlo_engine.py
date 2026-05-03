from app.services.engines.forward_decision_engine import DecisionImpact, ScoreComponents
from app.services.engines.monte_carlo_engine import MonteCarloDecisionEngine
from app.services.simulation.simulation_calibration_service import CalibrationArtifact


def test_risk_profile_includes_probability_bands():
    baseline = ScoreComponents(
        growth=58.0,
        stability=62.0,
        concentration_risk=40.0,
        geo=55.0,
        ops=60.0,
        stress_resistance=57.0,
    )
    impact = DecisionImpact(
        name="Revenue Shock",
        delta_growth=-7.5,
        delta_stability=-4.0,
        delta_concentration=6.0,
        revenue_delta_percent=-12.0,
        margin_delta=-2.0,
        confidence=0.68,
    )

    engine = MonteCarloDecisionEngine(baseline, seed=7)
    profile = engine.simulate_risk_profile(impact=impact, iterations=2000)

    assert profile["iterations"] == 2000
    assert 0.0 <= profile["downside_probability"] <= 1.0
    assert len(profile["confidence_95_band"]) == 2
    assert len(profile["revenue_delta_ci_95"]) == 2
    assert "p95_revenue_delta_percent" in profile


def test_distribution_scales_to_ten_thousand_iterations():
    baseline = ScoreComponents(
        growth=61.0,
        stability=65.0,
        concentration_risk=35.0,
        geo=59.0,
        ops=63.0,
        stress_resistance=60.0,
    )
    impact = DecisionImpact(
        name="Mitigation Program",
        delta_growth=3.0,
        delta_stability=2.0,
        delta_concentration=-5.0,
        delta_geo=1.5,
        delta_ops=2.0,
        delta_stress=1.5,
        revenue_delta_percent=4.0,
        margin_delta=1.8,
        confidence=0.82,
    )

    engine = MonteCarloDecisionEngine(baseline, seed=11)
    distribution = engine.simulate_distribution(impact=impact, iterations=10000)

    assert distribution["iterations"] == 10000
    assert len(distribution["confidence_95_band"]) == 2
    assert len(distribution["revenue_delta_ci_95"]) == 2


def test_revenue_distribution_exposes_histogram_and_threshold_probabilities():
    baseline = ScoreComponents(
        growth=59.0,
        stability=63.0,
        concentration_risk=38.0,
        geo=57.0,
        ops=61.0,
        stress_resistance=58.0,
    )
    impact = DecisionImpact(
        name="Revenue Shock",
        delta_growth=-8.0,
        delta_stability=-5.0,
        delta_concentration=6.5,
        revenue_delta_percent=-15.0,
        margin_delta=-2.4,
        confidence=0.66,
    )

    engine = MonteCarloDecisionEngine(baseline, seed=17)
    distribution = engine.simulate_revenue_distribution(
        impact=impact,
        iterations=4000,
        downside_threshold_pct=-12.0,
        bins=16,
    )

    assert distribution["iterations"] == 4000
    assert distribution["downside_threshold_pct"] == -12.0
    assert 0.0 <= distribution["probability_revenue_decline_beyond_threshold"] <= 1.0
    assert len(distribution["confidence_interval_95_pct"]) == 2
    assert len(distribution["distribution_curve"]) == 16


def test_revenue_distribution_reports_net_shock_delta_vs_no_shock_baseline():
    baseline = ScoreComponents(
        growth=59.0,
        stability=63.0,
        concentration_risk=38.0,
        geo=57.0,
        ops=61.0,
        stress_resistance=58.0,
    )
    impact = DecisionImpact(
        name="Cost Increase Shock",
        delta_growth=-4.0,
        delta_stability=-3.0,
        delta_ops=-2.5,
        revenue_delta_percent=-9.0,
        margin_delta=-6.0,
        confidence=0.72,
    )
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

    engine = MonteCarloDecisionEngine(baseline, calibration=calibration, seed=23)
    distribution = engine.simulate_revenue_distribution(
        impact=impact,
        iterations=4000,
        downside_threshold_pct=-5.0,
        shock_context={"shock_type": "cost_increase", "percentage_change": 20.0},
    )

    assert distribution["shocked_expected_value"] > 0.0
    assert distribution["baseline_expected_value"] > distribution["shocked_expected_value"]
    assert distribution["expected_revenue_impact_pct"] < 0.0
    assert distribution["expected_value"] == distribution["expected_revenue_impact_pct"]
