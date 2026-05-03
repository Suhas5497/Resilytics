from __future__ import annotations

import math
from typing import Any, Dict, List, Optional

import numpy as np

from app.services.engines.forward_decision_engine import (
    DecisionImpact,
    ForwardDecisionEngine,
    ScoreComponents,
)
from app.services.simulation.simulation_calibration_service import CalibrationArtifact


def _safe_float(value: float, default: float = 0.0) -> float:
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(numeric):
        return default
    return numeric


class MonteCarloDecisionEngine:
    """
    Calibration-aware probabilistic simulator for strategy, scenario, and shock analysis.
    """

    def __init__(
        self,
        baseline: ScoreComponents,
        calibration: Optional[CalibrationArtifact] = None,
        seed: Optional[int] = None,
    ):
        self.baseline = baseline
        self.forward_engine = ForwardDecisionEngine(baseline)
        self.calibration = calibration or CalibrationArtifact.fallback(company_id=0, model_scope="scenario")
        self.rng = np.random.default_rng(seed)

    @staticmethod
    def _quantile(values: np.ndarray, q: float) -> float:
        if values.size == 0:
            return 0.0
        return float(np.quantile(values, q))

    @staticmethod
    def _histogram(values: np.ndarray, bins: int = 24) -> List[Dict[str, float]]:
        if values.size == 0:
            return []
        bounded_bins = max(8, min(60, int(bins)))
        counts, edges = np.histogram(values, bins=bounded_bins)
        total = float(np.sum(counts)) or 1.0
        return [
            {
                "bin_start": round(float(edges[idx]), 4),
                "bin_end": round(float(edges[idx + 1]), 4),
                "probability": round(float(count) / total, 6),
            }
            for idx, count in enumerate(counts)
        ]

    def _base_scale(self, impact: DecisionImpact) -> float:
        impact = impact.normalized()
        confidence_penalty = max(0.15, 1.05 - impact.confidence)
        calibration_scale = max(
            0.01,
            _safe_float(
                self.calibration.parameter_json.get("robust_volatility"),
                _safe_float(self.calibration.parameter_json.get("volatility"), 0.08),
            ),
        )
        return max(0.01, min(0.6, calibration_scale * confidence_penalty))

    def _shock_multiplier(self, impact: DecisionImpact, shock_context: Optional[Dict[str, Any]] = None) -> float:
        if not shock_context:
            return 1.0
        shock_type = str(shock_context.get("shock_type") or "").strip().lower()
        mapping = {
            "revenue_decline": 1.25,
            "top_product_collapse": 1.40,
            "product_demand_collapse": 1.40,
            "customer_churn": 1.35,
            "cost_increase": 1.15,
            "marketing_budget_reduction": 1.20,
            "price_change": 1.10,
        }
        multiplier = mapping.get(shock_type, 1.0)
        severity = abs(_safe_float(shock_context.get("percentage_change"), abs(impact.revenue_delta_percent))) / 100.0
        return max(1.0, min(1.8, multiplier + (severity * 0.25)))

    def _draw_returns(
        self,
        impact: DecisionImpact,
        iterations: int,
        *,
        horizon_days: int = 1,
        strictly_positive: bool = False,
        shock_context: Optional[Dict[str, Any]] = None,
    ) -> np.ndarray:
        impact = impact.normalized()
        count = max(100, int(iterations))
        family = str(self.calibration.distribution_family or "normal")
        params = dict(self.calibration.parameter_json.get("distribution_parameters") or {})
        shock_multiplier = self._shock_multiplier(impact, shock_context)
        base_scale = self._base_scale(impact) * shock_multiplier

        mean_shift = (impact.revenue_delta_percent / 100.0) * 0.6
        if shock_context:
            shock_type = str(shock_context.get("shock_type") or "").strip().lower()
            if shock_type in {"revenue_decline", "product_demand_collapse", "customer_churn"}:
                mean_shift += (impact.revenue_delta_percent / 100.0) * 0.4
            elif shock_type == "marketing_budget_reduction":
                mean_shift += (impact.revenue_delta_percent / 100.0) * 0.25
            elif shock_type == "price_change":
                mean_shift += (impact.revenue_delta_percent / 100.0) * 0.2

        if family == "student_t":
            student = params.get("student_t") or {}
            df = max(2.5, _safe_float(student.get("df"), 8.0))
            loc = _safe_float(student.get("loc"), self.calibration.trimmed_mean_return) + mean_shift
            scale = max(0.005, _safe_float(student.get("scale"), base_scale)) * shock_multiplier
            draws = self.rng.standard_t(df=df, size=(count, horizon_days))
            returns = loc + (draws * scale)
        elif family == "lognormal" or strictly_positive:
            lognormal = params.get("lognormal") or {}
            mu = _safe_float(lognormal.get("mu"), 0.0) + mean_shift
            sigma = max(0.005, _safe_float(lognormal.get("sigma"), base_scale)) * shock_multiplier
            draws = self.rng.normal(loc=mu, scale=sigma, size=(count, horizon_days))
            returns = np.exp(draws) - 1.0
        else:
            normal = params.get("normal") or {}
            loc = _safe_float(normal.get("loc"), self.calibration.trimmed_mean_return) + mean_shift
            scale = max(0.005, _safe_float(normal.get("scale"), base_scale)) * shock_multiplier
            returns = self.rng.normal(loc=loc, scale=scale, size=(count, horizon_days))
        return returns

    def _sample_revenue_distribution(
        self,
        impact: DecisionImpact,
        iterations: int,
        *,
        shock_context: Optional[Dict[str, Any]] = None,
    ) -> np.ndarray:
        returns = self._draw_returns(impact, iterations, shock_context=shock_context)
        return np.clip(returns[:, 0] * 100.0, -95.0, 150.0)

    def _sample_margin_distribution(
        self,
        impact: DecisionImpact,
        iterations: int,
        *,
        shock_context: Optional[Dict[str, Any]] = None,
    ) -> np.ndarray:
        impact = impact.normalized()
        scale = max(0.15, (self._base_scale(impact) * 20.0) * self._shock_multiplier(impact, shock_context))
        mean = impact.margin_delta
        if shock_context and str(shock_context.get("shock_type") or "") == "cost_increase":
            mean += min(-0.5, impact.margin_delta * 0.35)
        return self.rng.normal(loc=mean, scale=scale, size=max(100, int(iterations)))

    def _sample_rrs_distribution(
        self,
        impact: DecisionImpact,
        iterations: int,
        *,
        shock_context: Optional[Dict[str, Any]] = None,
    ) -> np.ndarray:
        impact = impact.normalized()
        count = max(100, int(iterations))
        projected_components = self.forward_engine._apply_impact(impact)  # type: ignore[attr-defined]
        scale = self._base_scale(impact) * self._shock_multiplier(impact, shock_context)

        component_noise = self.rng.normal(loc=0.0, scale=scale, size=(count, 6))
        growth = np.clip(projected_components.growth + component_noise[:, 0] * 35.0, 0.0, 100.0)
        stability = np.clip(projected_components.stability + component_noise[:, 1] * 28.0, 0.0, 100.0)
        concentration = np.clip(projected_components.concentration_risk + component_noise[:, 2] * 24.0, 0.0, 100.0)
        geo = np.clip(projected_components.geo + component_noise[:, 3] * 20.0, 0.0, 100.0)
        ops = np.clip(projected_components.ops + component_noise[:, 4] * 22.0, 0.0, 100.0)
        stress = np.clip(projected_components.stress_resistance + component_noise[:, 5] * 24.0, 0.0, 100.0)

        projected_rrs = (
            0.30 * growth
            + 0.20 * stability
            + 0.20 * (100.0 - concentration)
            + 0.15 * geo
            + 0.10 * ops
            + 0.05 * stress
        )
        return np.clip(projected_rrs, 0.0, 100.0)

    def simulate_distribution(
        self,
        impact: DecisionImpact,
        iterations: int = 10000,
        *,
        shock_context: Optional[Dict[str, Any]] = None,
    ) -> Dict:
        profile = self.simulate_risk_profile(impact=impact, iterations=iterations, shock_context=shock_context)
        return {
            "mean_projected_rrs": profile["mean_projected_rrs"],
            "confidence_95_band": profile["confidence_95_band"],
            "std_dev": profile["std_dev"],
            "mean_revenue_delta_percent": profile["mean_revenue_delta_percent"],
            "revenue_delta_ci_95": profile["revenue_delta_ci_95"],
            "iterations": profile["iterations"],
            "distribution_family": profile["distribution_family"],
            "reliability_score": profile["reliability_score"],
            "output_confidence_label": profile["output_confidence_label"],
        }

    def simulate_revenue_distribution(
        self,
        impact: DecisionImpact,
        iterations: int = 10000,
        downside_threshold_pct: float = -15.0,
        bins: int = 24,
        *,
        shock_context: Optional[Dict[str, Any]] = None,
    ) -> Dict:
        count = max(100, int(iterations))
        threshold = -abs(float(downside_threshold_pct))
        if threshold == 0.0:
            threshold = -0.01

        shocked_revenue_samples = self._sample_revenue_distribution(impact, count, shock_context=shock_context)
        baseline_revenue_samples = self._sample_revenue_distribution(DecisionImpact(name="baseline"), count)
        revenue_samples = shocked_revenue_samples - baseline_revenue_samples
        margin_samples = self._sample_margin_distribution(impact, count, shock_context=shock_context)
        risk_profile = self.simulate_risk_profile(impact=impact, iterations=count, shock_context=shock_context)

        mean_revenue = float(np.mean(revenue_samples)) if revenue_samples.size else 0.0
        std_revenue = float(np.std(revenue_samples)) if revenue_samples.size else 0.0
        p05 = self._quantile(revenue_samples, 0.05)
        p10 = self._quantile(revenue_samples, 0.10)
        p50 = self._quantile(revenue_samples, 0.50)
        p90 = self._quantile(revenue_samples, 0.90)
        p95 = self._quantile(revenue_samples, 0.95)
        downside_probability = float(np.mean(revenue_samples <= threshold)) if revenue_samples.size else 0.0
        severe_threshold = threshold * 1.4
        severe_downside_probability = float(np.mean(revenue_samples <= severe_threshold)) if revenue_samples.size else 0.0

        mean_margin = float(np.mean(margin_samples)) if margin_samples.size else 0.0

        return {
            "iterations": count,
            "expected_value": round(mean_revenue, 4),
            "baseline_expected_value": round(float(np.mean(baseline_revenue_samples)) if baseline_revenue_samples.size else 0.0, 4),
            "shocked_expected_value": round(float(np.mean(shocked_revenue_samples)) if shocked_revenue_samples.size else 0.0, 4),
            "median": round(p50, 4),
            "std_dev": round(std_revenue, 4),
            "p05": round(p05, 4),
            "p10": round(p10, 4),
            "p50": round(p50, 4),
            "p90": round(p90, 4),
            "p95": round(p95, 4),
            "downside_probability": round(downside_probability, 4),
            "expected_revenue_impact_pct": round(mean_revenue, 4),
            "confidence_interval_95_pct": [round(p05, 4), round(p95, 4)],
            "probability_revenue_decline_beyond_threshold": round(downside_probability, 4),
            "downside_threshold_pct": round(threshold, 4),
            "severe_downside_threshold_pct": round(severe_threshold, 4),
            "severe_downside_probability": round(severe_downside_probability, 4),
            "revenue_std_dev": round(std_revenue, 4),
            "expected_margin_impact_bps": round(mean_margin * 100.0, 2),
            "risk_volatility": round(_safe_float(risk_profile.get("std_dev")), 4),
            "downside_probability_rrs": round(_safe_float(risk_profile.get("downside_probability")), 4),
            "distribution_curve": self._histogram(revenue_samples, bins=bins),
            "distribution_family": self.calibration.distribution_family,
            "reliability_score": round(_safe_float(self.calibration.reliability_score), 4),
            "sample_size": int(self.calibration.sample_size),
            "coverage_90": self.calibration.backtest_metrics_json.get("coverage_90"),
            "coverage_95": self.calibration.backtest_metrics_json.get("coverage_95"),
            "output_confidence_label": self.calibration.output_confidence_label,
            "calibration_warning": self.calibration.calibration_warning,
        }

    def simulate_risk_profile(
        self,
        impact: DecisionImpact,
        iterations: int = 10000,
        *,
        shock_context: Optional[Dict[str, Any]] = None,
    ) -> Dict:
        count = max(100, int(iterations))
        rrs_samples = self._sample_rrs_distribution(impact, count, shock_context=shock_context)
        revenue_samples = self._sample_revenue_distribution(impact, count, shock_context=shock_context)
        margin_samples = self._sample_margin_distribution(impact, count, shock_context=shock_context)

        mean_rrs = float(np.mean(rrs_samples)) if rrs_samples.size else 0.0
        std_rrs = float(np.std(rrs_samples)) if rrs_samples.size else 0.0
        base_rrs = _safe_float(self.forward_engine.base_rrs)
        downside_probability = float(np.mean(rrs_samples < base_rrs)) if rrs_samples.size else 1.0

        mean_revenue_delta = float(np.mean(revenue_samples)) if revenue_samples.size else 0.0
        mean_margin_delta = float(np.mean(margin_samples)) if margin_samples.size else 0.0

        return {
            "mean_projected_rrs": round(mean_rrs, 2),
            "confidence_95_band": [
                round(self._quantile(rrs_samples, 0.05), 2),
                round(self._quantile(rrs_samples, 0.95), 2),
            ],
            "std_dev": round(std_rrs, 2),
            "downside_probability": round(downside_probability, 4),
            "p10_projected_rrs": round(self._quantile(rrs_samples, 0.10), 2),
            "p50_projected_rrs": round(self._quantile(rrs_samples, 0.50), 2),
            "p90_projected_rrs": round(self._quantile(rrs_samples, 0.90), 2),
            "mean_revenue_delta_percent": round(mean_revenue_delta, 4),
            "revenue_delta_ci_95": [
                round(self._quantile(revenue_samples, 0.05), 4),
                round(self._quantile(revenue_samples, 0.95), 4),
            ],
            "p05_revenue_delta_percent": round(self._quantile(revenue_samples, 0.05), 4),
            "p50_revenue_delta_percent": round(self._quantile(revenue_samples, 0.50), 4),
            "p95_revenue_delta_percent": round(self._quantile(revenue_samples, 0.95), 4),
            "mean_margin_delta": round(mean_margin_delta, 4),
            "margin_delta_ci_95": [
                round(self._quantile(margin_samples, 0.05), 4),
                round(self._quantile(margin_samples, 0.95), 4),
            ],
            "iterations": count,
            "distribution_family": self.calibration.distribution_family,
            "reliability_score": round(_safe_float(self.calibration.reliability_score), 4),
            "sample_size": int(self.calibration.sample_size),
            "coverage_90": self.calibration.backtest_metrics_json.get("coverage_90"),
            "coverage_95": self.calibration.backtest_metrics_json.get("coverage_95"),
            "output_confidence_label": self.calibration.output_confidence_label,
            "calibration_warning": self.calibration.calibration_warning,
        }
