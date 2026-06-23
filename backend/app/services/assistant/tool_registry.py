from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Iterable, List


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    allowed_intents: List[str] = field(default_factory=list)
    input_schema: Dict[str, object] = field(default_factory=dict)
    output_schema: Dict[str, object] = field(default_factory=dict)
    backend_mapping: str = ""
    requires_async: bool = False
    rate_limit_category: str | None = None
    execution_cost_class: str = "standard"
    tool_dependencies: List[str] = field(default_factory=list)
    estimated_duration_seconds: float = 1.0


class ToolRegistry:
    VERSION = "tool_registry_v4"

    def __init__(self) -> None:
        specs = [
            ToolSpec(
                name="get_business_health",
                description="Compute composite business health and supporting metrics.",
                allowed_intents=[
                    "business_health_diagnosis",
                    "risk_driver_analysis",
                    "scenario_simulation",
                    "strategy_recommendation",
                    "executive_report_request",
                    "decision_followup",
                    "unknown",
                ],
                input_schema={"question": "string", "assumptions": "object"},
                output_schema={"metrics": "object", "problem": "string", "cause": "string"},
                backend_mapping="CompositeIntelligenceService.compute",
                estimated_duration_seconds=0.8,
            ),
            ToolSpec(
                name="get_risk_drivers",
                description="Return dominant structural risk drivers and evidence.",
                allowed_intents=[
                    "business_health_diagnosis",
                    "risk_driver_analysis",
                    "forecast_request",
                    "shock_simulation",
                    "strategy_recommendation",
                    "executive_report_request",
                    "decision_followup",
                    "unknown",
                ],
                input_schema={"question": "string"},
                output_schema={"driver_contributions": "array", "dominant_risk_driver": "string"},
                backend_mapping="CompositeIntelligenceService.latest_with_details/compute",
                estimated_duration_seconds=0.8,
            ),
            ToolSpec(
                name="run_forecast",
                description="Run calibrated 90-day forecast.",
                allowed_intents=["forecast_request", "business_health_diagnosis", "strategy_recommendation", "executive_report_request", "decision_followup"],
                input_schema={"question": "string"},
                output_schema={"expected_total_revenue_3m": "number", "confidence_interval_3m": "array"},
                backend_mapping="ForecastService.forecast_3m",
                estimated_duration_seconds=2.5,
            ),
            ToolSpec(
                name="run_scenario_simulation",
                description="Submit scenario simulation as async job.",
                allowed_intents=["scenario_simulation"],
                input_schema={"question": "string", "assumptions": "object", "iterations": "number"},
                output_schema={"job_id": "string", "status": "string"},
                backend_mapping="AsyncJobService.submit_scenario_run",
                requires_async=True,
                rate_limit_category="heavy_simulation",
                execution_cost_class="heavy",
                tool_dependencies=["get_business_health"],
                estimated_duration_seconds=12.0,
            ),
            ToolSpec(
                name="run_shock_simulation",
                description="Submit shock simulation as async job.",
                allowed_intents=["shock_simulation"],
                input_schema={"question": "string", "assumptions": "object", "iterations": "number"},
                output_schema={"job_id": "string", "status": "string"},
                backend_mapping="AsyncJobService.submit_shock_simulation",
                requires_async=True,
                rate_limit_category="heavy_simulation",
                execution_cost_class="heavy",
                tool_dependencies=["get_risk_drivers"],
                estimated_duration_seconds=12.0,
            ),
            ToolSpec(
                name="get_strategy_rankings",
                description="Return deterministic strategy rankings for a question.",
                allowed_intents=["strategy_recommendation", "business_health_diagnosis", "decision_followup", "unknown"],
                input_schema={"question": "string", "assumptions": "object", "iterations": "number"},
                output_schema={"ranked_strategies": "array", "recommended_decision": "string"},
                backend_mapping="StrategyOptimizationService.optimize",
                rate_limit_category="strategy_analysis",
                execution_cost_class="heavy",
                tool_dependencies=["get_risk_drivers"],
                estimated_duration_seconds=4.0,
            ),
            ToolSpec(
                name="get_product_analysis",
                description="Return top products by revenue with concentration metrics.",
                allowed_intents=["granular_product_analysis"],
                input_schema={"question": "string"},
                output_schema={"top_products": "array", "total_revenue": "number"},
                backend_mapping="KPIEngine.top_products",
                estimated_duration_seconds=0.5,
            ),
            ToolSpec(
                name="get_region_analysis",
                description="Return revenue breakdown by city/region.",
                allowed_intents=["granular_region_analysis"],
                input_schema={"question": "string"},
                output_schema={"cities": "array", "total_revenue": "number"},
                backend_mapping="KPIEngine.revenue_by_city",
                estimated_duration_seconds=0.5,
            ),
            ToolSpec(
                name="get_customer_analysis",
                description="Return top customers by revenue with concentration metrics.",
                allowed_intents=["granular_customer_analysis", "risk_driver_analysis"],
                input_schema={"question": "string"},
                output_schema={"top_customers": "array", "total_revenue": "number"},
                backend_mapping="KPIEngine.customer_concentration",
                estimated_duration_seconds=0.5,
            ),
            ToolSpec(
                name="get_monthly_trend",
                description="Return month-by-month revenue trend with growth rates.",
                allowed_intents=["monthly_trend_analysis"],
                input_schema={"question": "string"},
                output_schema={"monthly_trend": "array", "summary": "object"},
                backend_mapping="KPIEngine.monthly_trend",
                estimated_duration_seconds=0.5,
            ),
            ToolSpec(
                name="get_score_history",
                description="Return earliest vs latest RDI score and trend direction across snapshot history (same model version only).",
                allowed_intents=["business_health_diagnosis", "risk_driver_analysis"],
                input_schema={"question": "string"},
                output_schema={"earliest_rdi_score": "number", "latest_rdi_score": "number", "rdi_trend": "string"},
                backend_mapping="FactKpiSnapshot history query",
                estimated_duration_seconds=0.3,
            ),
        ]
        self._registry = {spec.name: spec for spec in specs}

    def get(self, name: str) -> ToolSpec:
        spec = self._registry.get(str(name or "").strip())
        if spec is None:
            raise KeyError(name)
        return spec

    def names(self) -> set[str]:
        return set(self._registry.keys())

    def all(self) -> Iterable[ToolSpec]:
        return self._registry.values()

    def estimated_duration_seconds(self, tool_names: list[str]) -> float:
        total = 0.0
        for tool_name in tool_names:
            total += float(self.get(tool_name).estimated_duration_seconds)
        return round(total, 3)
