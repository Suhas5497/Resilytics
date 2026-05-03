from __future__ import annotations

import json
from typing import Any, Callable, Dict, List

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.fact_async_job import FactAsyncJob
from app.models.fact_ingestion_run import FactIngestionRun
from app.modules.decisions.service import DecisionsModuleService
from app.modules.intelligence.service import IntelligenceModuleService
from app.services.assistant.contracts import ToolExecutionResult
from app.services.intelligence.drift_service import DriftService
from app.services.intelligence.forecast_service import ForecastService
from app.services.intelligence.hierarchical_risk_service import HierarchicalRiskService
from app.services.intelligence.phase11_policy_engine import (
    Phase11PolicyConfig,
    Phase11PolicyEngine,
)
from app.services.intelligence.rdi_explain_service import RdiExplainService
from app.services.kpi_engine import KPIEngine


def _safe_json_loads(payload: Any) -> Any:
    if not payload:
        return None
    if isinstance(payload, (dict, list)):
        return payload
    if not isinstance(payload, str):
        return payload
    try:
        return json.loads(payload)
    except json.JSONDecodeError:
        return payload


class AssistantToolExecutor:
    """
    Executes assistant tool plans by reusing existing analytics services.
    """

    def __init__(self, db: Session):
        self.db = db

    def execute_plan(
        self,
        *,
        company_id: int,
        tool_plan: List[str],
        entities: Dict[str, Any],
    ) -> List[ToolExecutionResult]:
        results: List[ToolExecutionResult] = []
        handlers: Dict[str, Callable[[int, Dict[str, Any]], Dict[str, Any]]] = {
            "overview": self._tool_overview,
            "risk_hierarchical": self._tool_risk_hierarchical,
            "rdi_explain": self._tool_rdi_explain,
            "drift_detect": self._tool_drift_detect,
            "forecast_3m": self._tool_forecast_3m,
            "policy_preview": self._tool_policy_preview,
            "recent_decisions": self._tool_recent_decisions,
            "monthly_trend": self._tool_monthly_trend,
            "top_products": self._tool_top_products,
            "geography_distribution": self._tool_geography_distribution,
            "hourly_distribution": self._tool_hourly_distribution,
            "ingestion_runs": self._tool_ingestion_runs,
            "async_jobs_overview": self._tool_async_jobs_overview,
        }

        for tool_name in tool_plan:
            handler = handlers.get(tool_name)
            if handler is None:
                results.append(
                    ToolExecutionResult(
                        tool=tool_name,
                        status="error",
                        summary=f"Tool '{tool_name}' is not registered.",
                        error="unknown_tool",
                    )
                )
                continue
            try:
                payload = handler(company_id, entities)
                results.append(
                    ToolExecutionResult(
                        tool=tool_name,
                        status="ok",
                        summary=self._summarize(tool_name, payload),
                        data=payload,
                    )
                )
            except Exception as exc:  # noqa: BLE001
                results.append(
                    ToolExecutionResult(
                        tool=tool_name,
                        status="error",
                        summary=f"Tool '{tool_name}' failed.",
                        error=str(exc),
                    )
                )
        return results

    def _tool_overview(self, company_id: int, _: Dict[str, Any]) -> Dict[str, Any]:
        return IntelligenceModuleService(self.db, company_id).overview()

    def _tool_risk_hierarchical(self, company_id: int, _: Dict[str, Any]) -> Dict[str, Any]:
        return HierarchicalRiskService(KPIEngine(self.db)).compute(company_id=company_id)

    def _tool_rdi_explain(self, company_id: int, _: Dict[str, Any]) -> Dict[str, Any]:
        return RdiExplainService(self.db).explain(company_id=company_id)

    def _tool_drift_detect(self, company_id: int, entities: Dict[str, Any]) -> Dict[str, Any]:
        threshold = float(entities.get("alert_threshold", 45.0))
        return DriftService(self.db).detect(
            company_id=company_id,
            persist=False,
            alert_threshold=threshold,
        )

    def _tool_forecast_3m(self, company_id: int, entities: Dict[str, Any]) -> Dict[str, Any]:
        return ForecastService(self.db).forecast_3m(
            company_id=company_id,
            horizon_days=int(entities.get("horizon_days", 90)),
            simulations=int(entities.get("simulations", 400)),
        )

    def _tool_policy_preview(self, company_id: int, entities: Dict[str, Any]) -> Dict[str, Any]:
        top_k = int(entities.get("top_k", 3))
        config = Phase11PolicyConfig(
            top_k=top_k,
            iterations=int(max(100, min(10000, entities.get("simulations", 10000)))),
        )
        return Phase11PolicyEngine(
            db=self.db,
            company_id=company_id,
            config=config,
        ).recommend(persist=False)

    def _tool_recent_decisions(self, company_id: int, _: Dict[str, Any]) -> Dict[str, Any]:
        decisions = DecisionsModuleService(self.db, company_id).recent_decisions(limit=10)
        return {
            "count": len(decisions),
            "items": decisions,
        }

    def _tool_monthly_trend(self, company_id: int, entities: Dict[str, Any]) -> Dict[str, Any]:
        year = entities.get("year")
        trend = KPIEngine(self.db).monthly_trend(company_id=company_id, year=year)
        month_count = int(entities.get("month_count", 6))
        month_count = max(1, min(24, month_count))
        recent_points = trend[-month_count:] if trend else []

        total_revenue = sum(float(point.get("revenue", 0.0) or 0.0) for point in recent_points)
        avg_revenue = (total_revenue / len(recent_points)) if recent_points else 0.0
        growth_values = [
            float(point.get("growth_rate", 0.0) or 0.0)
            for point in recent_points
            if point.get("growth_rate") is not None
        ]
        avg_growth = (sum(growth_values) / len(growth_values)) if growth_values else None
        latest_revenue = float(recent_points[-1].get("revenue", 0.0) or 0.0) if recent_points else 0.0

        return {
            "year": year,
            "points": trend,
            "point_count": len(trend),
            "month_count": month_count,
            "recent_points": recent_points,
            "recent_point_count": len(recent_points),
            "period_summary": {
                "total_revenue": round(total_revenue, 2),
                "avg_monthly_revenue": round(avg_revenue, 2),
                "avg_growth_rate": round(avg_growth, 2) if avg_growth is not None else None,
                "latest_month_revenue": round(latest_revenue, 2),
            },
        }

    def _tool_top_products(self, company_id: int, entities: Dict[str, Any]) -> Dict[str, Any]:
        limit = int(entities.get("top_k", 5))
        limit = max(3, min(12, limit))
        return KPIEngine(self.db).top_products(company_id=company_id, limit=limit)

    def _tool_geography_distribution(self, company_id: int, _: Dict[str, Any]) -> Dict[str, Any]:
        return KPIEngine(self.db).revenue_by_city(company_id=company_id)

    def _tool_hourly_distribution(self, company_id: int, _: Dict[str, Any]) -> Dict[str, Any]:
        return KPIEngine(self.db).hourly_distribution(company_id=company_id)

    def _tool_ingestion_runs(self, company_id: int, _: Dict[str, Any]) -> Dict[str, Any]:
        rows = (
            self.db.query(FactIngestionRun)
            .filter(FactIngestionRun.company_id == company_id)
            .order_by(FactIngestionRun.started_at.desc())
            .limit(10)
            .all()
        )
        return {
            "count": len(rows),
            "runs": [
                {
                    "id": int(row.id),
                    "run_kind": row.run_kind,
                    "source_type": row.source_type,
                    "status": row.status,
                    "rows_inserted": int(row.rows_inserted or 0),
                    "rows_skipped": int(row.rows_skipped or 0),
                    "started_at": str(row.started_at) if row.started_at else None,
                    "completed_at": str(row.completed_at) if row.completed_at else None,
                    "summary": _safe_json_loads(row.summary_json),
                }
                for row in rows
            ],
        }

    def _tool_async_jobs_overview(self, company_id: int, _: Dict[str, Any]) -> Dict[str, Any]:
        rows = (
            self.db.query(
                FactAsyncJob.status,
                func.count(FactAsyncJob.id).label("count"),
            )
            .filter(FactAsyncJob.company_id == company_id)
            .group_by(FactAsyncJob.status)
            .all()
        )
        latest = (
            self.db.query(FactAsyncJob)
            .filter(FactAsyncJob.company_id == company_id)
            .order_by(FactAsyncJob.created_at.desc())
            .limit(10)
            .all()
        )
        return {
            "status_counts": {str(row.status): int(row.count or 0) for row in rows},
            "latest_jobs": [
                {
                    "job_id": row.job_id,
                    "job_type": row.job_type,
                    "status": row.status,
                    "attempts": int(row.attempts or 0),
                    "created_at": str(row.created_at) if row.created_at else None,
                    "started_at": str(row.started_at) if row.started_at else None,
                    "completed_at": str(row.completed_at) if row.completed_at else None,
                    "result": _safe_json_loads(row.result_json),
                    "error": row.error_message,
                }
                for row in latest
            ],
        }

    @staticmethod
    def _summarize(tool_name: str, payload: Dict[str, Any]) -> str:
        if tool_name == "overview":
            snapshot = payload.get("snapshot", {})
            revenue = float(snapshot.get("total_revenue", 0.0))
            orders = int(snapshot.get("total_orders", 0))
            return f"Overview fetched. Revenue={revenue:.2f}, orders={orders}."

        if tool_name == "risk_hierarchical":
            risk = float(payload.get("portfolio_risk_index", 0.0))
            return f"Portfolio risk index is {risk:.2f}."

        if tool_name == "rdi_explain":
            rdi = float(payload.get("rdi_score", 0.0))
            driver = payload.get("dominant_contributor")
            return f"RDI={rdi:.2f}. Dominant contributor: {driver}."

        if tool_name == "drift_detect":
            if "drift_score" in payload:
                return f"Drift score={float(payload.get('drift_score', 0.0)):.2f}, alert={payload.get('alert_flag')}."
            return str(payload.get("message") or "Drift output generated.")

        if tool_name == "forecast_3m":
            if "expected_total_revenue_3m" in payload:
                expected = float(payload.get("expected_total_revenue_3m", 0.0))
                downside = float(payload.get("downside_probability_3m", 0.0))
                return f"3M forecast expected revenue={expected:.2f}, downside probability={downside:.2%}."
            return str(payload.get("message") or "Forecast output generated.")

        if tool_name == "policy_preview":
            recs = payload.get("recommendations", [])
            return f"Policy preview generated with {len(recs)} recommendation(s)."

        if tool_name == "recent_decisions":
            return f"Loaded {int(payload.get('count', 0))} recent decisions."

        if tool_name == "monthly_trend":
            recent = int(payload.get("recent_point_count", 0))
            summary = payload.get("period_summary", {}) or {}
            total = float(summary.get("total_revenue", 0.0) or 0.0)
            return f"Monthly analytics ready for {recent} month(s). Total revenue={total:.2f}."

        if tool_name == "top_products":
            top = (payload.get("top_products") or [])
            return f"Top product concentration ready with {len(top)} product rows."

        if tool_name == "geography_distribution":
            cities = (payload.get("cities") or [])
            return f"Geography distribution ready with {len(cities)} city rows."

        if tool_name == "hourly_distribution":
            hourly = (payload.get("hourly_data") or [])
            return f"Hourly distribution ready with {len(hourly)} time buckets."

        if tool_name == "ingestion_runs":
            return f"Loaded {int(payload.get('count', 0))} ingestion run records."

        if tool_name == "async_jobs_overview":
            counts = payload.get("status_counts", {})
            return f"Async job status counts: {counts}."

        return "Tool executed successfully."
