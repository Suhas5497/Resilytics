from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.models.fact_async_job import FactAsyncJob
from app.services.simulation.scenario_run_service import ScenarioRunService
from app.services.simulation.strategic_shock_simulation_service import StrategicShockSimulationService
from app.workers._job_runtime import run_job


def _execute_scenario(*, db: Session, row: FactAsyncJob, payload: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any] | None]:
    result = ScenarioRunService(db).run(
        company_id=int(row.company_id),
        user_id=payload.get("user_id"),
        question=str(payload.get("question") or ""),
        assumptions=payload.get("assumptions") or {},
        iterations=int(payload.get("iterations") or 10000),
        lambda_risk=float(payload.get("lambda_risk") or 0.6),
        persist=True,
        scenario_run_id=str(payload.get("scenario_run_id") or ""),
    )
    return result, {
        "type": "scenario_run",
        "scenario_run_id": str(result.get("scenario_run_id") or payload.get("scenario_run_id") or ""),
    }


def _execute_shock(*, db: Session, row: FactAsyncJob, payload: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any] | None]:
    result = StrategicShockSimulationService(db).run(
        company_id=int(row.company_id),
        user_id=payload.get("user_id"),
        question=payload.get("question"),
        shock_type=payload.get("shock_type"),
        percentage_change=payload.get("percentage_change"),
        affected_product=payload.get("affected_product"),
        affected_customer=payload.get("affected_customer"),
        time_horizon_days=int(payload.get("time_horizon_days") or 90),
        confidence_assumption=float(payload.get("confidence_assumption") or 0.72),
        downside_threshold_pct=float(payload.get("downside_threshold_pct") or 15.0),
        assumptions=payload.get("assumptions") or {},
        iterations=int(payload.get("iterations") or 10000),
        persist=True,
        shock_run_id=str(payload.get("shock_run_id") or ""),
    )
    return result, {
        "type": "shock_run",
        "shock_run_id": str(result.get("shock_run_id") or payload.get("shock_run_id") or ""),
    }


def execute_scenario_simulation(job_id: str) -> dict[str, Any]:
    return run_job(job_id=job_id, expected_job_type="scenario_simulation", executor=_execute_scenario)


def execute_shock_simulation(job_id: str) -> dict[str, Any]:
    return run_job(job_id=job_id, expected_job_type="shock_simulation", executor=_execute_shock)
