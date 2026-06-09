"""
HierarchicalRiskService — business-standard risk indices v2.

Formula sources:
  Concentration Risk  — US DOJ HHI (Merger Guidelines 2023)
  Operational Vol     — Basel III daily CV + parametric VaR-95
  Structural Risk     — Modified Altman Z-Score for SaaS revenue
  Growth Fragility    — a16z / Sequoia SaaS revenue-quality framework
  Portfolio Risk      — Bessemer Venture Partners ARR durability weighting
"""
from __future__ import annotations

import math
import statistics
from datetime import date
from typing import Dict, List

from app.services.kpi_engine import KPIEngine
from app.services.scoring_engine import ScoringEngine


# ── Pure math helpers ─────────────────────────────────────────────────────────

def _clamp(v: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, v))


def _cv(values: List[float]) -> float:
    """Coefficient of variation as a percentage (sample std dev, n-1 denominator)."""
    if len(values) < 2:
        return 0.0
    mean = sum(values) / len(values)
    if mean == 0:
        return 0.0
    return (statistics.stdev(values) / mean) * 100


def _var95_ratio(values: List[float]) -> float:
    """
    Parametric VaR-95 tail loss as % of mean.
    Under a normal distribution: VaR-95 = mean − 1.645 × σ,
    so the downside loss ratio = 1.645 × CV.
    Uses sample std dev (n-1) per Basel III convention for finite samples.
    """
    if len(values) < 2:
        return 0.0
    mean = sum(values) / len(values)
    if mean == 0:
        return 0.0
    std  = statistics.stdev(values)
    var  = mean - 1.645 * std
    return max(0.0, (mean - var) / mean * 100)


def _normalize_volatility(daily_cv: float, var_ratio: float) -> float:
    """
    Sigmoid-based operational volatility score replacing the linear-clamp formula.
    The linear formula (CV*0.6 + VaR*0.4) saturates at 100 for any daily CV > 79.5%,
    which is common in B2B transaction data and masks genuine score differences.

    Sigmoid mapping: score = 100 * (1 - e^(-raw / 150))
    Calibration constant 150: raw_composite=150 → score≈63; at daily_cv=100%
    raw_composite=125.8 → score≈56, landing in the expected B2B elevated range.
    Hard cap at 95 preserves headroom for compound shock scenarios.
    """
    raw_composite = daily_cv * 0.6 + var_ratio * 0.4
    score = 100.0 * (1.0 - math.exp(-raw_composite / 150.0))
    return min(95.0, score)


def _hhi_score(raw_hhi: float) -> float:
    """
    Normalize raw HHI (sum of squared percentage shares, range 0-10000)
    against the DOJ 'highly concentrated' threshold of 2500.
    Returns a 0-100 risk score.
    """
    return min(100.0, (raw_hhi / 2500.0) * 100.0)


def _linear_trend_slope(values: List[float]) -> float:
    """
    Slope of least-squares regression on the value series,
    normalized by the series mean. Positive = upward trend.
    """
    n = len(values)
    if n < 2:
        return 0.0
    x_mean = (n - 1) / 2.0
    y_mean = sum(values) / n
    num = sum((i - x_mean) * (v - y_mean) for i, v in enumerate(values))
    den = sum((i - x_mean) ** 2 for i in range(n))
    if den == 0:
        return 0.0
    slope = num / den
    return slope / max(1.0, abs(y_mean))


def _q4_revenue_pct(monthly_trend: list) -> float:
    """Q4 (Oct + Nov + Dec) revenue as % of full-year total."""
    total = sum(m["revenue"] for m in monthly_trend if m.get("revenue"))
    q4    = sum(m["revenue"] for m in monthly_trend
                if m.get("month") in (10, 11, 12) and m.get("revenue"))
    return (q4 / total * 100) if total else 0.0


def risk_label(score: float) -> str:
    """Consistent 4-tier label for any 0-100 risk index."""
    if score < 25:
        return "Low"
    if score < 40:
        return "Moderate"
    if score < 60:
        return "Elevated"
    return "High"


def rdi_label(score: float) -> str:
    """5-tier durability label for the RDI score (higher = more durable = better)."""
    if score >= 75:
        return "Strong"
    if score >= 60:
        return "Stable"
    if score >= 45:
        return "Guarded"
    if score >= 30:
        return "Fragile"
    return "Critical"


# ── Service ───────────────────────────────────────────────────────────────────

class HierarchicalRiskService:
    def __init__(self, kpi_engine: KPIEngine):
        self.kpi     = kpi_engine
        self.scoring = ScoringEngine()

    def compute(self, company_id: int, as_of_date: date | None = None) -> Dict:
        # ── Gather all KPI data ───────────────────────────────────────────────
        growth_metrics  = self.kpi.growth_metrics(company_id=company_id, as_of_date=as_of_date)
        top_products    = self.kpi.top_products(company_id=company_id, as_of_date=as_of_date)
        geo_data        = self.kpi.revenue_by_city(company_id=company_id, as_of_date=as_of_date)
        hourly_data     = self.kpi.hourly_distribution(company_id=company_id, as_of_date=as_of_date)
        customer_data   = self.kpi.customer_concentration(company_id=company_id, limit=10,
                                                          as_of_date=as_of_date)
        daily_revenues  = self.kpi.daily_revenue_series(company_id=company_id, as_of_date=as_of_date)
        margin_data     = self.kpi.margin_metrics(company_id=company_id, as_of_date=as_of_date)
        monthly_trend   = self.kpi.monthly_trend(company_id=company_id, as_of_date=as_of_date)

        # ── ScoringEngine component scores (unchanged, kept for backward compat) ─
        growth_score        = self.scoring.growth_score(growth_metrics)
        stability_score     = self.scoring.stability_score(hourly_data, growth_metrics)
        concentration_score = self.scoring.product_diversification_score(top_products)
        geo_score           = self.scoring.geographic_score(geo_data)
        ops_score           = self.scoring.operational_efficiency(hourly_data)

        # ── Extract raw KPI values ────────────────────────────────────────────
        growth_std      = float(growth_metrics.get("growth_std_dev", 0.0))
        avg_growth      = float(growth_metrics.get("average_monthly_growth", 0.0))
        positive_ratio  = float(growth_metrics.get("positive_growth_month_ratio_percent", 0.0))

        prod_summary    = top_products.get("concentration_summary", {})
        product_hhi_raw = float(prod_summary.get("hhi_index", 0.0))

        cust_summary        = customer_data.get("concentration_summary", {})
        customer_hhi_raw    = float(cust_summary.get("customer_hhi_index", 0.0))
        top_10_customer_pct = sum(
            c.get("revenue_share_percent", 0.0)
            for c in customer_data.get("top_customers", [])
        )

        margin_cv = float(margin_data.get("margin_cv", 0.0))

        q4_pct           = _q4_revenue_pct(monthly_trend)
        monthly_revenues = [m["revenue"] for m in monthly_trend if m.get("revenue") is not None]

        hourly_buckets   = len(hourly_data.get("hourly_data", []))
        hourly_volatility = float(hourly_data.get("timing_insight", {}).get(
            "revenue_volatility_index", 0.0))

        # ══════════════════════════════════════════════════════════════════════
        # INDEX 1 — Concentration Risk (US DOJ HHI standard)
        # Formula: HHI normalized against DOJ "highly concentrated" threshold
        # of 2500 (where market shares are expressed as whole percentages 0-100,
        # giving HHI range of 0-10000). Both customer and product dependency
        # are combined; customer dependency is weighted higher because revenue
        # loss from a single departing customer is typically more acute than
        # product mix shift.
        # ══════════════════════════════════════════════════════════════════════
        product_hhi_score  = _hhi_score(product_hhi_raw)
        customer_hhi_score = _hhi_score(customer_hhi_raw)

        concentration_risk_index = _clamp(
            customer_hhi_score * 0.6 + product_hhi_score * 0.4
        )

        # ══════════════════════════════════════════════════════════════════════
        # INDEX 2 — Operational Volatility (Basel III daily CV + VaR-95)
        # Primary signal: daily revenue CV and parametric VaR-95 ratio.
        # This works even when timestamps carry no intra-day hour information
        # (bare dates), making it robust to CSV ingestion patterns.
        # Hourly distribution is added as a 25% bonus signal only when real
        # intra-day timestamps produce more than one hour bucket.
        # ══════════════════════════════════════════════════════════════════════
        if len(daily_revenues) >= 2:
            daily_cv    = _cv(daily_revenues)
            var_ratio   = _var95_ratio(daily_revenues)
            base_vol    = _normalize_volatility(daily_cv, var_ratio)
        else:
            base_vol = 0.0

        if hourly_buckets > 1:
            hourly_bonus          = _clamp(hourly_volatility * 100)
            operational_risk_index = _clamp(base_vol * 0.75 + hourly_bonus * 0.25)
        else:
            operational_risk_index = base_vol

        # ══════════════════════════════════════════════════════════════════════
        # INDEX 3 — Structural Risk (Modified Altman Z-Score for SaaS)
        # Four signals describe revenue-structure quality:
        #   growth_score   — avg MoM growth converted to 0-100 scale
        #   margin_stab    — how stable gross margin is day-over-day (low CV = good)
        #   mom_consistency — % of months with positive growth
        #   trend_score    — linear regression slope (positive = upward trend)
        # Structural Risk = 100 − quality_score (higher risk = weaker structure).
        # ══════════════════════════════════════════════════════════════════════
        revenue_growth_score = _clamp(avg_growth * 5)
        margin_stability     = _clamp(100 - margin_cv * 2)
        mom_consistency      = positive_ratio

        trend_slope = _linear_trend_slope(monthly_revenues)
        trend_score = _clamp(50 + trend_slope * 1000)

        raw_quality = (
            revenue_growth_score * 0.30
            + margin_stability   * 0.25
            + mom_consistency    * 0.25
            + trend_score        * 0.20
        )
        # Floor at 25 so that structural_risk_index is capped at 75.
        # Prevents extreme crash scenarios (all components at zero) from
        # producing unrealistic 90+ scores — even the weakest business
        # retains some non-zero structural quality.
        quality_score = max(25.0, raw_quality)
        structural_risk_index = _clamp(100 - quality_score)

        # ══════════════════════════════════════════════════════════════════════
        # INDEX 4 — Growth Fragility (a16z / Sequoia SaaS framework)
        # Four independent fragility signals:
        #   growth_volatility — how erratic MoM growth is (high std = fragile)
        #   momentum_gap      — how many months had negative growth
        #   seasonal_dep      — Q4 over-concentration (any excess above 25% of rev)
        #   customer_dep      — top-10 customer revenue concentration
        # ══════════════════════════════════════════════════════════════════════
        growth_volatility = _clamp(growth_std * 2)            # 0-100 fragility score
        seasonal_dep      = _clamp((q4_pct - 25) * 2, 0, 100) # excess Q4 concentration
        customer_dep      = _clamp(top_10_customer_pct)

        growth_fragility_index = _clamp(
            growth_volatility          * 0.35
            + (100 - positive_ratio)   * 0.25
            + seasonal_dep             * 0.20
            + customer_dep             * 0.20
        )

        # ══════════════════════════════════════════════════════════════════════
        # Portfolio Risk / Durability Index (Bessemer Venture Partners ARR framework)
        # Weighted composite of the four indices above.
        # Concentration weighted highest (30%) — dependency is the #1 revenue risk.
        # Operational and Structural equal second (25% each) — they reflect
        # execution health and business-model stability.
        # Growth Fragility lowest (20%) — it overlaps with the other signals.
        # ══════════════════════════════════════════════════════════════════════
        portfolio_risk_index = round(
            concentration_risk_index * 0.30
            + operational_risk_index * 0.25
            + structural_risk_index  * 0.25
            + growth_fragility_index * 0.20,
            2,
        )

        # RDI is a DURABILITY score: higher = more resilient = better.
        # portfolio_risk_index is the inverse (higher = more risk), so we invert.
        rdi_score = round(100.0 - portfolio_risk_index, 2)

        return {
            "structural_risk_index":    round(structural_risk_index, 2),
            "operational_risk_index":   round(operational_risk_index, 2),
            "concentration_risk_index": round(concentration_risk_index, 2),
            "growth_fragility_index":   round(growth_fragility_index, 2),
            "portfolio_risk_index":     portfolio_risk_index,
            "rdi_score":                rdi_score,
            "rdi_label":                rdi_label(rdi_score),
            "risk_labels": {
                "structural":    risk_label(structural_risk_index),
                "operational":   risk_label(operational_risk_index),
                "concentration": risk_label(concentration_risk_index),
                "growth":        risk_label(growth_fragility_index),
                "portfolio":     risk_label(portfolio_risk_index),
            },
            "component_scores": {
                "growth_score":        growth_score,
                "stability_score":     stability_score,
                "concentration_score": concentration_score,
                "geo_score":           geo_score,
                "ops_score":           ops_score,
            },
        }
