from __future__ import annotations

from typing import List, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.database import get_db
from app.models.user import User
from app.services.assistant.assistant_service import AssistantService
from app.services.assistant.tool_rate_limiter import ToolRateLimitExceeded
from app.services.audit_service import write_audit_event
from app.services.billing.usage_service import UsageService

router = APIRouter(prefix="/assistant", tags=["Assistant"])


class AssistantHistoryTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=1200)


class AssistantChatRequest(BaseModel):
    message: str = Field(min_length=2, max_length=3000)
    history: List[AssistantHistoryTurn] = Field(default_factory=list)
    response_style: Literal["brief", "balanced", "detailed"] = "balanced"
    conversation_id: str | None = Field(default=None, min_length=8, max_length=64)
    confirm_actions: bool = False


@router.get("/capabilities")
def assistant_capabilities(
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    return AssistantService(db).capabilities()


@router.post("/chat")
def assistant_chat(
    payload: AssistantChatRequest,
    x_internal_api_key: str | None = Header(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    UsageService(db).check_and_raise(int(current_user.company_id), "ai_queries")
    service = AssistantService(db)
    try:
        result = service.chat(
            company_id=int(current_user.company_id),
            user_id=int(current_user.id),
            user_role=str(current_user.role or ""),
            message=payload.message,
            history=[{"role": turn.role, "content": turn.content} for turn in payload.history],
            response_style=payload.response_style,
            conversation_id=payload.conversation_id,
            confirm_actions=payload.confirm_actions,
            internal_api_key=x_internal_api_key,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except ToolRateLimitExceeded as exc:
        raise HTTPException(status_code=429, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    write_audit_event(
        db,
        event_type="assistant_chat",
        company_id=current_user.company_id,
        user_id=current_user.id,
        metadata={
            "trace_id": result.get("trace_id"),
            "intent": (result.get("intent") or {}).get("name"),
            "intent_confidence": (result.get("intent") or {}).get("confidence"),
            "llm_used": (result.get("llm") or {}).get("used"),
            "guard_blocked": (result.get("guardrails") or {}).get("blocked"),
            "tool_plan_size": len(result.get("tool_plan") or []),
            "conversation_id": result.get("conversation_id"),
            "action_requested_count": len((result.get("actions") or {}).get("requested") or []),
            "action_executed_count": len((result.get("actions") or {}).get("executed") or []),
        },
    )
    db.commit()
    UsageService(db).record(int(current_user.company_id), "ai_queries")
    return result


@router.get("/conversations")
def list_conversations(
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    service = AssistantService(db)
    return {
        "items": service.list_conversations(
            company_id=int(current_user.company_id),
            user_id=int(current_user.id),
            limit=limit,
        )
    }


@router.get("/conversations/{conversation_id}/messages")
def get_conversation_messages(
    conversation_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    service = AssistantService(db)
    items = service.get_conversation_messages(
        company_id=int(current_user.company_id),
        user_id=int(current_user.id),
        conversation_id=conversation_id,
        limit=limit,
    )
    return {
        "conversation_id": conversation_id,
        "items": items,
    }
