from __future__ import annotations

from datetime import datetime, timezone
import json
import re
import uuid
from typing import Any, Dict, List, Tuple

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.dim_customer import DimCustomer
from app.models.fact_sales import FactSales
from app.models.fact_shock_simulation_run import FactShockSimulationRun
from app.models.fact_shock_strategy_option import FactShockStrategyOption
from app.services.engines.forward_decision_engine import DecisionImpact, ScoreComponents
from app.services.engines.monte_carlo_engine import MonteCarloDecisionEngine
from app.services.intelligence.composite_intelligence_service import CompositeIntelligenceService
from app.services.intelligence.provenance_service import ProvenanceService
from app.services.intelligence.tenant_data_state_service import TenantDataStateService
from app.services.kpi_engine import KPIEngine
from app.services.learning.decision_memory_service import DecisionMemoryService
from app.services.scoring_engine import ScoringEngine
from app.services.simulation.simulation_calibration_service import SimulationCalibrationService
from app.services.streaming.event_stream_service import EventStreamService


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, float(value)))


def _clamp01(value: float) -> float:
    return _clamp(value, 0.0, 1.0)


def _safe_json_loads(value: Any, default: Any) -> Any:
    if value is None:
        return default
    if isinstance(value, (dict, list)):
        return value
    if not isinstance(value, str):
        return default
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return default


def _safe_json_payload(value: Any, default: Any = None) -> Any:
    if value is None:
        return default
    try:
        return json.loads(json.dumps(value, sort_keys=True))
    except (TypeError, ValueError):
        return default


class StrategicShockSimulationService:
    MODEL_VERSION = "SHOCK_SIM_v1"

    SUPPORTED_SHOCK_TYPES = {
        "revenue_decline",
        "customer_churn",
        "product_demand_collapse",
        "price_change",
        "cost_increase",
        "marketing_budget_reduction",
    }

    DEFAULT_PERCENTAGES = {
        "revenue_decline": 20.0,
        "customer_churn": 12.0,
        "product_demand_collapse": 25.0,
        "price_change": 8.0,
        "cost_increase": 15.0,
        "marketing_budget_reduction": 20.0,
    }

    def __init__(self, db: Session):
        self.db = db
        self.kpi = KPIEngine(db)
        self.scoring = ScoringEngine()
        self.intelligence = CompositeIntelligenceService(db)

    def _attach_provenance(self, *, company_id: int, payload: Dict[str, Any]) -> Dict[str, Any]:
        if self.db is None or not hasattr(self.db, "query"):
            data_state = {
                "data_state": "live_data",
                "data_origin": "derived",
                "data_state_reason": "Simulation executed without tenant datastore context.",
            }
        else:
            data_state = TenantDataStateService(self.db).evaluate(company_id=company_id, module_key="simulation")
        return ProvenanceService.attach(
            payload=payload,
            module_key="simulation",
            data_state_meta=data_state,
        )

    @staticmethod
    def _executive_summary(*, recommended_decision: str | None, expected_outcome: Dict[str, Any] | None) -> str:
        outcome = expected_outcome if isinstance(expected_outcome, dict) else {}
        parts: List[str] = []
        decision = str(recommended_decision or "").strip()
        if decision:
            parts.append(f"Recommended Decision: {decision}")
        revenue_recovery = outcome.get("expected_revenue_recovery_pct")
        margin_recovery = outcome.get("expected_margin_recovery_bps")
        recovery_bits: List[str] = []
        if revenue_recovery is not None:
            recovery_bits.append(f"{_safe_float(revenue_recovery):.2f}% modeled revenue recovery")
        if margin_recovery is not None:
            recovery_bits.append(f"{int(round(_safe_float(margin_recovery)))} BPS modeled margin recovery")
        if recovery_bits:
            parts.append(f"Expected Revenue Recovery: {' and '.join(recovery_bits)}")
        return ". ".join(parts)

    def _build_baseline(self, *, company_id: int) -> ScoreComponents:
        snapshot = self.kpi.revenue_snapshot(company_id=company_id)
        if int(snapshot.get("total_orders", 0)) <= 0:
            raise ValueError("No sales data available for shock simulation.")

        growth_metrics = self.kpi.growth_metrics(company_id=company_id)
        top_products = self.kpi.top_products(company_id=company_id)
        geo_data = self.kpi.revenue_by_city(company_id=company_id)
        hourly_data = self.kpi.hourly_distribution(company_id=company_id)

        growth_score = self.scoring.growth_score(growth_metrics)
        stability_score = self.scoring.stability_score(hourly_data, growth_metrics)
        concentration_score = self.scoring.product_diversification_score(top_products)
        geo_score = self.scoring.geographic_score(geo_data)
        ops_score = self.scoring.operational_efficiency(hourly_data)

        concentration_risk = max(0.0, min(100.0, 100.0 - concentration_score))
        stress_resistance = max(0.0, min(100.0, (stability_score + ops_score) / 2.0))

        return ScoreComponents(
            growth=growth_score,
            stability=stability_score,
            concentration_risk=concentration_risk,
            geo=geo_score,
            ops=ops_score,
            stress_resistance=stress_resistance,
        )

    @staticmethod
    def _extract_percent(text: str | None) -> float | None:
        if not text:
            return None
        match = re.search(r"(-?\d{1,3}(?:\.\d+)?)\s*%", text.lower())
        if not match:
            return None
        return _safe_float(match.group(1), default=0.0)

    @classmethod
    def _infer_shock_type(cls, question: str | None, assumptions: Dict[str, Any]) -> str:
        explicit = str(assumptions.get("shock_type") or "").strip().lower()
        if explicit in cls.SUPPORTED_SHOCK_TYPES:
            return explicit

        normalized = (question or "").lower()
        if any(token in normalized for token in ("customer churn", "lose customer", "largest customer", "top customer")):
            return "customer_churn"
        if any(token in normalized for token in ("top product", "product demand", "product collaps", "demand collaps")):
            return "product_demand_collapse"
        if "cost" in normalized and any(token in normalized for token in ("increase", "up", "inflation")):
            return "cost_increase"
        if "marketing" in normalized and any(token in normalized for token in ("cut", "reduce", "decrease", "drop")):
            return "marketing_budget_reduction"
        if "price" in normalized and any(token in normalized for token in ("increase", "decrease", "drop", "raise")):
            return "price_change"
        return "revenue_decline"

    @classmethod
    def _infer_percentage_change(
        cls,
        *,
        shock_type: str,
        question: str | None,
        assumptions: Dict[str, Any],
        explicit_percentage_change: float | None = None,
    ) -> float:
        if explicit_percentage_change is not None:
            raw = _safe_float(explicit_percentage_change)
        else:
            raw = 0.0
            for key in (
                "percentage_change",
                "revenue_decline_pct",
                "decline_pct",
                "cost_increase_pct",
                "price_change_pct",
                "marketing_reduction_pct",
                "churn_pct",
                "demand_collapse_pct",
            ):
                if key in assumptions:
                    raw = _safe_float(assumptions.get(key))
                    break
            else:
                parsed = cls._extract_percent(question)
                if parsed is not None:
                    raw = parsed
                else:
                    raw = cls.DEFAULT_PERCENTAGES.get(shock_type, 20.0)

        if shock_type == "price_change":
            normalized = (question or "").lower()
            if any(token in normalized for token in ("decrease", "discount", "down", "drop", "cut")) and raw > 0:
                raw = -abs(raw)
            if any(token in normalized for token in ("increase", "raise", "up")) and raw < 0:
                raw = abs(raw)
            return _clamp(raw, -60.0, 60.0)
        return _clamp(abs(raw), 0.5, 80.0)

    @staticmethod
    def _default_question(shock_type: str, percentage_change: float) -> str:
        templates = {
            "revenue_decline": "What happens if revenue declines {pct}%?",
            "customer_churn": "What happens if a major customer churns causing {pct}% revenue loss?",
            "product_demand_collapse": "What happens if top product demand collapses by {pct}%?",
            "price_change": "What happens if pricing changes by {pct}%?",
            "cost_increase": "What happens if operating costs increase by {pct}%?",
            "marketing_budget_reduction": "What happens if marketing budget is reduced by {pct}%?",
        }
        pct = round(percentage_change, 2)
        return templates.get(shock_type, templates["revenue_decline"]).format(pct=pct)

    def _build_shock_input(
        self,
        *,
        question: str | None,
        assumptions: Dict[str, Any],
        shock_type: str | None,
        percentage_change: float | None,
        affected_product: str | None,
        affected_customer: str | None,
        time_horizon_days: int | None,
        confidence_assumption: float | None,
        downside_threshold_pct: float | None,
    ) -> Dict[str, Any]:
        resolved_shock_type = str(shock_type or self._infer_shock_type(question, assumptions)).strip().lower()
        if resolved_shock_type not in self.SUPPORTED_SHOCK_TYPES:
            raise ValueError(f"Unsupported shock_type '{resolved_shock_type}'.")

        pct = self._infer_percentage_change(
            shock_type=resolved_shock_type,
            question=question,
            assumptions=assumptions,
            explicit_percentage_change=percentage_change,
        )
        horizon = _safe_int(time_horizon_days, default=90)
        confidence = _safe_float(confidence_assumption, default=_safe_float(assumptions.get("confidence_assumption"), 0.72))
        threshold = _safe_float(
            downside_threshold_pct,
            default=_safe_float(assumptions.get("downside_threshold_pct"), 15.0),
        )

        return {
            "shock_type": resolved_shock_type,
            "percentage_change": round(pct, 4),
            "affected_product": str(affected_product or assumptions.get("affected_product") or "").strip() or None,
            "affected_customer": str(affected_customer or assumptions.get("affected_customer") or "").strip() or None,
            "time_horizon_days": max(7, min(365, horizon)),
            "confidence_assumption": round(_clamp(confidence, 0.3, 0.99), 4),
            "downside_threshold_pct": round(abs(threshold), 4),
            "question": (question or "").strip() or self._default_question(resolved_shock_type, pct),
        }

    def _top_product_exposure(self, *, company_id: int) -> Tuple[str | None, float]:
        top = self.kpi.top_products(company_id=company_id, limit=1)
        row = ((top.get("top_products") or [None])[0]) if top else None
        if not row:
            return None, 0.0
        return str(row.get("product") or "").strip() or None, _safe_float(row.get("revenue_share_percent"))

    def _top_customer_exposure(self, *, company_id: int) -> Tuple[str | None, float]:
        rows = (
            self.db.query(
                DimCustomer.external_customer_id.label("customer"),
                func.sum(FactSales.sales_amount).label("revenue"),
            )
            .join(FactSales, FactSales.customer_id == DimCustomer.id)
            .filter(
                FactSales.company_id == company_id,
                FactSales.sales_amount.isnot(None),
                FactSales.sales_amount > 0,
            )
            .group_by(DimCustomer.external_customer_id)
            .order_by(func.sum(FactSales.sales_amount).desc())
            .all()
        )
        if not rows:
            return None, 0.0
        total_revenue = sum(_safe_float(row.revenue) for row in rows)
        top = rows[0]
        if total_revenue <= 0:
            return str(top.customer or "").strip() or None, 0.0
        share = (_safe_float(top.revenue) / total_revenue) * 100.0
        return str(top.customer or "").strip() or None, round(share, 4)

    def _build_shock_impact(
        self,
        *,
        company_id: int,
        shock_input: Dict[str, Any],
    ) -> tuple[DecisionImpact, str, Dict[str, Any]]:
        shock_type = str(shock_input.get("shock_type"))
        pct = _safe_float(shock_input.get("percentage_change"))
        confidence = _safe_float(shock_input.get("confidence_assumption"), 0.72)

        cause_tokens: List[str] = []
        enriched = dict(shock_input)

        if shock_type == "revenue_decline":
            cause_tokens.append(f"Revenue shock assumption set to {pct:.1f}% decline.")
            return (
                DecisionImpact(
                    name=f"Shock: Revenue Decline {pct:.1f}%",
                    delta_growth=-max(4.0, pct * 0.55),
                    delta_stability=-max(3.0, pct * 0.30),
                    delta_concentration=max(2.0, pct * 0.20),
                    delta_geo=-max(1.0, pct * 0.10),
                    delta_ops=-max(2.0, pct * 0.22),
                    delta_stress=-max(3.0, pct * 0.26),
                    revenue_delta_percent=-pct,
                    margin_delta=-max(1.5, pct * 0.12),
                    confidence=confidence,
                ),
                " ".join(cause_tokens),
                enriched,
            )

        if shock_type == "customer_churn":
            top_customer, top_share = self._top_customer_exposure(company_id=company_id)
            affected = str(shock_input.get("affected_customer") or top_customer or "largest_customer")
            effective_decline = max(pct, top_share if top_share > 0 else pct)
            enriched["affected_customer"] = affected
            enriched["affected_revenue_share_pct"] = round(top_share, 4)
            cause_tokens.append(f"Customer concentration exposure: {affected} contributes ~{top_share:.1f}% of revenue.")
            return (
                DecisionImpact(
                    name=f"Shock: Customer Churn ({affected})",
                    delta_growth=-max(5.0, effective_decline * 0.48),
                    delta_stability=-max(4.0, effective_decline * 0.32),
                    delta_concentration=max(7.0, effective_decline * 0.46),
                    delta_geo=-max(1.5, effective_decline * 0.10),
                    delta_ops=-max(3.0, effective_decline * 0.24),
                    delta_stress=-max(4.0, effective_decline * 0.28),
                    revenue_delta_percent=-effective_decline,
                    margin_delta=-max(2.0, effective_decline * 0.16),
                    confidence=_clamp(confidence * 0.97, 0.3, 0.99),
                ),
                " ".join(cause_tokens),
                enriched,
            )

        if shock_type == "product_demand_collapse":
            top_product, top_share = self._top_product_exposure(company_id=company_id)
            affected = str(shock_input.get("affected_product") or top_product or "top_product")
            effective_decline = max(pct, top_share if top_share > 0 else pct)
            enriched["affected_product"] = affected
            enriched["affected_revenue_share_pct"] = round(top_share, 4)
            cause_tokens.append(f"Product concentration exposure: {affected} contributes ~{top_share:.1f}% of revenue.")
            return (
                DecisionImpact(
                    name=f"Shock: Product Demand Collapse ({affected})",
                    delta_growth=-max(6.0, effective_decline * 0.52),
                    delta_stability=-max(4.0, effective_decline * 0.34),
                    delta_concentration=max(9.0, effective_decline * 0.55),
                    delta_geo=-max(1.2, effective_decline * 0.08),
                    delta_ops=-max(2.5, effective_decline * 0.20),
                    delta_stress=-max(4.0, effective_decline * 0.30),
                    revenue_delta_percent=-effective_decline,
                    margin_delta=-max(2.0, effective_decline * 0.14),
                    confidence=_clamp(confidence * 0.95, 0.3, 0.99),
                ),
                " ".join(cause_tokens),
                enriched,
            )

        if shock_type == "price_change":
            if pct >= 0:
                cause_tokens.append(f"Price increase stress test configured at +{pct:.1f}%.")
                return (
                    DecisionImpact(
                        name=f"Shock: Price Increase {pct:.1f}%",
                        delta_growth=-max(1.0, pct * 0.18),
                        delta_stability=-max(1.0, pct * 0.14),
                        delta_concentration=max(1.5, pct * 0.08),
                        delta_geo=-max(0.5, pct * 0.05),
                        delta_ops=-max(1.0, pct * 0.12),
                        delta_stress=-max(1.0, pct * 0.15),
                        revenue_delta_percent=-max(0.5, pct * 0.35),
                        margin_delta=max(0.5, pct * 0.22),
                        confidence=confidence,
                    ),
                    " ".join(cause_tokens),
                    enriched,
                )
            magnitude = abs(pct)
            cause_tokens.append(f"Price decrease stress test configured at {pct:.1f}%.")
            return (
                DecisionImpact(
                    name=f"Shock: Price Decrease {magnitude:.1f}%",
                    delta_growth=max(0.8, magnitude * 0.15),
                    delta_stability=-max(0.8, magnitude * 0.10),
                    delta_concentration=-max(0.4, magnitude * 0.05),
                    delta_geo=0.0,
                    delta_ops=-max(0.7, magnitude * 0.09),
                    delta_stress=-max(0.6, magnitude * 0.07),
                    revenue_delta_percent=max(0.4, magnitude * 0.24),
                    margin_delta=-max(0.8, magnitude * 0.62),
                    confidence=confidence,
                ),
                " ".join(cause_tokens),
                enriched,
            )

        if shock_type == "cost_increase":
            cause_tokens.append(f"Cost base shock assumption set to +{pct:.1f}%.")
            return (
                DecisionImpact(
                    name=f"Shock: Cost Increase {pct:.1f}%",
                    delta_growth=-max(3.0, pct * 0.32),
                    delta_stability=-max(2.5, pct * 0.24),
                    delta_concentration=max(2.0, pct * 0.11),
                    delta_geo=-max(0.8, pct * 0.08),
                    delta_ops=-max(5.0, pct * 0.48),
                    delta_stress=-max(4.0, pct * 0.33),
                    revenue_delta_percent=-max(1.5, pct * 0.45),
                    margin_delta=-max(2.0, pct * 0.92),
                    confidence=confidence,
                ),
                " ".join(cause_tokens),
                enriched,
            )

        cause_tokens.append(f"Marketing spend reduction shock set to {pct:.1f}%.")
        return (
            DecisionImpact(
                name=f"Shock: Marketing Budget Reduction {pct:.1f}%",
                delta_growth=-max(4.0, pct * 0.60),
                delta_stability=-max(1.8, pct * 0.20),
                delta_concentration=max(1.5, pct * 0.10),
                delta_geo=-max(1.0, pct * 0.12),
                delta_ops=-max(1.2, pct * 0.14),
                delta_stress=-max(2.0, pct * 0.18),
                revenue_delta_percent=-max(1.0, pct * 0.52),
                margin_delta=max(0.5, pct * 0.18),
                confidence=confidence,
            ),
            " ".join(cause_tokens),
            enriched,
        )

    @staticmethod
    def _merge_impacts(base_shock: DecisionImpact, mitigation: DecisionImpact) -> DecisionImpact:
        return DecisionImpact(
            name=mitigation.name,
            delta_growth=base_shock.delta_growth + mitigation.delta_growth,
            delta_stability=base_shock.delta_stability + mitigation.delta_stability,
            delta_concentration=base_shock.delta_concentration + mitigation.delta_concentration,
            delta_geo=base_shock.delta_geo + mitigation.delta_geo,
            delta_ops=base_shock.delta_ops + mitigation.delta_ops,
            delta_stress=base_shock.delta_stress + mitigation.delta_stress,
            revenue_delta_percent=base_shock.revenue_delta_percent + mitigation.revenue_delta_percent,
            margin_delta=base_shock.margin_delta + mitigation.margin_delta,
            confidence=_clamp((base_shock.confidence * 0.55) + (mitigation.confidence * 0.45), 0.3, 0.99),
        )

    @staticmethod
    def _strategy_actions(name: str, shock_type: str) -> List[str]:
        normalized = name.lower()
        actions: List[str] = []
        if "divers" in normalized:
            actions = [
                "Launch secondary SKU growth plan and diversify portfolio exposure.",
                "Target top-3 product revenue share below 55% over next two quarters.",
            ]
        elif "pricing" in normalized:
            actions = [
                "Deploy segmented pricing with margin guardrails and elasticity monitoring.",
                "Run weekly conversion and margin checks to avoid demand shock amplification.",
            ]
        elif "cost" in normalized or "procurement" in normalized:
            actions = [
                "Execute zero-based cost optimization and renegotiate vendor contracts.",
                "Prioritize variable-cost controls before cutting core growth programs.",
            ]
        elif "marketing" in normalized or "acquisition" in normalized:
            actions = [
                "Reallocate spend to top-converting channels and high-LTV cohorts.",
                "Scale acquisition in regions with lower concentration correlation.",
            ]
        elif "retention" in normalized:
            actions = [
                "Run retention war-room on at-risk accounts with executive ownership.",
                "Add win-back offers for top-value customers with strict margin floors.",
            ]
        if not actions:
            actions = [
                "Run phased mitigation rollout with weekly KPI checkpoints.",
                "Re-simulate scenario after 30 days using updated execution data.",
            ]

        if shock_type in {"customer_churn", "product_demand_collapse"}:
            actions.append("Accelerate customer and channel diversification to reduce single-point failure risk.")
        return actions

    @staticmethod
    def _operational_feasibility(strategy_name: str) -> float:
        normalized = (strategy_name or "").lower()
        if "rapid" in normalized or "war-room" in normalized:
            return 0.63
        if "divers" in normalized:
            return 0.70
        if "pricing" in normalized:
            return 0.79
        if "cost" in normalized:
            return 0.77
        if "marketing" in normalized or "acquisition" in normalized:
            return 0.74
        return 0.68

    def _mitigation_candidates(self, *, shock_type: str) -> List[DecisionImpact]:
        common = [
            DecisionImpact(
                name="Mitigation: Portfolio Diversification",
                delta_growth=3.2,
                delta_stability=2.6,
                delta_concentration=-13.5,
                delta_geo=2.2,
                delta_ops=1.2,
                delta_stress=2.1,
                revenue_delta_percent=5.6,
                margin_delta=1.8,
                confidence=0.80,
            ),
            DecisionImpact(
                name="Mitigation: Pricing Architecture Optimization",
                delta_growth=2.0,
                delta_stability=1.6,
                delta_concentration=-3.0,
                delta_geo=0.8,
                delta_ops=2.6,
                delta_stress=2.2,
                revenue_delta_percent=3.8,
                margin_delta=3.2,
                confidence=0.81,
            ),
            DecisionImpact(
                name="Mitigation: Cost Structure Optimization",
                delta_growth=1.2,
                delta_stability=2.8,
                delta_concentration=-2.2,
                delta_geo=0.5,
                delta_ops=7.5,
                delta_stress=6.2,
                revenue_delta_percent=2.6,
                margin_delta=4.5,
                confidence=0.84,
            ),
            DecisionImpact(
                name="Mitigation: Marketing Reallocation",
                delta_growth=4.8,
                delta_stability=1.8,
                delta_concentration=-2.5,
                delta_geo=2.8,
                delta_ops=1.1,
                delta_stress=1.6,
                revenue_delta_percent=5.2,
                margin_delta=1.4,
                confidence=0.76,
            ),
            DecisionImpact(
                name="Mitigation: Customer Acquisition Acceleration",
                delta_growth=5.4,
                delta_stability=1.3,
                delta_concentration=-4.1,
                delta_geo=3.0,
                delta_ops=0.6,
                delta_stress=1.2,
                revenue_delta_percent=6.0,
                margin_delta=0.9,
                confidence=0.73,
            ),
        ]

        if shock_type == "customer_churn":
            common.append(
                DecisionImpact(
                    name="Mitigation: Enterprise Retention War-Room",
                    delta_growth=1.8,
                    delta_stability=4.0,
                    delta_concentration=-7.0,
                    delta_geo=1.0,
                    delta_ops=2.2,
                    delta_stress=3.8,
                    revenue_delta_percent=4.4,
                    margin_delta=2.2,
                    confidence=0.83,
                )
            )
        elif shock_type == "product_demand_collapse":
            common.append(
                DecisionImpact(
                    name="Mitigation: Secondary Product Demand Expansion",
                    delta_growth=4.1,
                    delta_stability=2.2,
                    delta_concentration=-10.5,
                    delta_geo=1.4,
                    delta_ops=1.0,
                    delta_stress=2.0,
                    revenue_delta_percent=5.0,
                    margin_delta=1.3,
                    confidence=0.79,
                )
            )
        elif shock_type == "cost_increase":
            common.append(
                DecisionImpact(
                    name="Mitigation: Procurement Hedge and Vendor Renegotiation",
                    delta_growth=0.9,
                    delta_stability=2.6,
                    delta_concentration=-1.6,
                    delta_geo=0.4,
                    delta_ops=8.1,
                    delta_stress=6.4,
                    revenue_delta_percent=1.5,
                    margin_delta=5.2,
                    confidence=0.85,
                )
            )
        elif shock_type == "marketing_budget_reduction":
            common.append(
                DecisionImpact(
                    name="Mitigation: Organic Demand and Referral Flywheel",
                    delta_growth=3.7,
                    delta_stability=1.5,
                    delta_concentration=-2.3,
                    delta_geo=2.6,
                    delta_ops=0.8,
                    delta_stress=1.4,
                    revenue_delta_percent=4.2,
                    margin_delta=1.1,
                    confidence=0.75,
                )
            )
        return common

    def _strategy_learning_priors(self, *, company_id: int) -> Dict[str, Dict[str, float]]:
        try:
            return DecisionMemoryService(self.db).strategy_priors(company_id=company_id, min_samples=2)
        except Exception:  # noqa: BLE001
            return {}

    @staticmethod
    def _learning_adjustment(success_rate: float, sample_size: float, confidence_bias: float) -> float:
        evidence_weight = _clamp(sample_size / 25.0, 0.0, 1.0)
        normalized_success = (success_rate - 0.5) * 2.0
        normalized_confidence = (confidence_bias - 0.5) * 2.0
        return _clamp((normalized_success * 0.06 + normalized_confidence * 0.03) * evidence_weight, -0.08, 0.08)

    def _rank_strategies(
        self,
        *,
        company_id: int,
        baseline: ScoreComponents,
        shock_input: Dict[str, Any],
        shock_impact: DecisionImpact,
        shock_profile: Dict[str, Any],
        shock_distribution: Dict[str, Any],
        iterations: int,
    ) -> List[Dict[str, Any]]:
        priors = self._strategy_learning_priors(company_id=company_id)
        strategies: List[Dict[str, Any]] = []
        calibration = SimulationCalibrationService(self.db).get_calibration(
            company_id=company_id,
            model_scope="shock",
        )
        engine = MonteCarloDecisionEngine(baseline, calibration=calibration)

        for candidate in self._mitigation_candidates(shock_type=str(shock_input.get("shock_type"))):
            combined = self._merge_impacts(shock_impact, candidate)
            profile = engine.simulate_risk_profile(combined, iterations=iterations, shock_context=shock_input)
            distribution = engine.simulate_revenue_distribution(
                combined,
                iterations=iterations,
                downside_threshold_pct=-abs(_safe_float(shock_input.get("downside_threshold_pct"), 15.0)),
                shock_context=shock_input,
            )

            revenue_recovery = _safe_float(distribution.get("expected_revenue_impact_pct")) - _safe_float(
                shock_distribution.get("expected_revenue_impact_pct")
            )
            margin_recovery_bps = _safe_float(distribution.get("expected_margin_impact_bps")) - _safe_float(
                shock_distribution.get("expected_margin_impact_bps")
            )
            downside_reduction = max(
                0.0,
                _safe_float(shock_distribution.get("probability_revenue_decline_beyond_threshold"))
                - _safe_float(distribution.get("probability_revenue_decline_beyond_threshold")),
            )
            rrs_downside_reduction = max(
                0.0,
                _safe_float(shock_profile.get("downside_probability"))
                - _safe_float(profile.get("downside_probability")),
            )
            risk_reduction_score = _clamp(
                (downside_reduction * 100.0 * 0.65) + (rrs_downside_reduction * 100.0 * 0.35),
                0.0,
                100.0,
            )

            confidence_score = _clamp(candidate.confidence, 0.0, 1.0)
            feasibility = self._operational_feasibility(candidate.name)
            prior = priors.get(candidate.name)
            learned_success = _safe_float((prior or {}).get("success_rate"), 0.5)
            probability_of_success = _clamp01(
                (0.45 * confidence_score)
                + (0.30 * (1.0 - _safe_float(profile.get("downside_probability"), 1.0)))
                + (0.15 * feasibility)
                + (0.10 * learned_success)
            )

            base_score = (
                0.33 * _clamp01((revenue_recovery + 20.0) / 40.0)
                + 0.30 * _clamp01(risk_reduction_score / 100.0)
                + 0.20 * probability_of_success
                + 0.10 * confidence_score
                + 0.07 * feasibility
            )
            adjustment = 0.0
            if prior:
                adjustment = self._learning_adjustment(
                    success_rate=_safe_float(prior.get("success_rate"), 0.5),
                    sample_size=_safe_float(prior.get("sample_size"), 0.0),
                    confidence_bias=_safe_float(prior.get("confidence_bias"), 0.5),
                )

            strategy_score = _clamp01(base_score + adjustment)
            strategies.append(
                {
                    "strategy_name": candidate.name,
                    "strategy_score": round(strategy_score, 4),
                    "base_strategy_score": round(base_score, 4),
                    "learning_adjustment": round(adjustment, 4),
                    "expected_revenue_recovery_pct": round(revenue_recovery, 4),
                    "expected_margin_recovery_bps": round(margin_recovery_bps, 2),
                    "risk_reduction_score": round(risk_reduction_score, 4),
                    "probability_of_success": round(probability_of_success, 4),
                    "confidence_score": round(confidence_score, 4),
                    "operational_feasibility": round(feasibility, 4),
                    "projected_downside_probability": round(
                        _safe_float(distribution.get("probability_revenue_decline_beyond_threshold")),
                        4,
                    ),
                    "projected_confidence_interval_95_pct": distribution.get("confidence_interval_95_pct"),
                    "risk_profile": profile,
                    "distribution": distribution,
                    "recommended_mitigation": {
                        "actions": self._strategy_actions(candidate.name, str(shock_input.get("shock_type"))),
                        "owner": "executive_team",
                        "window_days": int(shock_input.get("time_horizon_days") or 90),
                    },
                    "learned_success_rate": _safe_float((prior or {}).get("success_rate"), 0.0) if prior else None,
                    "learned_sample_size": _safe_int((prior or {}).get("sample_size"), 0) if prior else 0,
                }
            )

        strategies.sort(key=lambda row: _safe_float(row.get("strategy_score")), reverse=True)
        for idx, row in enumerate(strategies, start=1):
            row["rank"] = idx
        return strategies

    def _risk_impact_analysis(
        self,
        *,
        company_id: int,
        shock_impact: DecisionImpact,
        shock_profile: Dict[str, Any],
    ) -> Dict[str, Any]:
        try:
            base = self.intelligence.compute(company_id=company_id, persist=False).get("metrics") or {}
        except Exception:  # noqa: BLE001
            base = {}

        baseline_metrics = {
            "business_health_score": _safe_float(base.get("business_health_score"), 60.0),
            "revenue_fragility_index": _safe_float(base.get("revenue_fragility_index"), 45.0),
            "concentration_risk": _safe_float(base.get("sku_dependency_risk"), 40.0),
            "growth_stability": _safe_float(base.get("growth_momentum_signal"), 55.0),
            "operational_volatility": _safe_float(base.get("operational_volatility_score"), 35.0),
            "geographic_exposure_risk": _safe_float(base.get("geographic_exposure_risk"), 35.0),
        }

        severity = abs(_safe_float(shock_impact.revenue_delta_percent)) / 100.0
        fragility_shift = max(0.0, shock_impact.delta_concentration) * 1.2 + max(0.0, -shock_impact.delta_stability) * 0.6 + severity * 18.0
        concentration_shift = max(0.0, shock_impact.delta_concentration) * 1.35 + severity * 11.0
        growth_shift = (shock_impact.delta_growth * 1.1) - (severity * 10.0)
        op_vol_shift = max(0.0, -shock_impact.delta_ops) * 1.45 + (_safe_float(shock_profile.get("std_dev")) * 0.8) + (severity * 7.5)
        health_shift = (
            (shock_impact.delta_growth * 0.7)
            + (shock_impact.delta_stability * 0.5)
            + (shock_impact.delta_ops * 0.3)
            + (_safe_float(shock_impact.revenue_delta_percent) * 0.4)
        )

        simulated = {
            "business_health_score": _clamp(baseline_metrics["business_health_score"] + health_shift, 0.0, 100.0),
            "revenue_fragility_index": _clamp(baseline_metrics["revenue_fragility_index"] + fragility_shift, 0.0, 100.0),
            "concentration_risk": _clamp(baseline_metrics["concentration_risk"] + concentration_shift, 0.0, 100.0),
            "growth_stability": _clamp(baseline_metrics["growth_stability"] + growth_shift, 0.0, 100.0),
            "operational_volatility": _clamp(baseline_metrics["operational_volatility"] + op_vol_shift, 0.0, 100.0),
        }
        simulated["composite_health_proxy"] = _clamp(
            0.25 * simulated["business_health_score"]
            + 0.20 * (100.0 - simulated["revenue_fragility_index"])
            + 0.15 * (100.0 - simulated["concentration_risk"])
            + 0.15 * simulated["growth_stability"]
            + 0.10 * (100.0 - baseline_metrics["geographic_exposure_risk"])
            + 0.15 * (100.0 - simulated["operational_volatility"]),
            0.0,
            100.0,
        )

        metric_deltas = {
            key: round(_safe_float(simulated[key]) - _safe_float(baseline_metrics.get(key, 0.0)), 4)
            for key in ("business_health_score", "revenue_fragility_index", "concentration_risk", "growth_stability", "operational_volatility")
        }
        metric_deltas["composite_health_proxy"] = round(
            _safe_float(simulated["composite_health_proxy"]) - (
                0.25 * baseline_metrics["business_health_score"]
                + 0.20 * (100.0 - baseline_metrics["revenue_fragility_index"])
                + 0.15 * (100.0 - baseline_metrics["concentration_risk"])
                + 0.15 * baseline_metrics["growth_stability"]
                + 0.10 * (100.0 - baseline_metrics["geographic_exposure_risk"])
                + 0.15 * (100.0 - baseline_metrics["operational_volatility"])
            ),
            4,
        )

        return {
            "baseline": {key: round(_safe_float(val), 4) for key, val in baseline_metrics.items()},
            "simulated": {key: round(_safe_float(val), 4) for key, val in simulated.items()},
            "metric_deltas": metric_deltas,
        }

    def run(
        self,
        *,
        company_id: int,
        user_id: int | None,
        question: str | None = None,
        shock_type: str | None = None,
        percentage_change: float | None = None,
        affected_product: str | None = None,
        affected_customer: str | None = None,
        time_horizon_days: int | None = 90,
        confidence_assumption: float | None = 0.72,
        downside_threshold_pct: float | None = 15.0,
        assumptions: Dict[str, Any] | None = None,
        iterations: int = 10000,
        persist: bool = True,
        shock_run_id: str | None = None,
    ) -> Dict[str, Any]:
        assumptions = assumptions or {}
        shock_input = self._build_shock_input(
            question=question,
            assumptions=assumptions,
            shock_type=shock_type,
            percentage_change=percentage_change,
            affected_product=affected_product,
            affected_customer=affected_customer,
            time_horizon_days=time_horizon_days,
            confidence_assumption=confidence_assumption,
            downside_threshold_pct=downside_threshold_pct,
        )
        bounded_iterations = max(1000, min(20000, int(iterations)))
        baseline = self._build_baseline(company_id=company_id)
        shock_impact, cause_details, shock_input = self._build_shock_impact(company_id=company_id, shock_input=shock_input)

        shock_run_id = str(shock_run_id or uuid.uuid4().hex)
        run_row = None
        if persist:
            run_row = (
                self.db.query(FactShockSimulationRun)
                .filter(
                    FactShockSimulationRun.company_id == company_id,
                    FactShockSimulationRun.shock_run_id == shock_run_id,
                )
                .first()
            )
            if run_row is not None and run_row.status == "completed":
                existing = self.get_run(company_id=company_id, shock_run_id=shock_run_id)
                if existing is not None:
                    return existing

            if run_row is not None:
                self.db.query(FactShockStrategyOption).filter(
                    FactShockStrategyOption.company_id == company_id,
                    FactShockStrategyOption.shock_run_fk == run_row.id,
                ).delete(synchronize_session=False)
                run_row.requested_by_user_id = user_id
                run_row.question_text = str(shock_input.get("question") or "")
                run_row.shock_type = str(shock_input.get("shock_type"))
                run_row.shock_parameters_json = _safe_json_payload(shock_input, {})
                run_row.assumptions_json = _safe_json_payload(assumptions, {})
                run_row.status = "running"
                run_row.error_message = None
                run_row.iterations = bounded_iterations
                run_row.model_version = self.MODEL_VERSION
                run_row.problem = None
                run_row.cause = None
                run_row.impact_json = None
                run_row.recommended_decision_json = None
                run_row.expected_outcome_json = None
                run_row.revenue_distribution_json = None
                run_row.risk_impact_json = None
                run_row.started_at = datetime.now(timezone.utc)
                run_row.completed_at = None
            else:
                run_row = FactShockSimulationRun(
                    shock_run_id=shock_run_id,
                    company_id=company_id,
                    requested_by_user_id=user_id,
                    question_text=str(shock_input.get("question") or ""),
                    shock_type=str(shock_input.get("shock_type")),
                    shock_parameters_json=_safe_json_payload(shock_input, {}),
                    assumptions_json=_safe_json_payload(assumptions, {}),
                    status="running",
                    iterations=bounded_iterations,
                    model_version=self.MODEL_VERSION,
                    started_at=datetime.now(timezone.utc),
                )
                self.db.add(run_row)
            self.db.commit()
            self.db.refresh(run_row)

        trigger_stream = EventStreamService.publish_simulation_trigger(
            company_id=company_id,
            scenario_run_id=shock_run_id,
            question=str(shock_input.get("question") or ""),
            assumptions={
                **assumptions,
                "shock_input": shock_input,
            },
            iterations=bounded_iterations,
        )

        try:
            calibration = SimulationCalibrationService(self.db).get_calibration(
                company_id=company_id,
                model_scope="shock",
            )
            engine = MonteCarloDecisionEngine(baseline, calibration=calibration)
            shock_profile = engine.simulate_risk_profile(
                shock_impact,
                iterations=bounded_iterations,
                shock_context=shock_input,
            )
            shock_distribution = engine.simulate_revenue_distribution(
                shock_impact,
                iterations=bounded_iterations,
                downside_threshold_pct=-abs(_safe_float(shock_input.get("downside_threshold_pct"), 15.0)),
                shock_context=shock_input,
            )
            risk_impact = self._risk_impact_analysis(
                company_id=company_id,
                shock_impact=shock_impact,
                shock_profile=shock_profile,
            )
            ranked_strategies = self._rank_strategies(
                company_id=company_id,
                baseline=baseline,
                shock_input=shock_input,
                shock_impact=shock_impact,
                shock_profile=shock_profile,
                shock_distribution=shock_distribution,
                iterations=bounded_iterations,
            )
            top = ranked_strategies[0] if ranked_strategies else None

            problem = (
                f"{str(shock_input.get('shock_type')).replace('_', ' ').title()} scenario introduces "
                f"material downside exposure over {int(shock_input.get('time_horizon_days') or 90)} days."
            )
            cause = cause_details or "Shock perturbation propagated through concentration, growth, and volatility channels."
            impact = {
                "projected_revenue_delta_pct": round(_safe_float(shock_distribution.get("expected_revenue_impact_pct")), 4),
                "projected_margin_delta_bps": round(_safe_float(shock_distribution.get("expected_margin_impact_bps")), 2),
                "downside_probability": round(
                    _safe_float(shock_distribution.get("probability_revenue_decline_beyond_threshold")),
                    4,
                ),
                "confidence_interval_95_pct": shock_distribution.get("confidence_interval_95_pct"),
                "risk_volatility": round(_safe_float(shock_distribution.get("risk_volatility")), 4),
                "risk_changes": risk_impact.get("metric_deltas") or {},
            }
            expected_outcome = {
                "confidence": round(_safe_float((top or {}).get("confidence_score"), _safe_float(shock_input.get("confidence_assumption"), 0.72)), 4),
                "strategy_score": round(_safe_float((top or {}).get("strategy_score")), 4),
                "probability_of_success": round(_safe_float((top or {}).get("probability_of_success")), 4),
                "expected_revenue_recovery_pct": round(_safe_float((top or {}).get("expected_revenue_recovery_pct")), 4),
                "expected_margin_recovery_bps": round(_safe_float((top or {}).get("expected_margin_recovery_bps")), 2),
                "downside_probability_post_mitigation": round(
                    _safe_float((top or {}).get("projected_downside_probability")),
                    4,
                ),
                "mitigation": (top or {}).get("recommended_mitigation") or {},
            }

            decision_memory = {"stored_count": 0, "memory_ids": []}
            if persist and ranked_strategies:
                decision_memory = DecisionMemoryService(self.db).remember_strategies(
                    company_id=company_id,
                    scenario_run_id=shock_run_id,
                    context={
                        "question": shock_input.get("question"),
                        "shock_input": shock_input,
                        "iterations": bounded_iterations,
                    },
                    options=[
                        {
                            "option_name": row.get("strategy_name"),
                            "projected_revenue_delta_pct": row.get("expected_revenue_recovery_pct"),
                            "projected_margin_delta_bps": row.get("expected_margin_recovery_bps"),
                            "risk_delta": {
                                "risk_reduction_score": row.get("risk_reduction_score"),
                                "projected_downside_probability": row.get("projected_downside_probability"),
                            },
                            "confidence": row.get("confidence_score"),
                            "strategy_score": row.get("strategy_score"),
                        }
                        for row in ranked_strategies
                    ],
                )

            completion_stream = EventStreamService.publish_analytics_update(
                company_id=company_id,
                update_type="analytics.shock.completed",
                payload={
                    "shock_run_id": shock_run_id,
                    "shock_type": shock_input.get("shock_type"),
                    "top_strategy": (top or {}).get("strategy_name"),
                    "iterations": bounded_iterations,
                },
            )

            if persist and run_row is not None:
                run_row.status = "completed"
                run_row.problem = problem
                run_row.cause = cause
                run_row.impact_json = _safe_json_payload(impact, {})
                run_row.recommended_decision_json = _safe_json_payload({"primary": (top or {}).get("strategy_name")}, {})
                run_row.expected_outcome_json = _safe_json_payload(expected_outcome, {})
                run_row.revenue_distribution_json = _safe_json_payload(shock_distribution, {})
                run_row.risk_impact_json = _safe_json_payload(risk_impact, {})
                run_row.completed_at = datetime.now(timezone.utc)
                self.db.add(run_row)

                for row in ranked_strategies:
                    self.db.add(
                        FactShockStrategyOption(
                            shock_run_fk=int(run_row.id),
                            company_id=company_id,
                            strategy_name=str(row.get("strategy_name") or ""),
                            rank=_safe_int(row.get("rank"), 0),
                            strategy_score=_safe_float(row.get("strategy_score")),
                            expected_revenue_recovery_pct=_safe_float(row.get("expected_revenue_recovery_pct")),
                            expected_margin_recovery_bps=_safe_float(row.get("expected_margin_recovery_bps")),
                            risk_reduction_score=_safe_float(row.get("risk_reduction_score")),
                            probability_of_success=_safe_float(row.get("probability_of_success")),
                            confidence_score=_safe_float(row.get("confidence_score")),
                            operational_feasibility=_safe_float(row.get("operational_feasibility")),
                            details_json=_safe_json_payload(
                                {
                                    "risk_profile": row.get("risk_profile"),
                                    "distribution": row.get("distribution"),
                                    "recommended_mitigation": row.get("recommended_mitigation"),
                                    "learning_adjustment": row.get("learning_adjustment"),
                                    "base_strategy_score": row.get("base_strategy_score"),
                                },
                                {},
                            ),
                        )
                    )
                self.db.commit()

            payload = {
                "model_version": self.MODEL_VERSION,
                "shock_run_id": shock_run_id,
                "scenario_run_id": shock_run_id,
                "status": "completed",
                "question": shock_input.get("question"),
                "shock_input": shock_input,
                "iterations": bounded_iterations,
                "problem": problem,
                "cause": cause,
                "impact": impact,
                "recommended_decision": (top or {}).get("strategy_name"),
                "expected_outcome": expected_outcome,
                "revenue_distribution": shock_distribution,
                "risk_impact_analysis": risk_impact,
                "ranked_strategies": ranked_strategies,
                "mitigation_recommendations": ranked_strategies[:3],
                "decision_memory": decision_memory,
                "stream": {
                    "trigger": trigger_stream,
                    "completion": completion_stream,
                },
            }
            payload["executive_summary"] = self._executive_summary(
                recommended_decision=str((top or {}).get("strategy_name") or "").strip() or None,
                expected_outcome=expected_outcome,
            )
            return self._attach_provenance(company_id=company_id, payload=payload)
        except Exception as exc:  # noqa: BLE001
            if self.db is not None:
                self.db.rollback()
            if persist and run_row is not None:
                run_row.status = "failed"
                run_row.error_message = str(exc)
                run_row.completed_at = datetime.now(timezone.utc)
                self.db.add(run_row)
                self.db.commit()
            raise ValueError(f"Shock simulation failed: {exc}")

    def get_run(self, *, company_id: int, shock_run_id: str) -> Dict[str, Any] | None:
        run_row = (
            self.db.query(FactShockSimulationRun)
            .filter(
                FactShockSimulationRun.company_id == company_id,
                FactShockSimulationRun.shock_run_id == shock_run_id,
            )
            .first()
        )
        if run_row is None:
            return None

        strategy_rows = (
            self.db.query(FactShockStrategyOption)
            .filter(
                FactShockStrategyOption.company_id == company_id,
                FactShockStrategyOption.shock_run_fk == run_row.id,
            )
            .order_by(FactShockStrategyOption.rank.asc())
            .all()
        )
        ranked_strategies = []
        for row in strategy_rows:
            details = _safe_json_loads(row.details_json, {})
            ranked_strategies.append(
                {
                    "strategy_name": row.strategy_name,
                    "rank": _safe_int(row.rank),
                    "strategy_score": round(_safe_float(row.strategy_score), 4),
                    "expected_revenue_recovery_pct": round(_safe_float(row.expected_revenue_recovery_pct), 4),
                    "expected_margin_recovery_bps": round(_safe_float(row.expected_margin_recovery_bps), 2),
                    "risk_reduction_score": round(_safe_float(row.risk_reduction_score), 4),
                    "probability_of_success": round(_safe_float(row.probability_of_success), 4),
                    "confidence_score": round(_safe_float(row.confidence_score), 4),
                    "operational_feasibility": round(_safe_float(row.operational_feasibility), 4),
                    "recommended_mitigation": details.get("recommended_mitigation") or {},
                    "risk_profile": details.get("risk_profile") or {},
                    "distribution": details.get("distribution") or {},
                    "learning_adjustment": round(_safe_float(details.get("learning_adjustment")), 4),
                    "base_strategy_score": round(_safe_float(details.get("base_strategy_score")), 4),
                }
            )

        top = ranked_strategies[0] if ranked_strategies else None
        impact = _safe_json_loads(run_row.impact_json, {})
        expected_outcome = _safe_json_loads(run_row.expected_outcome_json, {})

        payload = {
            "model_version": run_row.model_version,
            "shock_run_id": run_row.shock_run_id,
            "scenario_run_id": run_row.shock_run_id,
            "status": run_row.status,
            "question": run_row.question_text,
            "shock_input": _safe_json_loads(run_row.shock_parameters_json, {}),
            "iterations": _safe_int(run_row.iterations, 0),
            "problem": run_row.problem or "Shock simulation run.",
            "cause": run_row.cause or "Scenario perturbation was applied to baseline risk and resilience profile.",
            "impact": impact,
            "recommended_decision": (top or {}).get("strategy_name"),
            "expected_outcome": expected_outcome,
            "revenue_distribution": _safe_json_loads(run_row.revenue_distribution_json, {}),
            "risk_impact_analysis": _safe_json_loads(run_row.risk_impact_json, {}),
            "ranked_strategies": ranked_strategies,
            "mitigation_recommendations": ranked_strategies[:3],
            "started_at": str(run_row.started_at) if run_row.started_at else None,
            "completed_at": str(run_row.completed_at) if run_row.completed_at else None,
        }
        payload["executive_summary"] = self._executive_summary(
            recommended_decision=str((top or {}).get("strategy_name") or "").strip() or None,
            expected_outcome=expected_outcome,
        )
        return self._attach_provenance(company_id=company_id, payload=payload)

    def get_strategy_ranking(self, *, company_id: int, shock_run_id: str) -> Dict[str, Any] | None:
        payload = self.get_run(company_id=company_id, shock_run_id=shock_run_id)
        if payload is None:
            return None
        return self._attach_provenance(
            company_id=company_id,
            payload={
            "shock_run_id": payload.get("shock_run_id"),
            "status": payload.get("status"),
            "problem": payload.get("problem"),
            "cause": payload.get("cause"),
            "ranked_strategies": payload.get("ranked_strategies") or [],
            "recommended_decision": payload.get("recommended_decision"),
            "expected_outcome": payload.get("expected_outcome"),
            },
        )
