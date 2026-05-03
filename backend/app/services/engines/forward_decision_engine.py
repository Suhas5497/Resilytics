from dataclasses import dataclass
from typing import Dict, List
import math


# ------------------------------
# Utility
# ------------------------------

def clip(value: float, min_v: float = 0.0, max_v: float = 100.0) -> float:
    return max(min_v, min(max_v, value))


def to_finite_float(value: float, default: float = 0.0) -> float:
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return default
    return numeric if math.isfinite(numeric) else default


def round_dict(values: Dict[str, float], digits: int = 2) -> Dict[str, float]:
    return {key: round(val, digits) for key, val in values.items()}


# ------------------------------
# Core Score Model
# ------------------------------

@dataclass
class ScoreComponents:
    growth: float
    stability: float
    concentration_risk: float
    geo: float
    ops: float
    stress_resistance: float


class RevenueResilienceModel:

    WEIGHTS = {
        "growth": 0.30,
        "stability": 0.20,
        "concentration": 0.20,
        "geo": 0.15,
        "ops": 0.10,
        "stress": 0.05,
    }

    @classmethod
    def compute_rrs(cls, components: ScoreComponents) -> float:
        contributions = cls.component_contributions(components)
        return clip(sum(contributions.values()))

    @classmethod
    def component_contributions(cls, components: ScoreComponents) -> Dict[str, float]:
        return {
            "growth": cls.WEIGHTS["growth"] * components.growth,
            "stability": cls.WEIGHTS["stability"] * components.stability,
            "concentration": cls.WEIGHTS["concentration"] * (100 - components.concentration_risk),
            "geo": cls.WEIGHTS["geo"] * components.geo,
            "ops": cls.WEIGHTS["ops"] * components.ops,
            "stress": cls.WEIGHTS["stress"] * components.stress_resistance,
        }


# ------------------------------
# Decision Impact Object
# ------------------------------

@dataclass
class DecisionImpact:
    name: str
    delta_growth: float = 0.0
    delta_stability: float = 0.0
    delta_concentration: float = 0.0
    delta_geo: float = 0.0
    delta_ops: float = 0.0
    delta_stress: float = 0.0
    revenue_delta_percent: float = 0.0
    margin_delta: float = 0.0
    confidence: float = 0.8

    def normalized(self) -> "DecisionImpact":
        return DecisionImpact(
            name=str(self.name).strip() if self.name else "Unnamed decision",
            delta_growth=to_finite_float(self.delta_growth),
            delta_stability=to_finite_float(self.delta_stability),
            delta_concentration=to_finite_float(self.delta_concentration),
            delta_geo=to_finite_float(self.delta_geo),
            delta_ops=to_finite_float(self.delta_ops),
            delta_stress=to_finite_float(self.delta_stress),
            revenue_delta_percent=to_finite_float(self.revenue_delta_percent),
            margin_delta=to_finite_float(self.margin_delta),
            confidence=clip(to_finite_float(self.confidence, default=0.8), 0.0, 1.0),
        )


# ------------------------------
# Forward Decision Engine
# ------------------------------

class ForwardDecisionEngine:

    def __init__(self, baseline: ScoreComponents):
        self.baseline = self._normalize_components(baseline)
        self.base_rrs = RevenueResilienceModel.compute_rrs(self.baseline)

    @staticmethod
    def _normalize_components(components: ScoreComponents) -> ScoreComponents:
        return ScoreComponents(
            growth=clip(to_finite_float(components.growth)),
            stability=clip(to_finite_float(components.stability)),
            concentration_risk=clip(to_finite_float(components.concentration_risk)),
            geo=clip(to_finite_float(components.geo)),
            ops=clip(to_finite_float(components.ops)),
            stress_resistance=clip(to_finite_float(components.stress_resistance)),
        )

    @staticmethod
    def _apply_impact_to(base: ScoreComponents, impact: DecisionImpact) -> ScoreComponents:
        impact = impact.normalized()
        return ScoreComponents(
            growth=clip(base.growth + impact.delta_growth),
            stability=clip(base.stability + impact.delta_stability),
            concentration_risk=clip(base.concentration_risk + impact.delta_concentration),
            geo=clip(base.geo + impact.delta_geo),
            ops=clip(base.ops + impact.delta_ops),
            stress_resistance=clip(base.stress_resistance + impact.delta_stress),
        )

    @staticmethod
    def _calculate_impact_score(delta_rrs: float, impact: DecisionImpact) -> float:
        revenue_multiplier = max(0.0, 1 + impact.revenue_delta_percent / 100)
        margin_multiplier = max(0.0, 1 + impact.margin_delta / 100)
        downside_penalty = 1.15 if delta_rrs < 0 else 1.0
        return (delta_rrs * impact.confidence * revenue_multiplier * margin_multiplier) / downside_penalty

    def _apply_impact(self, impact: DecisionImpact) -> ScoreComponents:
        return self._apply_impact_to(self.baseline, impact)

    def simulate(self, impact: DecisionImpact) -> Dict:
        impact = impact.normalized()
        projected_components = self._apply_impact(impact)
        projected_rrs = RevenueResilienceModel.compute_rrs(projected_components)
        delta_rrs = projected_rrs - self.base_rrs

        base_contributions = RevenueResilienceModel.component_contributions(self.baseline)
        projected_contributions = RevenueResilienceModel.component_contributions(projected_components)
        delta_contributions = {
            key: projected_contributions[key] - base_contributions[key]
            for key in base_contributions
        }
        impact_score = self._calculate_impact_score(delta_rrs, impact)

        return {
            "decision": impact.name,
            "current_rrs": round(self.base_rrs, 2),
            "projected_rrs": round(projected_rrs, 2),
            "delta_rrs": round(delta_rrs, 2),
            "expected_revenue_delta_percent": round(impact.revenue_delta_percent, 2),
            "expected_margin_delta": round(impact.margin_delta, 2),
            "confidence": round(impact.confidence, 2),
            "impact_score": round(impact_score, 2),
            "current_component_contributions": round_dict(base_contributions),
            "projected_component_contributions": round_dict(projected_contributions),
            "delta_component_contributions": round_dict(delta_contributions),
        }

    def simulate_portfolio(self, impacts: List[DecisionImpact]) -> Dict:
        normalized_impacts = [impact.normalized() for impact in impacts]
        cumulative = self.baseline

        additive_revenue_delta = 0.0
        compounded_revenue_factor = 1.0
        avg_confidence = 0.0
        weighted_confidence = 0.0
        weight_total = 0.0
        total_margin_delta = 0.0
        aggregated_impact_score = 0.0

        running_rrs = self.base_rrs
        for impact in normalized_impacts:
            next_components = self._apply_impact_to(cumulative, impact)
            next_rrs = RevenueResilienceModel.compute_rrs(next_components)
            aggregated_impact_score += self._calculate_impact_score(next_rrs - running_rrs, impact)
            running_rrs = next_rrs
            cumulative = next_components

            additive_revenue_delta += impact.revenue_delta_percent
            compounded_revenue_factor *= max(0.0, 1 + impact.revenue_delta_percent / 100)
            avg_confidence += impact.confidence
            total_margin_delta += impact.margin_delta
            weight = abs(impact.revenue_delta_percent) + abs(impact.margin_delta)
            weighted_confidence += impact.confidence * weight
            weight_total += weight

        projected_rrs = RevenueResilienceModel.compute_rrs(cumulative)
        avg_confidence = avg_confidence / len(normalized_impacts) if normalized_impacts else 0.0
        compounded_revenue_delta = (compounded_revenue_factor - 1) * 100
        weighted_confidence = (
            weighted_confidence / weight_total if weight_total > 0 else avg_confidence
        )

        base_contributions = RevenueResilienceModel.component_contributions(self.baseline)
        projected_contributions = RevenueResilienceModel.component_contributions(cumulative)
        delta_contributions = {
            key: projected_contributions[key] - base_contributions[key]
            for key in base_contributions
        }

        return {
            "current_rrs": round(self.base_rrs, 2),
            "portfolio_rrs": round(projected_rrs, 2),
            "delta_rrs": round(projected_rrs - self.base_rrs, 2),
            "total_revenue_delta_percent": round(additive_revenue_delta, 2),
            "compounded_revenue_delta_percent": round(compounded_revenue_delta, 2),
            "total_margin_delta": round(total_margin_delta, 2),
            "confidence": round(avg_confidence, 2),
            "weighted_confidence": round(weighted_confidence, 2),
            "impact_score": round(aggregated_impact_score, 2),
            "decision_count": len(normalized_impacts),
            "current_component_contributions": round_dict(base_contributions),
            "portfolio_component_contributions": round_dict(projected_contributions),
            "delta_component_contributions": round_dict(delta_contributions),
        }
