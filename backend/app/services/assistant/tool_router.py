from __future__ import annotations

import re
import time
from typing import Any, Dict, List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.dim_product import DimProduct
from app.models.dim_region import DimRegion
from app.models.fact_kpi_snapshot import FactKpiSnapshot
from app.models.fact_sales import FactSales
from app.services.async_job_service import AsyncJobService
from app.services.assistant.contracts import ExecutionPlan, ToolExecutionResult
from app.services.assistant.tool_rate_limiter import AssistantToolRateLimiter, ToolRateLimitExceeded
from app.services.assistant.tool_registry import ToolRegistry
from app.services.intelligence.composite_intelligence_service import CompositeIntelligenceService
from app.services.intelligence.forecast_service import ForecastService
from app.services.intelligence.strategy_optimization_service import StrategyOptimizationService
from app.services.kpi_engine import KPIEngine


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

    _ANNUAL_FORECAST_TOKENS = (
        "next year", "this year", "annual", "12 month", "12-month", "12months",
        "twelve month", "full year", "fy2", "coming year", "year ahead",
    )

    def _tool_run_forecast(
        self,
        *,
        company_id: int,
        user_id: int | None,
        question: str,
        assumptions: Dict[str, Any],
        iterations: int,
    ) -> Dict[str, Any]:
        _ = user_id, assumptions
        simulations = max(200, min(2000, int(iterations or 400)))
        normalized_question = str(question or "").strip().lower()
        wants_annual = any(token in normalized_question for token in self._ANNUAL_FORECAST_TOKENS)
        # IMPORTANT: do not extend horizon_days past the calibrated 90-day window.
        # The Monte Carlo path simulation mean-reverts each day toward a level_anchor
        # derived from recent history; tested at horizon_days=365 it converges to that
        # anchor and badly *understates* annual revenue for any business with a real
        # growth trend (verified: 12-month total came back within 1.4% of the 3-month
        # total for a ~Rs 4Cr/year business -- nonsensical). The model is only validated
        # at 90 days, so a longer horizon isn't a "12-month forecast", it's a wrong one.
        result = ForecastService(self.db).forecast_3m(company_id=company_id, simulations=simulations)
        if wants_annual and isinstance(result, dict) and "message" not in result:
            expected_3m = result.get("expected_total_revenue_3m")
            ci_3m = result.get("confidence_interval_3m")
            if isinstance(expected_3m, (int, float)):
                result["naive_annual_extrapolation"] = round(float(expected_3m) * 4, 2)
            if isinstance(ci_3m, list) and len(ci_3m) == 2:
                result["naive_annual_extrapolation_interval"] = [round(float(v) * 4, 2) for v in ci_3m]
            result["annual_forecast_caveat"] = (
                "No calibrated 12-month forecast model exists yet -- this engine is only "
                "validated at a 90-day horizon. naive_annual_extrapolation is simply the "
                "3-month expected total multiplied by 4, with no seasonality, trend "
                "compounding, or recalibration for a full year. Treat it as a rough "
                "order-of-magnitude figure, lower confidence than the 3-month forecast, "
                "not as a real annual projection."
            )
        return result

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

    _EXCLUDE_REGION_RE = re.compile(
        r"(?:outside|except)\s+([a-z][a-z\s]{1,30}?)(?:\s+(?:market|region|city)|[^a-z]*$)"
    )

    def _tool_get_product_analysis(
        self,
        *,
        company_id: int,
        user_id: int | None,
        question: str,
        assumptions: Dict[str, Any],
        iterations: int,
    ) -> Dict[str, Any]:
        _ = user_id, assumptions, iterations
        result = KPIEngine(self.db).top_products(company_id=company_id, limit=5)
        exclude_match = self._EXCLUDE_REGION_RE.search(str(question or "").lower())
        if exclude_match:
            exclude_region = exclude_match.group(1).strip().title()
            result["exclude_region"] = exclude_region
            result["products_outside_region"] = self._products_outside_region(
                company_id=company_id, exclude_region=exclude_region
            )
        return result

    def _products_outside_region(self, *, company_id: int, exclude_region: str) -> List[Dict[str, Any]]:
        try:
            total_row = (
                self.db.query(func.sum(FactSales.sales_amount))
                .join(DimRegion, FactSales.region_id == DimRegion.id)
                .filter(
                    FactSales.company_id == company_id,
                    FactSales.sales_amount.isnot(None),
                    FactSales.sales_amount > 0,
                    func.lower(DimRegion.region_name).notlike(f"%{exclude_region.lower()}%"),
                )
                .scalar()
            ) or 0.0
            rows = (
                self.db.query(
                    DimProduct.product_name,
                    func.sum(FactSales.sales_amount).label("revenue"),
                    func.sum(FactSales.quantity).label("quantity"),
                )
                .join(FactSales, FactSales.product_id == DimProduct.id)
                .join(DimRegion, FactSales.region_id == DimRegion.id)
                .filter(
                    FactSales.company_id == company_id,
                    FactSales.sales_amount.isnot(None),
                    FactSales.sales_amount > 0,
                    func.lower(DimRegion.region_name).notlike(f"%{exclude_region.lower()}%"),
                )
                .group_by(DimProduct.product_name)
                .order_by(func.sum(FactSales.sales_amount).desc())
                .limit(5)
                .all()
            )
            outside_total = float(total_row)
            return [
                {
                    "product": row.product_name,
                    "revenue": round(float(row.revenue or 0), 2),
                    "quantity": int(row.quantity or 0),
                    "revenue_share_percent": round(float(row.revenue or 0) / outside_total * 100, 2) if outside_total else 0.0,
                }
                for row in rows
            ]
        except Exception:  # noqa: BLE001
            return []

    def _tool_get_region_analysis(
        self,
        *,
        company_id: int,
        user_id: int | None,
        question: str,
        assumptions: Dict[str, Any],
        iterations: int,
    ) -> Dict[str, Any]:
        _ = user_id, question, assumptions, iterations
        return KPIEngine(self.db).revenue_by_city(company_id=company_id)

    def _tool_get_customer_analysis(
        self,
        *,
        company_id: int,
        user_id: int | None,
        question: str,
        assumptions: Dict[str, Any],
        iterations: int,
    ) -> Dict[str, Any]:
        _ = user_id, question, assumptions, iterations
        return KPIEngine(self.db).customer_concentration(company_id=company_id, limit=10)

    def _tool_get_score_history(
        self,
        *,
        company_id: int,
        user_id: int | None,
        question: str,
        assumptions: Dict[str, Any],
        iterations: int,
    ) -> Dict[str, Any]:
        _ = user_id, question, assumptions, iterations
        rows = (
            self.db.query(FactKpiSnapshot)
            .filter(FactKpiSnapshot.company_id == company_id)
            .order_by(FactKpiSnapshot.snapshot_date.asc())
            .all()
        )
        if not rows:
            return {"snapshot_history_available": False, "message": "No KPI snapshot history available yet."}

        # Cross-model-version deltas reflect a formula change, not real business
        # movement (see RDI_v3_hierarchical migration) -- only compare snapshots
        # computed under the same model version as the most recent one.
        latest_version = rows[-1].model_version
        same_version_rows = [r for r in rows if r.model_version == latest_version]
        if len(same_version_rows) < 2:
            return {
                "snapshot_history_available": False,
                "message": "Only one snapshot exists under the current scoring model -- not enough history for a trend comparison.",
                "model_version": latest_version,
            }

        earliest = same_version_rows[0]
        latest = same_version_rows[-1]
        delta_rdi = round(latest.rdi_score - earliest.rdi_score, 2)
        return {
            "snapshot_history_available": True,
            "model_version": latest_version,
            "snapshot_count_same_version": len(same_version_rows),
            "older_model_version_snapshots_excluded": len(rows) - len(same_version_rows),
            "earliest_snapshot_date": str(earliest.snapshot_date),
            "earliest_rdi_score": round(earliest.rdi_score, 2),
            "earliest_risk_class": earliest.risk_class,
            "latest_snapshot_date": str(latest.snapshot_date),
            "latest_rdi_score": round(latest.rdi_score, 2),
            "latest_risk_class": latest.risk_class,
            "rdi_score_delta": delta_rdi,
            "rdi_trend": "improving" if delta_rdi > 0 else "declining" if delta_rdi < 0 else "flat",
        }

    def _tool_get_monthly_trend(
        self,
        *,
        company_id: int,
        user_id: int | None,
        question: str,
        assumptions: Dict[str, Any],
        iterations: int,
    ) -> Dict[str, Any]:
        _ = user_id, question, assumptions, iterations
        data = KPIEngine(self.db).monthly_trend(company_id=company_id)
        months = data if isinstance(data, list) else []
        valid = [m for m in months if m.get("revenue") is not None and not m.get("partial_period")]
        if not valid:
            return {"monthly_trend": months, "summary": {}}
        best = max(valid, key=lambda m: float(m.get("revenue") or 0))
        worst = min(valid, key=lambda m: float(m.get("revenue") or 0))
        total = sum(float(m.get("revenue") or 0) for m in valid)
        avg = round(total / len(valid), 2)
        latest = valid[-1]
        earliest = valid[0]
        trend_direction = (
            "growing" if float(latest.get("revenue") or 0) > float(earliest.get("revenue") or 0) else "declining"
        )
        return {
            "monthly_trend": months,
            "summary": {
                "best_month": best,
                "worst_month": worst,
                "average_monthly_revenue": avg,
                "trend_direction": trend_direction,
                "total_months": len(valid),
            },
        }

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
        if tool_name == "get_product_analysis":
            products = payload.get("top_products") or []
            top = products[0].get("product") if products else "unknown"
            return f"Product analysis computed. Top product={top}, total products analyzed={len(products)}."
        if tool_name == "get_region_analysis":
            cities = payload.get("cities") or []
            top = cities[0].get("city") if cities else "unknown"
            return f"Region analysis computed. Top city={top}, total cities={len(cities)}."
        if tool_name == "get_customer_analysis":
            customers = payload.get("top_customers") or []
            top = customers[0].get("customer") if customers else "unknown"
            return f"Customer analysis computed. Top customer={top}, total customers={len(customers)}."
        if tool_name == "get_monthly_trend":
            summary = payload.get("summary") or {}
            direction = summary.get("trend_direction") or "unknown"
            months = summary.get("total_months") or 0
            return f"Monthly trend computed. Trend={direction}, months analyzed={months}."
        return f"{tool_name} completed."
