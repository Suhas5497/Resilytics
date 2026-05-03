from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.auth import get_current_user, require_admin
from app.database import get_db
from app.models.fact_decision_log import FactDecisionLog
from app.security import require_internal_api_key
from app.services.intelligence.decision_evaluation_service import DecisionEvaluationService
from app.services.learning.decision_memory_service import DecisionMemoryService

router = APIRouter(prefix="/learning", tags=["Learning v2"])


class LearningRecomputeRequest(BaseModel):
    min_age_days: int = Field(default=7, ge=1, le=180)
    baseline_window_days: int = Field(default=7, ge=3, le=60)
    outcome_window_days: int = Field(default=7, ge=3, le=60)
    limit: int = Field(default=200, ge=1, le=2000)


class DecisionMemoryOutcomeRequest(BaseModel):
    actual_revenue_delta_pct: float = Field(default=0.0, ge=-1000.0, le=1000.0)
    actual_margin_delta_bps: float = Field(default=0.0, ge=-50000.0, le=50000.0)
    actual_risk_delta: dict = Field(default_factory=dict)
    status: str = Field(default="realized", min_length=3, max_length=20)


@router.get("/calibration")
def learning_calibration(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    row = (
        db.query(
            func.count(FactDecisionLog.id).label("evaluated_count"),
            func.avg(FactDecisionLog.error_magnitude).label("mean_abs_error"),
            func.avg(FactDecisionLog.direction_accuracy).label("direction_accuracy"),
            func.avg(FactDecisionLog.simulation_confidence).label("mean_confidence"),
        )
        .filter(
            FactDecisionLog.company_id == current_user.company_id,
            FactDecisionLog.evaluation_date.isnot(None),
        )
        .first()
    )
    evaluated_count = int(getattr(row, "evaluated_count", 0) or 0)
    mean_abs_error = float(getattr(row, "mean_abs_error", 0.0) or 0.0)
    direction_accuracy = float(getattr(row, "direction_accuracy", 0.0) or 0.0)
    mean_confidence = float(getattr(row, "mean_confidence", 0.0) or 0.0)
    confidence_calibration_gap = abs(mean_confidence - direction_accuracy)

    return {
        "company_id": current_user.company_id,
        "prediction_accuracy": {
            "evaluated_decision_count": evaluated_count,
            "mean_absolute_prediction_error": round(mean_abs_error, 4),
            "direction_accuracy_percent": round(direction_accuracy * 100.0, 2),
        },
        "decision_confidence_calibration": {
            "mean_model_confidence": round(mean_confidence, 4),
            "observed_direction_accuracy": round(direction_accuracy, 4),
            "confidence_calibration_gap": round(confidence_calibration_gap, 4),
        },
        "strategy_success_rate": {
            "value": round(direction_accuracy, 4),
            "definition": "Share of evaluated decisions where predicted and actual revenue direction matched.",
        },
    }


@router.get("/decision-memory")
def list_decision_memory(
    status: str | None = None,
    limit: int = 50,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return DecisionMemoryService(db).list_memory(
        company_id=current_user.company_id,
        status=status,
        limit=limit,
    )


@router.get("/strategy-leaderboard")
def strategy_leaderboard(
    limit: int = 20,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return DecisionMemoryService(db).strategy_leaderboard(
        company_id=current_user.company_id,
        limit=limit,
    )


@router.get("/performance")
def learning_performance(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return DecisionMemoryService(db).learning_metrics(
        company_id=current_user.company_id,
    )


@router.post("/decision-memory/{memory_id}/outcome")
def update_decision_memory_outcome(
    memory_id: str,
    payload: DecisionMemoryOutcomeRequest,
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
    _auth: None = Depends(require_internal_api_key),
):
    try:
        return DecisionMemoryService(db).update_outcome(
            company_id=current_user.company_id,
            memory_id=memory_id,
            actual_revenue_delta_pct=payload.actual_revenue_delta_pct,
            actual_margin_delta_bps=payload.actual_margin_delta_bps,
            actual_risk_delta=payload.actual_risk_delta,
            status=payload.status,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/decision-memory/{memory_id}/outcome/async")
def enqueue_decision_memory_outcome(
    memory_id: str,
    payload: DecisionMemoryOutcomeRequest,
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
    _auth: None = Depends(require_internal_api_key),
):
    try:
        return DecisionMemoryService(db).enqueue_outcome_evaluation(
            company_id=current_user.company_id,
            memory_id=memory_id,
            actual_revenue_delta_pct=payload.actual_revenue_delta_pct,
            actual_margin_delta_bps=payload.actual_margin_delta_bps,
            actual_risk_delta=payload.actual_risk_delta,
            status=payload.status,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/recompute")
def recompute_learning_loop(
    payload: LearningRecomputeRequest,
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
    _auth: None = Depends(require_internal_api_key),
):
    return DecisionEvaluationService(db).evaluate_company(
        company_id=current_user.company_id,
        min_age_days=payload.min_age_days,
        baseline_window_days=payload.baseline_window_days,
        outcome_window_days=payload.outcome_window_days,
        limit=payload.limit,
    )
