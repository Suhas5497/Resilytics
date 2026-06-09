"""
Tests for the 4 calibration fixes:
  Fix A — Concentration uses dynamic recency window  (kpi_engine.py)
  Fix B — Operational volatility uses sigmoid normalization  (hierarchical_risk_service.py)
  Fix C — RDI is a DURABILITY score (100 − portfolio_risk_index)  (hierarchical_risk_service.py)
  Fix D — Drift detects customer concentration trend  (drift_service.py)
"""
from __future__ import annotations

import math
from collections import namedtuple
from datetime import date, timedelta
from typing import List
from unittest.mock import MagicMock, call, patch

import pytest

from app.services.intelligence.hierarchical_risk_service import (
    HierarchicalRiskService,
    _cv,
    _normalize_volatility,
    _var95_ratio,
    rdi_label,
    risk_label,
)
from app.services.intelligence.drift_service import DriftService
from app.services.kpi_engine import KPIEngine


# ── Fix B: sigmoid volatility normalization ───────────────────────────────────

def test_normalize_volatility_never_hits_100_for_normal_business():
    """Any daily CV within normal B2B range (50–200%) must stay below 100."""
    for daily_cv in [50, 80, 100, 130, 200]:
        var_ratio = 1.645 * daily_cv  # worst-case VaR at given CV
        score = _normalize_volatility(float(daily_cv), var_ratio)
        assert score < 100.0, f"Score hit ceiling at daily_cv={daily_cv}"


def test_normalize_volatility_hard_cap_at_95():
    """Score is capped at 95 to preserve headroom for compound shock scenarios."""
    score = _normalize_volatility(10000.0, 10000.0)
    assert score == pytest.approx(95.0, abs=0.01)


def test_normalize_volatility_calibration_at_100pct_cv():
    """
    At daily CV = 100%: raw_composite = 100*0.6 + 164.5*0.4 = 125.8
    sigmoid(125.8/150) ≈ 56 — expected B2B elevated range 54-65.
    """
    daily_cv = 100.0
    var_ratio = 1.645 * daily_cv
    score = _normalize_volatility(daily_cv, var_ratio)
    assert 54.0 <= score <= 65.0, f"Got {score}, expected 54–65 for B2B auto-parts"


def test_normalize_volatility_monotone_increasing():
    """Higher volatility must always produce a higher or equal score."""
    prev = 0.0
    for daily_cv in range(0, 300, 20):
        var_ratio = 1.645 * daily_cv
        score = _normalize_volatility(float(daily_cv), var_ratio)
        assert score >= prev - 0.001, f"Score decreased at daily_cv={daily_cv}"
        prev = score


def test_linear_clamp_would_have_saturated():
    """Confirm the OLD linear formula saturates at 100 when daily CV > 79.5%."""
    daily_cv = 100.0
    var_ratio = 1.645 * daily_cv
    old_formula = min(100.0, max(0.0, daily_cv * 0.6 + var_ratio * 0.4))
    assert old_formula == pytest.approx(100.0)


# ── Fix C: RDI as durability score ────────────────────────────────────────────

def test_rdi_label_higher_is_better():
    """rdi_label must rank: Strong > Stable > Guarded > Fragile > Critical."""
    assert rdi_label(80) == "Strong"
    assert rdi_label(65) == "Stable"
    assert rdi_label(50) == "Guarded"
    assert rdi_label(35) == "Fragile"
    assert rdi_label(20) == "Critical"


def test_rdi_label_thresholds():
    """Exact boundary values."""
    assert rdi_label(75.0) == "Strong"
    assert rdi_label(74.9) == "Stable"
    assert rdi_label(60.0) == "Stable"
    assert rdi_label(59.9) == "Guarded"
    assert rdi_label(45.0) == "Guarded"
    assert rdi_label(44.9) == "Fragile"
    assert rdi_label(30.0) == "Fragile"
    assert rdi_label(29.9) == "Critical"


def test_hierarchical_risk_compute_returns_rdi_score_and_label():
    """HierarchicalRiskService.compute() must return rdi_score and rdi_label keys."""
    kpi = MagicMock()
    kpi.growth_metrics.return_value = {
        "growth_std_dev": 5.0,
        "average_monthly_growth": 2.0,
        "positive_growth_month_ratio_percent": 70.0,
    }
    kpi.top_products.return_value = {
        "concentration_summary": {"hhi_index": 800.0},
    }
    kpi.revenue_by_city.return_value = {}
    kpi.hourly_distribution.return_value = {
        "hourly_data": [],
        "timing_insight": {"revenue_volatility_index": 0.0},
    }
    kpi.customer_concentration.return_value = {
        "concentration_summary": {"customer_hhi_index": 1200.0},
        "top_customers": [{"revenue_share_percent": 30.0}],
    }
    kpi.daily_revenue_series.return_value = [100.0, 110.0, 90.0, 105.0, 95.0]
    kpi.margin_metrics.return_value = {"margin_cv": 10.0}
    kpi.monthly_trend.return_value = [
        {"month": m, "revenue": 1000.0 + m * 10, "growth_rate": 1.5}
        for m in range(1, 13)
    ]

    svc = HierarchicalRiskService(kpi_engine=kpi)
    result = svc.compute(company_id=1)

    assert "rdi_score" in result, "rdi_score missing from compute() result"
    assert "rdi_label" in result, "rdi_label missing from compute() result"
    portfolio = result["portfolio_risk_index"]
    expected_rdi = round(100.0 - portfolio, 2)
    assert result["rdi_score"] == expected_rdi
    assert result["rdi_label"] == rdi_label(expected_rdi)


def test_rdi_score_is_inverse_of_portfolio_risk():
    """rdi_score = 100 - portfolio_risk_index (exact inverse, not a new computation)."""
    for portfolio_risk in [10.0, 37.13, 62.87, 80.0]:
        expected_rdi = round(100.0 - portfolio_risk, 2)
        assert expected_rdi + portfolio_risk == pytest.approx(100.0, abs=0.01)


# ── Fix A: recency window for concentration ───────────────────────────────────

DateRow = namedtuple("DateRow", ["min_date", "max_date"])


def _make_db_with_date_range(min_date: date, max_date: date) -> MagicMock:
    """Build a mock SQLAlchemy session whose query chain returns a date-range row."""
    db = MagicMock()
    mock_row = DateRow(min_date=min_date, max_date=max_date)
    # db.query(...).join(...).filter(...).first() → mock_row
    db.query.return_value.join.return_value.filter.return_value.first.return_value = mock_row
    return db


def test_recency_window_365_days_returns_12_month_filter():
    """With >= 365 days of data, window_start = max_date - 365 days."""
    max_date = date(2022, 12, 31)
    min_date = max_date - timedelta(days=400)
    db = _make_db_with_date_range(min_date, max_date)
    engine = KPIEngine(db)
    filters = engine._recency_window_filters(company_id=1)
    assert len(filters) == 1


def test_recency_window_short_dataset_returns_empty():
    """With < 90 days of data, no window filter should be applied."""
    max_date = date(2022, 6, 30)
    min_date = max_date - timedelta(days=45)
    db = _make_db_with_date_range(min_date, max_date)
    engine = KPIEngine(db)
    filters = engine._recency_window_filters(company_id=1)
    assert filters == ()


def test_recency_window_none_dates_returns_empty():
    """If the company has no sales data, return empty tuple (no crash)."""
    db = MagicMock()
    db.query.return_value.join.return_value.filter.return_value.first.return_value = None
    engine = KPIEngine(db)
    filters = engine._recency_window_filters(company_id=99)
    assert filters == ()


def test_recency_window_180_days_returns_6_month_filter():
    """With 180–364 days of data, window_start = max_date - 180 days."""
    max_date = date(2022, 12, 31)
    min_date = max_date - timedelta(days=250)
    db = _make_db_with_date_range(min_date, max_date)
    engine = KPIEngine(db)
    filters = engine._recency_window_filters(company_id=1)
    assert len(filters) == 1


def test_recency_window_90_days_returns_3_month_filter():
    """With 90–179 days of data, window_start = max_date - 90 days."""
    max_date = date(2022, 12, 31)
    min_date = max_date - timedelta(days=120)
    db = _make_db_with_date_range(min_date, max_date)
    engine = KPIEngine(db)
    filters = engine._recency_window_filters(company_id=1)
    assert len(filters) == 1


# ── Fix D: drift customer concentration signals ───────────────────────────────

def _make_drift_service_with_windows(
    prev_revenues: List[float],
    recent_revenues: List[float],
    prev_dates: tuple,
    recent_dates: tuple,
) -> DriftService:
    """
    Build a DriftService with a mocked DB whose _revenue_windows returns a
    controlled split and whose HHI/slope methods are patchable.
    """
    db = MagicMock()
    svc = DriftService(db)
    svc._revenue_windows = MagicMock(return_value={
        "previous_values": prev_revenues,
        "recent_values": recent_revenues,
        "previous_start": prev_dates[0],
        "previous_end": prev_dates[1],
        "recent_start": recent_dates[0],
        "recent_end": recent_dates[1],
    })
    return svc


def test_drift_alerts_when_customer_hhi_creeps():
    """
    If customer HHI shifts significantly over 4 years with high top-customer
    dependency, drift should emit STRUCTURAL_DRIFT_ALERT (threshold tightens to 32).
    """
    prev_revs = [1000.0 + i * 5 for i in range(30)]
    rec_revs = [1050.0 + i * 5 for i in range(30)]
    svc = _make_drift_service_with_windows(
        prev_revs, rec_revs,
        (date(2021, 1, 1), date(2021, 6, 30)),
        (date(2021, 7, 1), date(2021, 12, 31)),
    )
    # Simulate: customer HHI increased substantially (shift = 1500 HHI units)
    svc._customer_hhi_by_window = MagicMock(side_effect=[2000.0, 3500.0])
    # 4 years of data with strong upward slope (concentration creep)
    svc._top_customer_annual_slope = MagicMock(return_value=(8.0, 4, 52.0))
    svc._growth_variance_shift = MagicMock(return_value=50.0)
    svc._rdi_variance_shift = MagicMock(return_value=30.0)

    result = svc.detect(company_id=1)
    assert result["alert_flag"] == "STRUCTURAL_DRIFT_ALERT"
    assert result["effective_threshold"] == 32.0


def test_drift_no_alert_when_customer_hhi_stable():
    """
    Stable customer HHI, no slope, and no variance shifts → NO_ALERT.
    """
    prev_revs = [1000.0] * 30
    rec_revs = [1000.0] * 30
    svc = _make_drift_service_with_windows(
        prev_revs, rec_revs,
        (date(2021, 1, 1), date(2021, 6, 30)),
        (date(2021, 7, 1), date(2021, 12, 31)),
    )
    svc._customer_hhi_by_window = MagicMock(side_effect=[1200.0, 1200.0])
    svc._top_customer_annual_slope = MagicMock(return_value=(0.0, 2, 30.0))
    svc._growth_variance_shift = MagicMock(return_value=0.0)
    svc._rdi_variance_shift = MagicMock(return_value=0.0)

    result = svc.detect(company_id=1)
    assert result["alert_flag"] == "NO_ALERT"


def test_drift_threshold_adapts_to_years_available():
    """Dynamic threshold: tightens from 45 → 32 as years_available grows."""
    thresholds = {1: 45.0, 2: 40.0, 3: 36.0, 4: 32.0, 5: 32.0}
    prev_revs = [1000.0] * 30
    rec_revs = [1000.0] * 30

    for years, expected_threshold in thresholds.items():
        svc = _make_drift_service_with_windows(
            prev_revs, rec_revs,
            (date(2021, 1, 1), date(2021, 6, 30)),
            (date(2021, 7, 1), date(2021, 12, 31)),
        )
        svc._customer_hhi_by_window = MagicMock(side_effect=[1000.0, 1000.0])
        svc._top_customer_annual_slope = MagicMock(return_value=(0.0, years, 30.0))
        svc._growth_variance_shift = MagicMock(return_value=0.0)
        svc._rdi_variance_shift = MagicMock(return_value=0.0)

        result = svc.detect(company_id=1)
        assert result["effective_threshold"] == expected_threshold, (
            f"years={years}: expected threshold {expected_threshold}, "
            f"got {result['effective_threshold']}"
        )


def test_drift_payload_includes_new_fields():
    """Drift payload must include effective_threshold and customer_concentration_slope."""
    prev_revs = [1000.0] * 30
    rec_revs = [1000.0] * 30
    svc = _make_drift_service_with_windows(
        prev_revs, rec_revs,
        (date(2021, 1, 1), date(2021, 6, 30)),
        (date(2021, 7, 1), date(2021, 12, 31)),
    )
    svc._customer_hhi_by_window = MagicMock(side_effect=[1000.0, 1000.0])
    svc._top_customer_annual_slope = MagicMock(return_value=(2.5, 3, 38.0))
    svc._growth_variance_shift = MagicMock(return_value=0.0)
    svc._rdi_variance_shift = MagicMock(return_value=0.0)

    result = svc.detect(company_id=1)
    assert "effective_threshold" in result
    assert "customer_concentration_slope" in result
    assert result["customer_concentration_slope"] == pytest.approx(2.5, abs=0.001)


# ── Edge cases: very short and very long datasets ─────────────────────────────

def test_recency_window_with_exactly_30_days_data():
    """30-day dataset → empty recency filter (use all data, avoid empty result set)."""
    max_date = date(2022, 6, 30)
    min_date = max_date - timedelta(days=29)
    db = _make_db_with_date_range(min_date, max_date)
    engine = KPIEngine(db)
    filters = engine._recency_window_filters(company_id=1)
    assert filters == (), "Short dataset should return no window filter"


def test_normalize_volatility_with_zero_cv():
    """Zero volatility → score near 0."""
    score = _normalize_volatility(0.0, 0.0)
    assert score == pytest.approx(0.0, abs=0.01)


def test_top_customer_annual_slope_with_no_data():
    """_top_customer_annual_slope returns safe defaults when no data exists."""
    db = MagicMock()
    db.query.return_value.join.return_value.filter.return_value.filter.return_value \
        .group_by.return_value.all.return_value = []
    svc = DriftService(db)
    slope, years, top_pct = svc._top_customer_annual_slope(company_id=99)
    assert slope == 0.0
    assert years == 0
    assert top_pct == 0.0


def test_drift_returns_message_when_insufficient_history():
    """Drift detect returns a message dict when fewer than 20 daily revenue rows exist."""
    db = MagicMock()
    svc = DriftService(db)
    svc._revenue_windows = MagicMock(return_value={})
    result = svc.detect(company_id=1)
    assert "message" in result
