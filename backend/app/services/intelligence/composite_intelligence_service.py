from __future__ import annotations

from datetime import date
import json
import math
import statistics
from typing import Any, Dict, List

from sqlalchemy.orm import Session

from app.models.fact_intelligence_snapshot import FactIntelligenceSnapshot
from app.models.fact_risk_driver_contribution import FactRiskDriverContribution
from app.models.fact_root_cause_graph import FactRootCauseGraph
from app.services.intelligence.forecast_service import ForecastService
from app.services.intelligence.hierarchical_risk_service import risk_label
from app.services.kpi_engine import KPIEngine


def _clamp(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, float(value)))


def _clamp01(value: float) -> float:
    return _clamp(value, 0.0, 1.0)


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _safe_json_loads(payload: Any, default: Any) -> Any:
    if payload is None:
        return default
    if isinstance(payload, (dict, list)):
        return payload
    if not isinstance(payload, str):
        return default
    try:
        return json.loads(payload)
    except json.JSONDecodeError:
        return default


def _risk_severity(value: float) -> str:
    """Delegates to the canonical 0-100 risk-index labeler (hierarchical_risk_service.risk_label)
    so driver severity uses the same vocabulary/thresholds as the rest of the risk surface."""
    return risk_label(value).lower()


class CompositeIntelligenceService:
    """
    Computes and persists v2 executive decision intelligence snapshots.
    """

    MODEL_VERSION = "INTELLIGENCE_v2"
    _RISK_DRIVER_KEYS = (
        "revenue_fragility_index",
        "sku_dependency_risk",
        "geographic_exposure_risk",
        "operational_volatility_score",
    )

    def __init__(self, db: Session):
        self.db = db
        self.kpi = KPIEngine(db)
        self.forecast = ForecastService(db)

    def compute(
        self,
        *,
        company_id: int,
        persist: bool = False,
        as_of_date: date | None = None,
    ) -> Dict[str, Any]:
        snapshot = self.kpi.revenue_snapshot(company_id=company_id, as_of_date=as_of_date)
        growth_metrics = self.kpi.growth_metrics(company_id=company_id, as_of_date=as_of_date)
        top_products = self.kpi.top_products(company_id=company_id, as_of_date=as_of_date)
        customer_data = self.kpi.customer_concentration(company_id=company_id, as_of_date=as_of_date)
        geo_data = self.kpi.revenue_by_city(company_id=company_id, as_of_date=as_of_date)
        hourly_data = self.kpi.hourly_distribution(company_id=company_id, as_of_date=as_of_date)
        daily_revenues = self.kpi.daily_revenue_series(company_id=company_id, as_of_date=as_of_date)
        monthly = self.kpi.monthly_trend(company_id=company_id, as_of_date=as_of_date)
        forecast = self.forecast.forecast_3m(company_id=company_id, as_of_date=as_of_date)

        avg_growth = _safe_float(growth_metrics.get("average_monthly_growth"))
        growth_std = _safe_float(growth_metrics.get("growth_std_dev"))
        positive_ratio = _safe_float(growth_metrics.get("positive_growth_month_ratio_percent"), 50.0)
        top1 = _safe_float(top_products.get("concentration_summary", {}).get("top_1_product_share_percent"))
        top3 = _safe_float(top_products.get("concentration_summary", {}).get("top_3_product_share_percent"))
        hhi = _safe_float(top_products.get("concentration_summary", {}).get("hhi_index"))
        top_customer_share = _safe_float(customer_data.get("concentration_summary", {}).get("top_customer_share_percent"))
        top_city_share = _safe_float(geo_data.get("geographic_summary", {}).get("top_city_share_percent"))
        geo_hhi = _safe_float(geo_data.get("geographic_summary", {}).get("geographic_hhi_index"))
        volatility = _safe_float(hourly_data.get("timing_insight", {}).get("revenue_volatility_index"))
        total_orders = int(_safe_float(snapshot.get("total_orders")))
        aov = _safe_float(snapshot.get("average_order_value"))

        forecast_downside_probability = forecast.get("downside_probability_3m")
        downside_probability_available = forecast_downside_probability is not None
        downside_probability = _safe_float(forecast_downside_probability, 0.5)
        trend_strength = _safe_float(
            forecast.get("signals", {}).get("trend_strength_ratio"),
            0.0,
        )

        # Log-normalize AOV so any AOV > Rs. 2000 doesn't pin the term to 100.
        # log1p(10_000_000) ≈ 16.12 anchors the scale at a Rs. 1 Cr AOV ceiling.
        aov_score = _clamp(math.log1p(max(0.0, aov)) / math.log1p(10_000_000) * 100)
        business_health_score = _clamp(
            0.30 * _clamp(50 + (avg_growth * 5.0))
            + 0.20 * positive_ratio
            + 0.20 * _clamp(100 - (growth_std * 3.0))
            + 0.15 * aov_score
            + 0.15 * _clamp(100 - downside_probability * 100.0)
        )
        revenue_fragility_index = _clamp(
            0.40 * top1
            + 0.20 * top3
            + 0.25 * _clamp(hhi / 25.0)    # DOJ HHI: hhi/2500*100 = hhi/25 (shares as 0-100)
            + 0.15 * _clamp(downside_probability * 100.0)
        )
        sku_dependency_risk = _clamp((0.65 * top1) + (0.35 * top3))
        growth_momentum_signal = _clamp(
            0.45 * _clamp(50 + avg_growth * 5.0)
            + 0.25 * positive_ratio
            + 0.15 * _clamp(100 - growth_std * 4.0)
            + 0.15 * _clamp(50 + trend_strength * 1200.0)
        )
        geographic_exposure_risk = _clamp((0.55 * top_city_share) + (0.45 * _clamp(geo_hhi / 25.0)))

        # Operational volatility: use daily CV + parametric VaR-95 as primary signal (Basel III).
        # Hourly volatility is added as a 25% bonus only when real intra-day timestamps exist.
        # This prevents CSV uploads with bare dates (hour_of_day=0 for all rows) from
        # producing a false operational volatility of 0.00.
        if len(daily_revenues) >= 2:
            _daily_mean = sum(daily_revenues) / len(daily_revenues)
            if _daily_mean > 0:
                _daily_cv = statistics.stdev(daily_revenues) / _daily_mean * 100
                _var_ratio = 1.645 * _daily_cv
                _base_vol = _clamp(_daily_cv * 0.6 + _var_ratio * 0.4)
            else:
                _base_vol = 0.0
        else:
            _base_vol = 0.0

        _hourly_buckets = len(hourly_data.get("hourly_data", []))
        if _hourly_buckets > 1:
            operational_volatility_score = _clamp(_base_vol * 0.75 + _clamp(volatility * 100) * 0.25)
        else:
            operational_volatility_score = _base_vol

        confidence_score = _clamp01(
            0.45 * _clamp01(total_orders / 1000.0)
            + 0.35 * _clamp01(len(monthly) / 12.0)
            + 0.20 * (1.0 if "downside_probability_3m" in forecast else 0.0)
        )

        composite_raw = (
            0.22 * business_health_score
            + 0.18 * (100.0 - revenue_fragility_index)
            + 0.12 * (100.0 - sku_dependency_risk)
            + 0.18 * growth_momentum_signal
            + 0.15 * (100.0 - geographic_exposure_risk)
            + 0.15 * (100.0 - operational_volatility_score)
        )
        composite_intelligence_score = _clamp(composite_raw * (0.7 + 0.3 * confidence_score))

        risk_surface = {
            "revenue_fragility_index": revenue_fragility_index,
            "sku_dependency_risk": sku_dependency_risk,
            "geographic_exposure_risk": geographic_exposure_risk,
            "operational_volatility_score": operational_volatility_score,
        }
        dominant_risk = max(risk_surface.items(), key=lambda item: item[1])[0]

        cause_tokens: List[str] = []
        if top1 >= 45:
            cause_tokens.append("High top-SKU concentration")
        if top_customer_share >= 35:
            cause_tokens.append("High top-customer concentration")
        if top_city_share >= 40:
            cause_tokens.append("Regional revenue concentration")
        if volatility >= 0.35:
            cause_tokens.append("Elevated operational volatility")
        if downside_probability_available and downside_probability >= 0.30:
            cause_tokens.append("High downside probability in 90-day forecast")
        if not cause_tokens:
            cause_tokens.append("No single dominant instability detected")

        problem = (
            "Composite intelligence score is below executive target."
            if composite_intelligence_score < 75
            else "Composite intelligence score is stable with manageable downside."
        )
        cause = "; ".join(cause_tokens)
        impact = {
            "downside_probability_3m": round(downside_probability, 4) if downside_probability_available else None,
            "expected_total_revenue_3m": round(_safe_float(forecast.get("expected_total_revenue_3m")), 2),
            "top1_sku_share_percent": round(top1, 2),
            "top_customer_share_percent": round(top_customer_share, 2),
            "top_city_share_percent": round(top_city_share, 2),
            "dominant_risk_driver": dominant_risk,
        }

        decision_map = {
            "revenue_fragility_index": "Diversify top-account and contract concentration with retention guardrails.",
            "sku_dependency_risk": "Reduce hero-SKU dependency via cross-sell bundles and portfolio mix expansion.",
            "geographic_exposure_risk": "Hedge geographic concentration by expanding into lower-correlation regions.",
            "operational_volatility_score": "Prioritize operational volatility compression before aggressive growth.",
        }
        recommended_decision = {
            "primary": decision_map[dominant_risk],
            "owner": "executive_team",
            "horizon_days": 90,
        }
        expected_outcome = {
            "projected_composite_score_delta": round(min(15.0, risk_surface[dominant_risk] * 0.12), 2),
            "projected_downside_reduction_pct": round(min(40.0, risk_surface[dominant_risk] * 0.35), 2),
            "confidence": round(confidence_score, 4),
        }

        contributions = [
            {
                "driver_key": "business_health_score",
                "driver_label": "Business Health Score",
                "contribution_score": round(business_health_score, 4),
                "severity": _risk_severity(100.0 - business_health_score),
                "evidence": {
                    "avg_growth": round(avg_growth, 4),
                    "positive_ratio": round(positive_ratio, 4),
                    "growth_std": round(growth_std, 4),
                },
            },
            {
                "driver_key": "revenue_fragility_index",
                "driver_label": "Revenue Fragility Index",
                "contribution_score": round(revenue_fragility_index, 4),
                "severity": _risk_severity(revenue_fragility_index),
                "evidence": {
                    "top1_share": round(top1, 4),
                    "top3_share": round(top3, 4),
                    "hhi": round(hhi, 4),
                },
            },
            {
                "driver_key": "sku_dependency_risk",
                "driver_label": "SKU Dependency Risk",
                "contribution_score": round(sku_dependency_risk, 4),
                "severity": _risk_severity(sku_dependency_risk),
                "evidence": {"top1_share": round(top1, 4), "top3_share": round(top3, 4)},
            },
            {
                "driver_key": "growth_momentum_signal",
                "driver_label": "Growth Momentum Signal",
                "contribution_score": round(growth_momentum_signal, 4),
                "severity": _risk_severity(100.0 - growth_momentum_signal),
                "evidence": {"avg_growth": round(avg_growth, 4), "trend_strength": round(trend_strength, 4)},
            },
            {
                "driver_key": "geographic_exposure_risk",
                "driver_label": "Geographic Exposure Risk",
                "contribution_score": round(geographic_exposure_risk, 4),
                "severity": _risk_severity(geographic_exposure_risk),
                "evidence": {
                    "top_city_share": round(top_city_share, 4),
                    "geo_hhi": round(geo_hhi, 4),
                },
            },
            {
                "driver_key": "operational_volatility_score",
                "driver_label": "Operational Volatility Score",
                "contribution_score": round(operational_volatility_score, 4),
                "severity": _risk_severity(operational_volatility_score),
                "evidence": {"volatility_index": round(volatility, 4), "growth_std": round(growth_std, 4)},
            },
        ]

        causal_graph = [
            {
                "source_driver": "sku_dependency_risk",
                "target_driver": "revenue_fragility_index",
                "effect_size": round(min(1.0, (top1 / 100.0) * 0.9), 4),
                "confidence": round(_clamp01(0.55 + confidence_score * 0.35), 4),
            },
            {
                "source_driver": "operational_volatility_score",
                "target_driver": "business_health_score",
                "effect_size": round(min(1.0, volatility * 1.5), 4),
                "confidence": round(_clamp01(0.50 + confidence_score * 0.35), 4),
            },
            {
                "source_driver": "geographic_exposure_risk",
                "target_driver": "revenue_fragility_index",
                "effect_size": round(min(1.0, top_city_share / 100.0), 4),
                "confidence": round(_clamp01(0.45 + confidence_score * 0.35), 4),
            },
        ]

        payload = {
            "model_version": self.MODEL_VERSION,
            "company_id": company_id,
            "snapshot_date": str(as_of_date or date.today()),
            "problem": problem,
            "cause": cause,
            "impact": impact,
            "recommended_decision": recommended_decision,
            "expected_outcome": expected_outcome,
            "metrics": {
                "business_health_score": round(business_health_score, 4),
                "revenue_fragility_index": round(revenue_fragility_index, 4),
                "sku_dependency_risk": round(sku_dependency_risk, 4),
                "growth_momentum_signal": round(growth_momentum_signal, 4),
                "geographic_exposure_risk": round(geographic_exposure_risk, 4),
                "operational_volatility_score": round(operational_volatility_score, 4),
                "composite_intelligence_score": round(composite_intelligence_score, 4),
                "confidence_score": round(confidence_score, 4),
            },
            "dominant_risk_driver": dominant_risk,
            "driver_contributions": contributions,
            "causal_graph": causal_graph,
        }

        if persist:
            payload["persisted_snapshot_id"] = self._persist(
                company_id=company_id,
                snapshot_date=(as_of_date or date.today()),
                payload=payload,
            )

        return payload

    def _persist(
        self,
        *,
        company_id: int,
        snapshot_date: date,
        payload: Dict[str, Any],
    ) -> int:
        metrics = payload.get("metrics") or {}
        existing = (
            self.db.query(FactIntelligenceSnapshot)
            .filter(
                FactIntelligenceSnapshot.company_id == company_id,
                FactIntelligenceSnapshot.snapshot_date == snapshot_date,
                FactIntelligenceSnapshot.model_version == self.MODEL_VERSION,
            )
            .first()
        )
        if existing is None:
            existing = FactIntelligenceSnapshot(
                company_id=company_id,
                snapshot_date=snapshot_date,
                business_health_score=0.0,
                revenue_fragility_index=0.0,
                sku_dependency_risk=0.0,
                growth_momentum_signal=0.0,
                geographic_exposure_risk=0.0,
                operational_volatility_score=0.0,
                composite_intelligence_score=0.0,
                confidence_score=0.0,
                model_version=self.MODEL_VERSION,
            )
            self.db.add(existing)

        existing.business_health_score = _safe_float(metrics.get("business_health_score"))
        existing.revenue_fragility_index = _safe_float(metrics.get("revenue_fragility_index"))
        existing.sku_dependency_risk = _safe_float(metrics.get("sku_dependency_risk"))
        existing.growth_momentum_signal = _safe_float(metrics.get("growth_momentum_signal"))
        existing.geographic_exposure_risk = _safe_float(metrics.get("geographic_exposure_risk"))
        existing.operational_volatility_score = _safe_float(metrics.get("operational_volatility_score"))
        existing.composite_intelligence_score = _safe_float(metrics.get("composite_intelligence_score"))
        existing.confidence_score = _safe_float(metrics.get("confidence_score"))
        existing.problem = str(payload.get("problem") or "")
        existing.cause = str(payload.get("cause") or "")
        existing.impact_json = payload.get("impact") or {}
        existing.recommended_decision_json = payload.get("recommended_decision") or {}
        existing.expected_outcome_json = payload.get("expected_outcome") or {}
        existing.model_version = self.MODEL_VERSION
        self.db.commit()
        self.db.refresh(existing)

        (
            self.db.query(FactRiskDriverContribution)
            .filter(FactRiskDriverContribution.intelligence_snapshot_id == existing.id)
            .delete(synchronize_session=False)
        )
        (
            self.db.query(FactRootCauseGraph)
            .filter(FactRootCauseGraph.intelligence_snapshot_id == existing.id)
            .delete(synchronize_session=False)
        )
        for row in payload.get("driver_contributions") or []:
            self.db.add(
                FactRiskDriverContribution(
                    company_id=company_id,
                    intelligence_snapshot_id=existing.id,
                    driver_key=str(row.get("driver_key") or ""),
                    driver_label=str(row.get("driver_label") or ""),
                    contribution_score=_safe_float(row.get("contribution_score")),
                    severity=str(row.get("severity") or "info"),
                    evidence_json=json.dumps(row.get("evidence") or {}, sort_keys=True),
                )
            )
        for edge in payload.get("causal_graph") or []:
            self.db.add(
                FactRootCauseGraph(
                    company_id=company_id,
                    intelligence_snapshot_id=existing.id,
                    source_driver=str(edge.get("source_driver") or ""),
                    target_driver=str(edge.get("target_driver") or ""),
                    effect_size=_safe_float(edge.get("effect_size")),
                    confidence=_safe_float(edge.get("confidence")),
                )
            )
        self.db.commit()
        return int(existing.id)

    @classmethod
    def _resolve_dominant_risk_driver(
        cls,
        *,
        impact: Dict[str, Any],
        metrics: Dict[str, Any],
    ) -> str | None:
        stored = str(impact.get("dominant_risk_driver") or "").strip()
        if stored in cls._RISK_DRIVER_KEYS:
            return stored

        risk_surface = {
            key: round(_safe_float(metrics.get(key)), 4)
            for key in cls._RISK_DRIVER_KEYS
        }
        ranked = sorted(risk_surface.items(), key=lambda item: item[1], reverse=True)
        return ranked[0][0] if ranked and ranked[0][1] > 0.0 else None

    def latest_with_details(self, *, company_id: int) -> Dict[str, Any] | None:
        row = (
            self.db.query(FactIntelligenceSnapshot)
            .filter(FactIntelligenceSnapshot.company_id == company_id)
            .order_by(FactIntelligenceSnapshot.snapshot_date.desc(), FactIntelligenceSnapshot.id.desc())
            .first()
        )
        if row is None:
            return None

        drivers = (
            self.db.query(FactRiskDriverContribution)
            .filter(FactRiskDriverContribution.intelligence_snapshot_id == row.id)
            .order_by(FactRiskDriverContribution.contribution_score.desc())
            .all()
        )
        edges = (
            self.db.query(FactRootCauseGraph)
            .filter(FactRootCauseGraph.intelligence_snapshot_id == row.id)
            .order_by(FactRootCauseGraph.effect_size.desc())
            .all()
        )

        impact = _safe_json_loads(row.impact_json, {})
        metrics = {
            "business_health_score": round(_safe_float(row.business_health_score), 4),
            "revenue_fragility_index": round(_safe_float(row.revenue_fragility_index), 4),
            "sku_dependency_risk": round(_safe_float(row.sku_dependency_risk), 4),
            "growth_momentum_signal": round(_safe_float(row.growth_momentum_signal), 4),
            "geographic_exposure_risk": round(_safe_float(row.geographic_exposure_risk), 4),
            "operational_volatility_score": round(_safe_float(row.operational_volatility_score), 4),
            "composite_intelligence_score": round(_safe_float(row.composite_intelligence_score), 4),
            "confidence_score": round(_safe_float(row.confidence_score), 4),
        }
        dominant_risk_driver = self._resolve_dominant_risk_driver(
            impact=impact if isinstance(impact, dict) else {},
            metrics=metrics,
        )

        return {
            "model_version": row.model_version,
            "company_id": int(row.company_id),
            "snapshot_date": str(row.snapshot_date),
            "problem": row.problem or "",
            "cause": row.cause or "",
            "impact": impact,
            "recommended_decision": _safe_json_loads(row.recommended_decision_json, {}),
            "expected_outcome": _safe_json_loads(row.expected_outcome_json, {}),
            "metrics": metrics,
            "dominant_risk_driver": dominant_risk_driver,
            "driver_contributions": [
                {
                    "driver_key": item.driver_key,
                    "driver_label": item.driver_label,
                    "contribution_score": round(_safe_float(item.contribution_score), 4),
                    "severity": item.severity,
                    "evidence": _safe_json_loads(item.evidence_json, {}),
                }
                for item in drivers
            ],
            "causal_graph": [
                {
                    "source_driver": edge.source_driver,
                    "target_driver": edge.target_driver,
                    "effect_size": round(_safe_float(edge.effect_size), 4),
                    "confidence": round(_safe_float(edge.confidence), 4),
                }
                for edge in edges
            ],
            "persisted_snapshot_id": int(row.id),
        }
