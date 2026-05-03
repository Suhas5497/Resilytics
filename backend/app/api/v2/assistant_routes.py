from __future__ import annotations

from typing import Any, Dict, List, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.database import get_db
from app.services.assistant.ask_resilytics_service import AskResilyticsService
from app.services.assistant.tool_rate_limiter import ToolRateLimitExceeded

router = APIRouter(prefix="/assistant", tags=["Assistant v2"])


class AskResilyticsHistoryTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=4000)


class AskResilyticsRequest(BaseModel):
    question: str = Field(min_length=4, max_length=2000)
    assumptions: Dict[str, Any] = Field(default_factory=dict)
    iterations: int = Field(default=10000, ge=100, le=10000)
    history: List[AskResilyticsHistoryTurn] = Field(default_factory=list)
    conversation_id: str | None = Field(default=None, min_length=8, max_length=64)


@router.post("/ask-resilytics")
def ask_resilytics(
    payload: AskResilyticsRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    try:
        return AskResilyticsService(db).ask(
            company_id=current_user.company_id,
            user_id=current_user.id,
            user_role=str(current_user.role or ""),
            question=payload.question,
            assumptions=payload.assumptions,
            iterations=payload.iterations,
            history=[{"role": turn.role, "content": turn.content} for turn in payload.history],
            conversation_id=payload.conversation_id,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except ToolRateLimitExceeded as exc:
        raise HTTPException(status_code=429, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
