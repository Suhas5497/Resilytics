from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import require_admin
from app.database import get_db
from app.services.platform.pilot_readiness_service import PilotReadinessService

router = APIRouter(prefix="/pilot", tags=["Pilot Readiness v2"])

PilotStage = Literal[
    "login",
    "upload",
    "validation",
    "activation",
    "business_health",
    "risk_drivers",
    "shock_simulator",
    "decision_scenarios",
    "ask_resilytics",
    "action",
]


class PilotCheckinRequest(BaseModel):
    participant_name: str = Field(min_length=1, max_length=120)
    participant_id: str | None = Field(default=None, max_length=120)
    session_label: str | None = Field(default=None, max_length=160)
    stage_reached: PilotStage = "activation"
    core_flow_completed: bool = False
    time_to_value_minutes: float | None = Field(default=None, ge=0.0, le=1440.0)
    required_intervention: bool = False
    intervention_reason: str | None = Field(default=None, max_length=400)
    trust_verdict: str = Field(default="mixed", min_length=2, max_length=16)
    took_real_decision: bool = False
    would_pay_today: bool | None = None
    blockers: list[str] = Field(default_factory=list)
    notes: str | None = Field(default=None, max_length=4000)


@router.get("/readiness")
def pilot_readiness(
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
):
    return PilotReadinessService(db).readiness_summary(company_id=current_user.company_id)


@router.get("/check-ins")
def list_pilot_checkins(
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
):
    return PilotReadinessService(db).list_checkins(
        company_id=current_user.company_id,
        limit=limit,
    )


@router.post("/check-ins")
def record_pilot_checkin(
    payload: PilotCheckinRequest,
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
):
    return PilotReadinessService(db).record_checkin(
        company_id=current_user.company_id,
        user_id=current_user.id,
        participant_name=payload.participant_name,
        participant_id=payload.participant_id,
        session_label=payload.session_label,
        stage_reached=payload.stage_reached,
        core_flow_completed=payload.core_flow_completed,
        time_to_value_minutes=payload.time_to_value_minutes,
        required_intervention=payload.required_intervention,
        intervention_reason=payload.intervention_reason,
        trust_verdict=payload.trust_verdict,
        took_real_decision=payload.took_real_decision,
        would_pay_today=payload.would_pay_today,
        blockers=payload.blockers,
        notes=payload.notes,
    )
