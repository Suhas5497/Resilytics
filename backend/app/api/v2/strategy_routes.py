from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.database import get_db
from app.services.billing.usage_service import UsageService
from app.services.intelligence.strategy_optimization_service import StrategyOptimizationService

router = APIRouter(prefix="/strategy", tags=["Strategy v2"])


class StrategyRankRequest(BaseModel):
    question: str = Field(min_length=4, max_length=2000)
    assumptions: Dict[str, Any] = Field(default_factory=dict)
    iterations: int = Field(default=10000, ge=100, le=10000)
    lambda_risk: float = Field(default=0.6, ge=0.0, le=5.0)


@router.post("/rank")
def rank_strategies(
    payload: StrategyRankRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    UsageService(db).check_and_raise(int(current_user.company_id), "scenario_simulations")
    try:
        result = StrategyOptimizationService(db).optimize(
            company_id=current_user.company_id,
            user_id=current_user.id,
            question=payload.question,
            assumptions=payload.assumptions,
            iterations=payload.iterations,
            lambda_risk=payload.lambda_risk,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    UsageService(db).record(int(current_user.company_id), "scenario_simulations")
    return result
