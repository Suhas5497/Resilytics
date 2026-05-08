from __future__ import annotations

from typing import Any, Dict, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.database import get_db
from app.services.async_job_service import AsyncJobService
from app.services.billing.usage_service import UsageService
from app.services.simulation.strategic_shock_simulation_service import StrategicShockSimulationService

router = APIRouter(prefix="/shocks", tags=["Shock Simulation v2"])


class ShockScenarioRequest(BaseModel):
    question: str | None = Field(default=None, max_length=2000)
    shock_type: Literal[
        "revenue_decline",
        "customer_churn",
        "product_demand_collapse",
        "price_change",
        "cost_increase",
        "marketing_budget_reduction",
    ] | None = None
    percentage_change: float | None = Field(default=None, ge=-100.0, le=100.0)
    affected_product: str | None = Field(default=None, max_length=255)
    affected_customer: str | None = Field(default=None, max_length=255)
    time_horizon_days: int = Field(default=90, ge=7, le=365)
    confidence_assumption: float = Field(default=0.72, ge=0.3, le=0.99)
    downside_threshold_pct: float = Field(default=15.0, ge=0.1, le=90.0)
    assumptions: Dict[str, Any] = Field(default_factory=dict)
    iterations: int = Field(default=10000, ge=1000, le=20000)


@router.post("/scenarios")
def submit_shock_scenario(
    payload: ShockScenarioRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    UsageService(db).check_and_raise(int(current_user.company_id), "shock_simulations")
    try:
        result = AsyncJobService(db).submit_shock_simulation(
            company_id=current_user.company_id,
            user_id=current_user.id,
            question=payload.question,
            shock_type=payload.shock_type,
            percentage_change=payload.percentage_change,
            affected_product=payload.affected_product,
            affected_customer=payload.affected_customer,
            time_horizon_days=payload.time_horizon_days,
            confidence_assumption=payload.confidence_assumption,
            downside_threshold_pct=payload.downside_threshold_pct,
            assumptions=payload.assumptions,
            iterations=payload.iterations,
            submitted_by=f"user:{current_user.id}",
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    UsageService(db).record(int(current_user.company_id), "shock_simulations")
    return result


@router.post("/simulations/execute")
def execute_shock_simulation(
    payload: ShockScenarioRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return submit_shock_scenario(payload=payload, db=db, current_user=current_user)


@router.get("/simulations/{shock_run_id}")
def get_shock_simulation(
    shock_run_id: str,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    payload = StrategicShockSimulationService(db).get_run(
        company_id=current_user.company_id,
        shock_run_id=shock_run_id,
    )
    if payload is None:
        raise HTTPException(status_code=404, detail="Shock simulation run not found.")
    return payload


@router.get("/simulations/{shock_run_id}/strategies")
def get_shock_strategy_ranking(
    shock_run_id: str,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    payload = StrategicShockSimulationService(db).get_strategy_ranking(
        company_id=current_user.company_id,
        shock_run_id=shock_run_id,
    )
    if payload is None:
        raise HTTPException(status_code=404, detail="Shock simulation run not found.")
    return payload
