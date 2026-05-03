from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import get_current_user, require_admin
from app.database import get_db
from app.security import require_internal_api_key
from app.services.async_job_service import AsyncJobService
from app.services.intelligence.composite_intelligence_service import CompositeIntelligenceService
from app.services.intelligence.insight_narration_engine import InsightNarrationEngine
from app.services.intelligence.provenance_service import ProvenanceService
from app.services.intelligence.tenant_data_state_service import TenantDataStateService
from app.services.platform.redis_cache_service import RedisCacheService
from app.services.simulation.scenario_run_service import ScenarioRunService
from app.services.simulation.strategic_shock_simulation_service import StrategicShockSimulationService

router = APIRouter(prefix="/executive", tags=["Executive v2"])


class ScenarioRunRequest(BaseModel):
    question: str = Field(min_length=4, max_length=2000)
    assumptions: Dict[str, Any] = Field(default_factory=dict)
    iterations: int = Field(default=10000, ge=100, le=10000)
    lambda_risk: float = Field(default=0.6, ge=0.0, le=5.0)


class InsightNarrationRequest(BaseModel):
    question: str | None = Field(default=None, max_length=2000)
    assumptions: Dict[str, Any] = Field(default_factory=dict)
    include_strategy: bool = True


class ShockScenarioRequest(BaseModel):
    question: str | None = Field(default=None, max_length=2000)
    shock_type: str | None = Field(default=None, max_length=40)
    percentage_change: float | None = Field(default=None, ge=-100.0, le=100.0)
    affected_product: str | None = Field(default=None, max_length=255)
    affected_customer: str | None = Field(default=None, max_length=255)
    time_horizon_days: int = Field(default=90, ge=7, le=365)
    confidence_assumption: float = Field(default=0.72, ge=0.3, le=0.99)
    downside_threshold_pct: float = Field(default=15.0, ge=0.1, le=90.0)
    assumptions: Dict[str, Any] = Field(default_factory=dict)
    iterations: int = Field(default=10000, ge=1000, le=20000)


@router.get("/command-center")
def command_center(
    use_cache: bool = Query(default=True),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    data_state = TenantDataStateService(db).evaluate(company_id=current_user.company_id, module_key="executive")
    if data_state["is_blocking_data_state"]:
        return ProvenanceService.attach(
            payload={
            "company_id": current_user.company_id,
            "problem": None,
            "cause": None,
            "impact": None,
            "recommended_decision": None,
            "expected_outcome": None,
            "metrics": None,
            "top_risk_drivers": [],
            "snapshot_date": None,
            "model_version": None,
            **data_state,
        },
            module_key="executive",
            data_state_meta=data_state,
        )
    cache_key = f"resilytics:v2:c{current_user.company_id}:executive:command-center"
    if use_cache:
        cached = RedisCacheService.get_json(cache_key)
        if cached is not None:
            return cached

    service = CompositeIntelligenceService(db)
    latest = service.latest_with_details(company_id=current_user.company_id)
    payload = latest or service.compute(company_id=current_user.company_id, persist=False)
    drivers = sorted(
        payload.get("driver_contributions") or [],
        key=lambda item: float(item.get("contribution_score", 0.0)),
        reverse=True,
    )
    response = ProvenanceService.attach(
        payload={
        "company_id": current_user.company_id,
        "problem": payload.get("problem"),
        "cause": payload.get("cause"),
        "impact": payload.get("impact"),
        "recommended_decision": payload.get("recommended_decision"),
        "expected_outcome": payload.get("expected_outcome"),
        "metrics": payload.get("metrics"),
        "top_risk_drivers": drivers[:3],
        "snapshot_date": payload.get("snapshot_date"),
        "model_version": payload.get("model_version"),
        **data_state,
    },
        module_key="executive",
        data_state_meta=data_state,
    )
    RedisCacheService.set_json(cache_key, response, ttl_seconds=120)
    return response


@router.post("/command-center/refresh")
def refresh_command_center(
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
    _auth: None = Depends(require_internal_api_key),
):
    payload = CompositeIntelligenceService(db).compute(
        company_id=current_user.company_id,
        persist=True,
    )
    RedisCacheService.delete_prefix(f"resilytics:v2:c{current_user.company_id}:executive:")
    return {
        "message": "Intelligence snapshot persisted.",
        **payload,
    }


@router.get("/structural-risk-drivers")
def structural_risk_drivers(
    use_cache: bool = Query(default=True),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    data_state = TenantDataStateService(db).evaluate(company_id=current_user.company_id, module_key="risk")
    if data_state["is_blocking_data_state"]:
        return ProvenanceService.attach(
            payload={
            "company_id": current_user.company_id,
            "problem": None,
            "cause": None,
            "impact": None,
            "recommended_decision": None,
            "expected_outcome": None,
            "driver_contributions": [],
            "causal_graph": [],
            "metrics": None,
            "snapshot_date": None,
            "model_version": None,
            **data_state,
        },
            module_key="risk",
            data_state_meta=data_state,
        )
    cache_key = f"resilytics:v2:c{current_user.company_id}:executive:structural-risk-drivers"
    if use_cache:
        cached = RedisCacheService.get_json(cache_key)
        if cached is not None:
            return cached

    service = CompositeIntelligenceService(db)
    payload = service.latest_with_details(company_id=current_user.company_id)
    if payload is None:
        payload = service.compute(company_id=current_user.company_id, persist=False)
    response = ProvenanceService.attach(
        payload={
        "company_id": current_user.company_id,
        "problem": payload.get("problem"),
        "cause": payload.get("cause"),
        "impact": payload.get("impact"),
        "recommended_decision": payload.get("recommended_decision"),
        "expected_outcome": payload.get("expected_outcome"),
        "driver_contributions": payload.get("driver_contributions") or [],
        "causal_graph": payload.get("causal_graph") or [],
        "metrics": payload.get("metrics"),
        "snapshot_date": payload.get("snapshot_date"),
        "model_version": payload.get("model_version"),
        **data_state,
    },
        module_key="risk",
        data_state_meta=data_state,
    )
    RedisCacheService.set_json(cache_key, response, ttl_seconds=120)
    return response


@router.post("/insights/narrate")
def narrate_insights(
    payload: InsightNarrationRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return InsightNarrationEngine(db).generate(
        company_id=current_user.company_id,
        question=payload.question,
        assumptions=payload.assumptions,
        include_strategy=payload.include_strategy,
    )


@router.post("/scenario-lab/runs")
def create_scenario_run(
    payload: ScenarioRunRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    try:
        return AsyncJobService(db).submit_scenario_run(
            company_id=current_user.company_id,
            user_id=current_user.id,
            question=payload.question,
            assumptions=payload.assumptions,
            iterations=payload.iterations,
            lambda_risk=payload.lambda_risk,
            submitted_by=f"user:{current_user.id}",
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/scenario-lab/runs/{scenario_run_id}")
def get_scenario_run(
    scenario_run_id: str,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    payload = ScenarioRunService(db).get_run(
        company_id=current_user.company_id,
        scenario_run_id=scenario_run_id,
    )
    if payload is None:
        raise HTTPException(status_code=404, detail="Scenario run not found.")
    data_state = TenantDataStateService(db).evaluate(company_id=current_user.company_id, module_key="simulation")
    return ProvenanceService.attach(payload=payload, module_key="simulation", data_state_meta=data_state)


@router.post("/scenario-lab/shocks/runs")
def create_shock_run(
    payload: ShockScenarioRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    try:
        return AsyncJobService(db).submit_shock_simulation(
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


@router.get("/scenario-lab/shocks/runs/{shock_run_id}")
def get_shock_run(
    shock_run_id: str,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    payload = StrategicShockSimulationService(db).get_run(
        company_id=current_user.company_id,
        shock_run_id=shock_run_id,
    )
    if payload is None:
        raise HTTPException(status_code=404, detail="Shock run not found.")
    data_state = TenantDataStateService(db).evaluate(company_id=current_user.company_id, module_key="simulation")
    return ProvenanceService.attach(payload=payload, module_key="simulation", data_state_meta=data_state)


@router.get("/scenario-lab/shocks/runs/{shock_run_id}/strategies")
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
        raise HTTPException(status_code=404, detail="Shock run not found.")
    data_state = TenantDataStateService(db).evaluate(company_id=current_user.company_id, module_key="simulation")
    return ProvenanceService.attach(payload=payload, module_key="simulation", data_state_meta=data_state)
