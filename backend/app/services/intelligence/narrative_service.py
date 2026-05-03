from __future__ import annotations

from typing import Dict, List


class NarrativeService:
    """
    Deterministic narrative engine (no LLM dependency).
    """

    @staticmethod
    def _safe_float(value: object, default: float = 0.0) -> float:
        try:
            return float(value if value is not None else default)
        except (TypeError, ValueError):
            return default

    @staticmethod
    def generate(
        risk: Dict,
        drift: Dict,
        forecast: Dict,
        explain: Dict,
    ) -> Dict:
        structural = NarrativeService._safe_float(risk.get("structural_risk_index", 0.0))
        operational = NarrativeService._safe_float(risk.get("operational_risk_index", 0.0))
        concentration = NarrativeService._safe_float(risk.get("concentration_risk_index", 0.0))
        fragility = NarrativeService._safe_float(risk.get("growth_fragility_index", 0.0))
        portfolio = NarrativeService._safe_float(risk.get("portfolio_risk_index", 0.0))

        primary = "Balanced"
        if concentration >= max(structural, operational, fragility):
            primary = "SKU Concentration Pressure"
        elif operational >= max(structural, concentration, fragility):
            primary = "Operational Volatility Pressure"
        elif structural >= max(concentration, operational, fragility):
            primary = "Structural Diversification Pressure"
        elif fragility >= max(concentration, operational, structural):
            primary = "Growth Fragility Pressure"

        secondary = "No secondary risk detected."
        sorted_risks = sorted(
            [
                ("Structural", structural),
                ("Operational", operational),
                ("Concentration", concentration),
                ("Growth Fragility", fragility),
            ],
            key=lambda x: x[1],
            reverse=True,
        )
        if len(sorted_risks) > 1 and sorted_risks[1][1] >= 45:
            secondary = f"{sorted_risks[1][0]} risk is the secondary pressure."

        drift_flag = (drift or {}).get("alert_flag")
        downside = NarrativeService._safe_float((forecast or {}).get("downside_probability_3m", 0.0))
        stability_outlook = "Stable"
        if drift_flag == "STRUCTURAL_DRIFT_ALERT" or portfolio >= 65:
            stability_outlook = "Fragile"
        elif downside >= 0.35:
            stability_outlook = "Cautious"

        actions: List[str] = []
        if concentration >= 55:
            actions.append("Accelerate SKU mix diversification and reduce top-product dependency.")
        if operational >= 55:
            actions.append("Tighten operational controls to compress volatility.")
        if fragility >= 55:
            actions.append("Prioritize reliable growth channels over high-variance expansion.")
        if drift_flag == "STRUCTURAL_DRIFT_ALERT":
            actions.append("Trigger structural drift playbook and monitor daily deltas.")
        if not actions:
            actions.append("Maintain balanced execution and monitor leading indicators weekly.")

        dominant_contributor = explain.get("dominant_contributor", "unknown")
        executive_brief = (
            f"Primary Risk Driver: {primary}. "
            f"Portfolio risk index is {portfolio:.1f}. "
            f"RDI movement is currently most influenced by '{dominant_contributor}'."
        )

        return {
            "primary_risk_driver": primary,
            "secondary_risk": secondary,
            "stability_outlook": stability_outlook,
            "tactical_action": actions[0],
            "action_plan": actions,
            "executive_brief": executive_brief,
        }
