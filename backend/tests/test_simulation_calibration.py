from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import models  # noqa: F401
from app.database import Base
from app.models.company import Company
from app.models.fact_daily_revenue import FactDailyRevenue
from app.models.fact_simulation_calibration import FactSimulationCalibration
from app.services.engines.forward_decision_engine import DecisionImpact, ScoreComponents
from app.services.engines.monte_carlo_engine import MonteCarloDecisionEngine
from app.services.intelligence.forecast_service import ForecastService
from app.services.platform.redis_cache_service import RedisCacheService
from app.services.simulation.simulation_calibration_service import (
    CalibrationArtifact,
    SimulationCalibrationService,
)


def _build_session():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    session = sessionmaker(bind=engine, autoflush=False, autocommit=False)()
    company = Company(name="Calibration Test Co")
    session.add(company)
    session.commit()
    session.refresh(company)
    return session, company


def _seed_daily_revenue(session, company_id: int, count: int = 120, with_outliers: bool = False):
    start = date(2025, 1, 1)
    for idx in range(count):
        base = 1000.0 + (idx * 6.0) + ((idx % 7) * 18.0)
        if with_outliers and idx in {35, 72, 96}:
            base *= 2.4
        session.add(
            FactDailyRevenue(
                company_id=company_id,
                date=start + timedelta(days=idx),
                total_revenue=base,
                total_orders=20 + (idx % 5),
                avg_order_value=base / max(1, (20 + (idx % 5))),
                volatility_index=0.0,
            )
        )
    session.commit()



def test_simulation_calibration_persists_and_returns_metadata():
    session, company = _build_session()
    try:
        RedisCacheService.delete_prefix(f"resilytics:simulation-calibration:c{company.id}:")
        _seed_daily_revenue(session, company.id, count=120)

        service = SimulationCalibrationService(session)
        calibration = service.get_calibration(company.id, "forecast", force_refresh=True)

        stored = session.query(FactSimulationCalibration).filter(
            FactSimulationCalibration.company_id == company.id,
            FactSimulationCalibration.model_scope == "forecast",
        ).all()

        assert calibration.sample_size == 120
        assert calibration.distribution_family in {"normal", "lognormal", "student_t"}
        assert calibration.reliability_score > 0.0
        assert calibration.parameter_json["seasonality_factors"]
        assert calibration.backtest_metrics_json["train_window_days"] == service.BACKTEST_TRAIN_WINDOW_DAYS
        assert len(stored) == 1
    finally:
        session.close()



def test_sparse_history_returns_provisional_fallback():
    session, company = _build_session()
    try:
        RedisCacheService.delete_prefix(f"resilytics:simulation-calibration:c{company.id}:")
        _seed_daily_revenue(session, company.id, count=20)

        calibration = SimulationCalibrationService(session).get_calibration(
            company.id,
            "scenario",
            force_refresh=True,
        )

        assert calibration.output_confidence_label == "provisional"
        assert calibration.status == "fallback"
        assert calibration.sample_size == 0
        assert calibration.calibration_warning
    finally:
        session.close()



def test_distribution_family_selection_uses_heavy_tail_threshold():
    session, company = _build_session()
    try:
        service = SimulationCalibrationService(session)
        assert service._select_distribution_family(model_scope="scenario", kurtosis=2.2, strictly_positive=False) == "student_t"
        assert service._select_distribution_family(model_scope="forecast", kurtosis=0.2, strictly_positive=True) == "lognormal"
        assert service._select_distribution_family(model_scope="shock", kurtosis=0.1, strictly_positive=False) == "normal"
    finally:
        session.close()



def test_forecast_preserves_legacy_keys_and_adds_calibration_metadata():
    session, company = _build_session()
    try:
        RedisCacheService.delete_prefix(f"resilytics:simulation-calibration:c{company.id}:")
        _seed_daily_revenue(session, company.id, count=140)

        payload = ForecastService(session).forecast_3m(company_id=company.id, simulations=300)

        assert "expected_total_revenue_3m" in payload
        assert "confidence_interval_3m" in payload
        assert "projection_3m" in payload
        assert "signals" in payload
        assert "distribution_family" in payload
        assert "reliability_score" in payload
        assert "output_confidence_label" in payload
        assert "backtest" in payload
        assert "confidence_gate" in payload
        assert "wmape" in payload["backtest"]
        assert payload["headline_metrics_ready"] is False
        assert payload["downside_probability_3m"] is None
        assert payload["directional_downside_probability_3m"] is None
    finally:
        session.close()


def test_forecast_shrinks_drift_and_surfaces_backtest_accuracy():
    session, company = _build_session()
    try:
        RedisCacheService.delete_prefix(f"resilytics:simulation-calibration:c{company.id}:")
        _seed_daily_revenue(session, company.id, count=220, with_outliers=True)

        payload = ForecastService(session).forecast_3m(company_id=company.id, simulations=400)

        baseline = float(payload["baseline_last_90d_revenue"])
        expected_total = float(payload["expected_total_revenue_3m"])
        assert payload["backtest"]["wmape"] is not None
        assert expected_total < baseline * 1.6
        assert expected_total > baseline * 0.7
        assert payload["signals"]["mean_reversion_strength"] > 0.0
        assert payload["signals"]["drift_shrink_factor"] > 0.0
    finally:
        session.close()



def test_confidence_gate_rejects_nonzero_but_weak_interval_coverage():
    gate = SimulationCalibrationService._confidence_gate(
        backtest={
            "coverage_90": 0.25,
            "coverage_95": 0.75,
            "wmape": 0.2,
            "sample_size": 4,
        },
        sample_size=180,
        reliability_score=0.8,
    )

    assert gate["coverage_ready"] is False
    assert gate["passed"] is False
    assert "below the auditable threshold" in gate["reason"]


def test_seeded_monte_carlo_is_deterministic_with_calibration_artifact():
    calibration = CalibrationArtifact.fallback(company_id=1, model_scope="scenario")
    baseline = ScoreComponents(
        growth=60.0,
        stability=63.0,
        concentration_risk=37.0,
        geo=58.0,
        ops=61.0,
        stress_resistance=59.0,
    )
    impact = DecisionImpact(
        name="Customer Churn Shock",
        delta_growth=-7.0,
        delta_stability=-4.5,
        delta_concentration=5.0,
        revenue_delta_percent=-14.0,
        margin_delta=-2.2,
        confidence=0.7,
    )

    engine_a = MonteCarloDecisionEngine(baseline, calibration=calibration, seed=19)
    engine_b = MonteCarloDecisionEngine(baseline, calibration=calibration, seed=19)

    result_a = engine_a.simulate_revenue_distribution(impact=impact, iterations=3000)
    result_b = engine_b.simulate_revenue_distribution(impact=impact, iterations=3000)

    assert result_a["expected_revenue_impact_pct"] == result_b["expected_revenue_impact_pct"]
    assert result_a["confidence_interval_95_pct"] == result_b["confidence_interval_95_pct"]
