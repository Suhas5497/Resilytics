from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.services.async_job_service import AsyncJobService
from app.services.assistant.contracts import ExecutionPlan, ToolExecutionResult
from app.services.assistant.tool_rate_limiter import AssistantToolRateLimiter, ToolRateLimitExceeded
from app.services.assistant.tool_registry import ToolRegistry
from app.services.intelligence.composite_intelligence_service import CompositeIntelligenceService
from app.services.intelligence.forecast_service import ForecastService
from app.services.intelligence.strategy_optimization_service import StrategyOptimizationService


class ToolRouter:
    def __init__(self, db: Optional[Session], registry: Optional[ToolRegistry] = None) -> None:
        self.db = db
        self.registry = registry or ToolRegistry()

    def execute(
        self,
        *,
        company_id: int,
        user_id: int | None,
        question: str,
        assumptions: Dict[str, Any],
        iterations: int,
        plan: ExecutionPlan,
    ) -> List[ToolExecutionResult]:
        results: List[ToolExecutionResult] = []
        for step in plan.steps:
            spec = self.registry.get(step.tool)
            try:
                started = time.perf_counter()
                if spec.rate_limit_category is not None:
                    AssistantToolRateLimiter.check(
                        company_id=company_id,
                        user_id=user_id,
                        tool_name=spec.name,
                    )
                payload = getattr(self, f"_tool_{step.tool}")(
                    company_id=company_id,
                    user_id=user_id,
                    question=question,
                    assumptions=assumptions,
                    iterations=iterations,
                )
                results.append(
                    ToolExecutionResult(
                        tool=spec.name,
                        status="ok",
                        summary=self._summarize(spec.name, payload),
                        data=payload,
                        duration_ms=round((time.perf_counter() - started) * 1000.0, 3),
                    )
                )
            except ToolRateLimitExceeded:
                raise
            except Exception as exc:  # noqa: BLE001
                results.append(
                    ToolExecutionResult(
                        tool=spec.name,
                        status="error",
                        summary=f"{spec.name} failed.",
                        error=str(exc),
                        duration_ms=round((time.perf_counter() - started) * 1000.0, 3),
                    )
                )
                break
        return results

    def _tool_get_business_health(
        self,
        *,
        company_id: int,
        user_id: int | None,
        question: str,
        assumptions: Dict[str, Any],
        iterations: int,
    ) -> Dict[str, Any]:
        _ = user_id, question, assumptions, iterations
        service = CompositeIntelligenceService(self.db)
        latest = service.latest_with_details(company_id=company_id)
        return latest or service.compute(company_id=company_id, persist=False)

    def _tool_get_risk_drivers(
        self,
        *,
        company_id: int,
        user_id: int | None,
        question: str,
        assumptions: Dict[str, Any],
        iterations: int,
    ) -> Dict[str, Any]:
        _ = user_id, question, assumptions, iterations
        service = CompositeIntelligenceService(self.db)
        latest = service.latest_with_details(company_id=company_id)
        payload = latest or service.compute(company_id=company_id, persist=False)
        return {
            "problem": payload.get("problem"),
            "cause": payload.get("cause"),
            "impact": payload.get("impact") or {},
            "dominant_risk_driver": payload.get("dominant_risk_driver"),
            "driver_contributions": payload.get("driver_contributions") or [],
            "causal_graph": payload.get("causal_graph") or [],
            "recommended_decision": payload.get("recommended_decision"),
            "expected_outcome": payload.get("expected_outcome") or {},
            "metrics": payload.get("metrics") or {},
        }

    def _tool_run_forecast(
        self,
        *,
        company_id: int,
        user_id: int | None,
        question: str,
        assumptions: Dict[str, Any],
        iterations: int,
    ) -> Dict[str, Any]:
        _ = user_id, question, assumptions
        simulations = max(200, min(2000, int(iterations or 400)))
        return ForecastService(self.db).forecast_3m(company_id=company_id, simulations=simulations)

    def _tool_run_scenario_simulation(
        self,
        *,
        company_id: int,
        user_id: int | None,
        question: str,
        assumptions: Dict[str, Any],
        iterations: int,
    ) -> Dict[str, Any]:
        payload = AsyncJobService(self.db).submit_scenario_run(
            company_id=company_id,
            user_id=user_id,
            question=question,
            assumptions=assumptions,
            iterations=iterations,
            submitted_by=f"assistant:{user_id}" if user_id is not None else "assistant",
        )
        payload["async"] = True
        return payload

    def _tool_run_shock_simulation(
        self,
        *,
        company_id: int,
        user_id: int | None,
        question: str,
        assumptions: Dict[str, Any],
        iterations: int,
    ) -> Dict[str, Any]:
        payload = AsyncJobService(self.db).submit_shock_simulation(
            company_id=company_id,
            user_id=user_id,
            question=question,
            assumptions=assumptions,
            iterations=iterations,
            submitted_by=f"assistant:{user_id}" if user_id is not None else "assistant",
        )
        payload["async"] = True
        return payload

    def _tool_get_strategy_rankings(
        self,
        *,
        company_id: int,
        user_id: int | None,
        question: str,
        assumptions: Dict[str, Any],
        iterations: int,
    ) -> Dict[str, Any]:
        bounded_iterations = max(500, min(3000, int(iterations or 1000)))
        return StrategyOptimizationService(self.db).optimize(
            company_id=company_id,
            user_id=user_id,
            question=question,
            assumptions=assumptions,
            iterations=bounded_iterations,
        )

    @staticmethod
    def _summarize(tool_name: str, payload: Dict[str, Any]) -> str:
        if tool_name == "get_business_health":
            metrics = payload.get("metrics") or {}
            return (
                "Business health computed. "
                f"Composite intelligence={metrics.get('composite_intelligence_score')}, "
                f"confidence={metrics.get('confidence_score')}."
            )
        if tool_name == "get_risk_drivers":
            return f"Risk drivers loaded. Dominant driver={payload.get('dominant_risk_driver') or 'unknown'}."
        if tool_name == "run_forecast":
            return (
                "Forecast generated. "
                f"Expected 90-day revenue={payload.get('expected_total_revenue_3m')}, "
                f"downside probability={payload.get('downside_probability_3m')}."
            )
        if tool_name in {"run_scenario_simulation", "run_shock_simulation"}:
            return f"Async job queued. job_id={payload.get('job_id')}, status={payload.get('status')}."
        if tool_name == "get_strategy_rankings":
            return (
                "Strategy rankings computed. "
                f"Top recommendation={payload.get('recommended_decision') or 'unknown'}."
            )
        return f"{tool_name} completed."
