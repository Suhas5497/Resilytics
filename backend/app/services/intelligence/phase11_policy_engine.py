from dataclasses import dataclass
import json
from typing import Dict, List

from sqlalchemy.orm import Session

from app.models.fact_decision_log import FactDecisionLog
from app.services.engines.forward_decision_engine import (
    DecisionImpact,
    ForwardDecisionEngine,
    ScoreComponents,
)
from app.services.engines.monte_carlo_engine import MonteCarloDecisionEngine
from app.services.kpi_engine import KPIEngine
from app.services.scoring_engine import ScoringEngine
from app.services.simulation.simulation_calibration_service import SimulationCalibrationService


MODEL_VERSION = "PHASE11_v1"


@dataclass
class Phase11PolicyConfig:
    risk_aversion_lambda: float = 0.6
    min_confidence: float = 0.65
    max_downside_probability: float = 0.35
    top_k: int = 3
    iterations: int = 10000


class Phase11PolicyEngine:
    """
    Phase 11: Causal-safe policy layer (practical MVP).
    - Detects business regime from KPI signals.
    - Generates regime-aware candidate strategies.
    - Ranks by expected gain vs risk and downside probability.
    - Optionally persists recommendations to fact_decision_log.
    """

    def __init__(self, db: Session, company_id: int, config: Phase11PolicyConfig):
        self.db = db
        self.company_id = company_id
        self.config = config

        self.kpi_engine = KPIEngine(db)
        self.scoring_engine = ScoringEngine()

        self._kpi_cache = self._collect_kpi_context()
        self.baseline = self._build_baseline(self._kpi_cache)
        self.forward_engine = ForwardDecisionEngine(self.baseline)
        calibration = SimulationCalibrationService(db).get_calibration(
            company_id=company_id,
            model_scope="scenario",
        )
        self.monte_carlo_engine = MonteCarloDecisionEngine(self.baseline, calibration=calibration)

    def _collect_kpi_context(self) -> Dict:
        snapshot = self.kpi_engine.revenue_snapshot(company_id=self.company_id)
        growth_metrics = self.kpi_engine.growth_metrics(company_id=self.company_id)
        top_products = self.kpi_engine.top_products(company_id=self.company_id)
        geo_data = self.kpi_engine.revenue_by_city(company_id=self.company_id)
        hourly_data = self.kpi_engine.hourly_distribution(company_id=self.company_id)
        return {
            "snapshot": snapshot,
            "growth_metrics": growth_metrics,
            "top_products": top_products,
            "geo_data": geo_data,
            "hourly_data": hourly_data,
        }

    def _build_baseline(self, context: Dict) -> ScoreComponents:
        growth_metrics = context["growth_metrics"]
        top_products = context["top_products"]
        geo_data = context["geo_data"]
        hourly_data = context["hourly_data"]

        growth_score = self.scoring_engine.growth_score(growth_metrics)
        stability_score = self.scoring_engine.stability_score(hourly_data, growth_metrics)
        product_score = self.scoring_engine.product_diversification_score(top_products)
        geo_score = self.scoring_engine.geographic_score(geo_data)
        ops_score = self.scoring_engine.operational_efficiency(hourly_data)

        concentration_risk = max(0.0, min(100.0, 100.0 - product_score))
        stress_resistance = max(0.0, min(100.0, (stability_score + ops_score) / 2.0))

        return ScoreComponents(
            growth=growth_score,
            stability=stability_score,
            concentration_risk=concentration_risk,
            geo=geo_score,
            ops=ops_score,
            stress_resistance=stress_resistance,
        )

    def _detect_regime(self) -> str:
        growth_metrics = self._kpi_cache["growth_metrics"]
        top_products = self._kpi_cache["top_products"]
        hourly_data = self._kpi_cache["hourly_data"]

        avg_growth = float(growth_metrics.get("average_monthly_growth", 0.0))
        positive_ratio = float(growth_metrics.get("positive_growth_month_ratio_percent", 0.0))
        top1_share = float(
            top_products.get("concentration_summary", {}).get("top_1_product_share_percent", 0.0)
        )
        volatility = float(
            hourly_data.get("timing_insight", {}).get("revenue_volatility_index", 0.0)
        )

        if volatility >= 0.45 or top1_share >= 55:
            return "stability_recovery"
        if avg_growth >= 8 and positive_ratio >= 60:
            return "high_growth"
        if avg_growth >= 2:
            return "balanced"
        return "margin_defense"

    @staticmethod
    def _regime_candidates(regime: str) -> List[Dict]:
        library = {
            "high_growth": [
                {
                    "impact": DecisionImpact(
                        name="Scale Acquisition With Ops Hardening",
                        delta_growth=8,
                        delta_stability=3,
                        delta_ops=4,
                        delta_concentration=2,
                        revenue_delta_percent=7,
                        margin_delta=2.5,
                        confidence=0.78,
                    ),
                    "rationale": "Accelerate momentum while protecting fulfillment stability.",
                },
                {
                    "impact": DecisionImpact(
                        name="SKU Expansion And Concentration Hedge",
                        delta_growth=5,
                        delta_stability=2,
                        delta_concentration=-10,
                        delta_geo=3,
                        revenue_delta_percent=5,
                        margin_delta=2.0,
                        confidence=0.8,
                    ),
                    "rationale": "Reduce dependence on hero SKUs while preserving growth.",
                },
                {
                    "impact": DecisionImpact(
                        name="Geo Expansion With Moderate Ops Buffer",
                        delta_growth=6,
                        delta_geo=7,
                        delta_ops=2,
                        delta_stability=1,
                        revenue_delta_percent=5.5,
                        margin_delta=1.5,
                        confidence=0.74,
                    ),
                    "rationale": "Open new demand pools and smooth regional concentration risk.",
                },
            ],
            "stability_recovery": [
                {
                    "impact": DecisionImpact(
                        name="Concentration Risk Reduction Program",
                        delta_concentration=-14,
                        delta_stability=4,
                        delta_ops=3,
                        revenue_delta_percent=2.5,
                        margin_delta=2.0,
                        confidence=0.82,
                    ),
                    "rationale": "Primary response when the business is brittle or over-concentrated.",
                },
                {
                    "impact": DecisionImpact(
                        name="Operational Volatility Compression",
                        delta_ops=8,
                        delta_stability=5,
                        delta_stress=6,
                        revenue_delta_percent=2,
                        margin_delta=3.5,
                        confidence=0.84,
                    ),
                    "rationale": "Stabilize execution first before forcing aggressive growth.",
                },
                {
                    "impact": DecisionImpact(
                        name="Margin Defense With Controlled Growth",
                        delta_growth=2,
                        delta_stability=3,
                        delta_ops=4,
                        revenue_delta_percent=2.8,
                        margin_delta=4.2,
                        confidence=0.79,
                    ),
                    "rationale": "Protect downside while retaining measured expansion.",
                },
            ],
            "balanced": [
                {
                    "impact": DecisionImpact(
                        name="Balanced Growth And Mix Optimization",
                        delta_growth=5,
                        delta_stability=3,
                        delta_concentration=-6,
                        delta_geo=2,
                        revenue_delta_percent=4.2,
                        margin_delta=2.8,
                        confidence=0.8,
                    ),
                    "rationale": "Advance growth while improving portfolio resilience.",
                },
                {
                    "impact": DecisionImpact(
                        name="Margin-Led Efficiency Upgrade",
                        delta_ops=6,
                        delta_stability=2,
                        revenue_delta_percent=3.0,
                        margin_delta=4.5,
                        confidence=0.77,
                    ),
                    "rationale": "Lift profitability without compromising structural health.",
                },
                {
                    "impact": DecisionImpact(
                        name="Geo Diversification And Demand Expansion",
                        delta_geo=6,
                        delta_growth=3,
                        delta_concentration=-4,
                        revenue_delta_percent=3.8,
                        margin_delta=2.0,
                        confidence=0.75,
                    ),
                    "rationale": "Improve spread of revenue across markets and channels.",
                },
            ],
            "margin_defense": [
                {
                    "impact": DecisionImpact(
                        name="Pricing Discipline And Leakage Control",
                        delta_growth=2,
                        delta_stability=3,
                        delta_ops=4,
                        revenue_delta_percent=2.3,
                        margin_delta=5.2,
                        confidence=0.83,
                    ),
                    "rationale": "Defend profit quality before scaling spend.",
                },
                {
                    "impact": DecisionImpact(
                        name="Cost-to-Serve Optimization",
                        delta_ops=7,
                        delta_stability=4,
                        delta_stress=5,
                        revenue_delta_percent=1.9,
                        margin_delta=4.7,
                        confidence=0.81,
                    ),
                    "rationale": "Lower execution volatility and improve operating cushion.",
                },
                {
                    "impact": DecisionImpact(
                        name="Portfolio Rationalization",
                        delta_concentration=-8,
                        delta_growth=1.5,
                        delta_geo=2,
                        revenue_delta_percent=2.0,
                        margin_delta=3.6,
                        confidence=0.78,
                    ),
                    "rationale": "Shift to healthier revenue composition and reduce fragility.",
                },
            ],
        }
        return library.get(regime, library["balanced"])

    def _evaluate_candidate(self, candidate: Dict, regime: str) -> Dict:
        impact: DecisionImpact = candidate["impact"]
        deterministic = self.forward_engine.simulate(impact)
        risk_profile = self.monte_carlo_engine.simulate_risk_profile(
            impact=impact,
            iterations=self.config.iterations,
        )

        expected_gain = float(deterministic.get("delta_rrs", 0.0))
        volatility_risk = float(risk_profile.get("std_dev", 0.0))
        downside_probability = float(risk_profile.get("downside_probability", 1.0))

        strategy_score = (
            expected_gain
            - (self.config.risk_aversion_lambda * volatility_risk)
            - (downside_probability * 5.0)
        )

        is_safe_policy = (
            float(deterministic.get("confidence", 0.0)) >= self.config.min_confidence
            and downside_probability <= self.config.max_downside_probability
        )

        return {
            "decision": impact.name,
            "regime": regime,
            "rationale": candidate["rationale"],
            "strategy_score": round(strategy_score, 4),
            "is_safe_policy": is_safe_policy,
            "deterministic_result": deterministic,
            "risk_profile": risk_profile,
        }

    def _persist_recommendations(self, recommendations: List[Dict], regime: str) -> None:
        for rec in recommendations:
            deterministic = rec["deterministic_result"]
            payload = {
                "regime": regime,
                "strategy_score": rec["strategy_score"],
                "risk_profile": rec["risk_profile"],
                "rationale": rec["rationale"],
                "delta_component_contributions": deterministic.get(
                    "delta_component_contributions", {}
                ),
            }
            self.db.add(
                FactDecisionLog(
                    company_id=self.company_id,
                    decision_type=f"phase11::{rec['decision']}",
                    parameters=json.dumps(payload, sort_keys=True),
                    predicted_delta_rrs=float(deterministic.get("delta_rrs", 0.0)),
                    predicted_revenue_delta=float(
                        deterministic.get("expected_revenue_delta_percent", 0.0)
                    ),
                    predicted_margin_delta=float(deterministic.get("expected_margin_delta", 0.0)),
                    predicted_volatility_delta=float(rec["risk_profile"].get("std_dev", 0.0)),
                    simulation_confidence=float(deterministic.get("confidence", 0.0)),
                    model_version=MODEL_VERSION,
                    decision_status="recommended",
                )
            )
        self.db.commit()

    def recommend(self, persist: bool = False) -> Dict:
        total_orders = int(self._kpi_cache["snapshot"].get("total_orders", 0))
        if total_orders <= 0:
            raise ValueError(
                "No sales data available for policy recommendation. Ingest data first."
            )

        regime = self._detect_regime()
        candidates = self._regime_candidates(regime)
        evaluated = [self._evaluate_candidate(c, regime) for c in candidates]

        evaluated.sort(key=lambda row: row["strategy_score"], reverse=True)
        safe_ranked = [row for row in evaluated if row["is_safe_policy"]]
        selected = safe_ranked[: self.config.top_k] if safe_ranked else evaluated[: self.config.top_k]
        scenario_comparison = [
            {
                "decision": rec["decision"],
                "before": {
                    "rrs": rec["deterministic_result"].get("current_rrs"),
                    "component_contributions": rec["deterministic_result"].get("current_component_contributions", {}),
                },
                "after": {
                    "rrs": rec["deterministic_result"].get("projected_rrs"),
                    "component_contributions": rec["deterministic_result"].get("projected_component_contributions", {}),
                },
                "delta": {
                    "rrs": rec["deterministic_result"].get("delta_rrs"),
                    "component_contributions": rec["deterministic_result"].get("delta_component_contributions", {}),
                    "expected_revenue_delta_percent": rec["deterministic_result"].get("expected_revenue_delta_percent"),
                    "expected_margin_delta": rec["deterministic_result"].get("expected_margin_delta"),
                },
                "confidence": rec["deterministic_result"].get("confidence"),
                "downside_probability": rec["risk_profile"].get("downside_probability"),
                "strategy_score": rec["strategy_score"],
                "is_safe_policy": rec["is_safe_policy"],
            }
            for rec in selected
        ]

        if persist and selected:
            self._persist_recommendations(selected, regime)

        return {
            "model_version": MODEL_VERSION,
            "company_id": self.company_id,
            "regime": regime,
            "baseline_rrs": round(self.forward_engine.base_rrs, 2),
            "baseline_components": {
                "growth": round(self.baseline.growth, 4),
                "stability": round(self.baseline.stability, 4),
                "concentration_risk": round(self.baseline.concentration_risk, 4),
                "geo": round(self.baseline.geo, 4),
                "ops": round(self.baseline.ops, 4),
                "stress_resistance": round(self.baseline.stress_resistance, 4),
            },
            "baseline_component_contributions": self.forward_engine.simulate(
                DecisionImpact(name="baseline")
            ).get("current_component_contributions", {}),
            "policy_constraints": {
                "risk_aversion_lambda": self.config.risk_aversion_lambda,
                "min_confidence": self.config.min_confidence,
                "max_downside_probability": self.config.max_downside_probability,
                "top_k": self.config.top_k,
                "iterations": self.config.iterations,
            },
            "safe_candidate_count": len(safe_ranked),
            "used_safe_filter": len(safe_ranked) > 0,
            "scenario_comparison": scenario_comparison,
            "recommendations": selected,
        }
