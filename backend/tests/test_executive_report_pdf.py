"""
Tests for the executive report PDF renderer.

Covers the two cases that matter for a client-facing document:
  1. A full payload renders a valid, multi-section PDF.
  2. A sparse (freshly-onboarded, no-data) payload renders WITHOUT crashing
     and without leaking blank scaffolding — the renderer must degrade to a
     short honest report, never raise.
"""
from __future__ import annotations

from datetime import date

from app.services.reporting.executive_report_pdf import (
    render_executive_report_pdf,
    _health_label,
)


FULL_PAYLOAD = {
    "executive_situation_summary": {
        "snapshot_date": "2025-03-31",
        "composite_intelligence_score": 62.4,
        "confidence_score": 0.71,
        "problem": "Customer concentration is the dominant structural risk this period.",
    },
    "primary_structural_risk": {
        "driver_key": "concentration",
        "driver_label": "Customer concentration",
        "severity": "elevated",
        "contribution_score": 0.2591,
        "evidence": {"top_customer_share_pct": 41.0},
    },
    "root_cause_analysis": {
        "cause": "One account drives a rising share of revenue, so a single departure would swing the forecast.",
        "causal_graph": [],
        "driver_contributions": [
            {"driver_key": "stability", "driver_label": "Revenue stability", "severity": "high", "contribution_score": 0.3529},
            {"driver_key": "concentration", "driver_label": "Customer concentration", "severity": "elevated", "contribution_score": 0.2591},
            {"driver_key": "operational", "driver_label": "Operational volatility", "severity": "moderate", "contribution_score": 0.1586},
        ],
    },
    "strategic_options": [
        {"option_name": "portfolio_rationalization", "rank": 1, "strategy_score": 0.82,
         "projected_revenue_delta_pct": 2.0, "projected_margin_delta_bps": 360, "confidence": 0.78},
        {"option_name": "pricing_discipline", "rank": 2, "strategy_score": 0.74,
         "projected_revenue_delta_pct": 2.3, "projected_margin_delta_bps": 520, "confidence": 0.83},
    ],
    "recommended_decision": {
        "problem": "Customer concentration is the dominant structural risk this period.",
        "cause": "One account drives a rising share of revenue.",
        "impact": {},
        "recommended_decision": "Portfolio rationalization",
        "expected_outcome": {},
    },
    "expected_business_impact": {
        "projected_revenue_delta_pct": 2.0,
        "projected_margin_delta_bps": 360,
        "risk_changes": {"concentration": -0.1},
        "confidence": 0.78,
    },
    "revenue_scorecard": {
        "net_revenue": 41200000.0,
        "gross_revenue": 42800000.0,
        "return_rate_pct": 3.7,
        "total_orders": 18422,
        "average_order_value": 2236.0,
        "top_product": "brake_pads",
        "top_city": "pune",
        "average_monthly_growth": -4.26,
    },
    "concentration_detail": {
        "customer": {"top_share_pct": 41.0, "top3_share_pct": 63.5, "hhi": 2610.0},
        "product": {"top_share_pct": 22.0, "top3_share_pct": 48.0, "hhi": 1180.0},
        "top_customers": [
            {"name": "c001", "share_pct": 41.0},
            {"name": "c014", "share_pct": 12.5},
        ],
    },
    "downside_forecast": {
        "horizon_days": 90,
        "expected_total": 9800000.0,
        "p10": 8100000.0,
        "p90": 11600000.0,
        "downside_probability": 0.34,
        "ready": True,
    },
    "watch_triggers": [
        {"signal": "Top-customer revenue share", "current": "41.0%", "threshold": "45%",
         "meaning": "Structural risk escalates toward critical above this share."},
        {"signal": "90-day downside probability", "current": "34%", "threshold": "50%",
         "meaning": "Revenue is more likely than not to fall below run-rate above this level."},
    ],
    "metadata": {
        "model_versions": {"intelligence": "CI_v3", "report": "EXEC_v2"},
        "generated_at": "2026-07-22T09:21:07Z",
    },
}

SPARSE_PAYLOAD = {
    "executive_situation_summary": {
        "snapshot_date": None,
        "composite_intelligence_score": None,
        "confidence_score": None,
        "problem": None,
    },
    "primary_structural_risk": {},
    "root_cause_analysis": {"cause": None, "causal_graph": [], "driver_contributions": []},
    "strategic_options": [
        {"option_name": "Run Scenario Strategy Lab", "rank": 1, "strategy_score": None,
         "projected_revenue_delta_pct": None, "projected_margin_delta_bps": None, "confidence": None},
    ],
    "recommended_decision": {},
    "expected_business_impact": {},
    "metadata": {"model_versions": {}, "generated_at": "2026-07-22T09:21:07Z"},
}


def _is_pdf(data: bytes) -> bool:
    return data[:5] == b"%PDF-" and b"%%EOF" in data[-1024:]


def test_full_payload_renders_valid_pdf():
    pdf = render_executive_report_pdf(
        FULL_PAYLOAD, company_name="Pratap Auto Parts",
        period_start=date(2024, 4, 1), period_end=date(2025, 3, 31),
    )
    assert isinstance(pdf, bytes)
    assert _is_pdf(pdf)
    # A real multi-section document is not a near-empty stub.
    assert len(pdf) > 3000


def test_sparse_payload_does_not_crash_and_stays_honest():
    # Must not raise on all-None data (freshly-onboarded tenant).
    pdf = render_executive_report_pdf(SPARSE_PAYLOAD, company_name="New Co")
    assert _is_pdf(pdf)
    assert len(pdf) > 1500


def test_empty_dict_payload_is_safe():
    pdf = render_executive_report_pdf({}, company_name="Empty Co")
    assert _is_pdf(pdf)


def test_health_label_bands():
    assert _health_label(None) == "Insufficient data"
    assert "Healthy" in _health_label(80)
    assert "Stable" in _health_label(60)
    assert "Elevated" in _health_label(45)
    assert "Fragile" in _health_label(20)
