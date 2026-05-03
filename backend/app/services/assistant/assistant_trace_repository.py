from __future__ import annotations

from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.models.fact_assistant_trace import FactAssistantTrace


class AssistantTraceRepository:
    def __init__(self, db: Session):
        self.db = db

    def append_trace(
        self,
        *,
        company_id: int,
        user_id: int | None,
        conversation_id: str,
        trace_id: str,
        question_text: str,
        detected_intent: str,
        context_type: str | None,
        context_severity: str | None,
        llm_used: bool,
        fallback_mode: str | None,
        plan: Dict[str, Any],
        tool_trace: List[Dict[str, Any]],
        response_signature: Dict[str, Any],
        result_summary: Dict[str, Any],
    ) -> int:
        row = FactAssistantTrace(
            company_id=company_id,
            user_id=user_id,
            conversation_id=conversation_id,
            trace_id=trace_id,
            question_text=question_text,
            detected_intent=detected_intent,
            context_type=context_type,
            context_severity=context_severity,
            llm_used=bool(llm_used),
            fallback_mode=fallback_mode,
            plan_json=plan,
            tool_trace_json=tool_trace,
            response_signature_json=response_signature,
            result_summary_json=result_summary,
        )
        self.db.add(row)
        self.db.flush()
        return int(row.id)

    def latest_for_conversation(
        self,
        *,
        company_id: int,
        user_id: int | None,
        conversation_id: str,
        limit: int = 5,
    ) -> List[Dict[str, Any]]:
        query = self.db.query(FactAssistantTrace).filter(
            FactAssistantTrace.company_id == company_id,
            FactAssistantTrace.conversation_id == conversation_id,
        )
        if user_id is not None:
            query = query.filter(FactAssistantTrace.user_id == user_id)

        rows = (
            query.order_by(FactAssistantTrace.created_at.desc(), FactAssistantTrace.id.desc())
            .limit(max(1, min(20, limit)))
            .all()
        )
        return [self._row_to_dict(row) for row in rows]

    @staticmethod
    def _row_to_dict(row: FactAssistantTrace) -> Dict[str, Any]:
        return {
            "id": int(row.id),
            "company_id": int(row.company_id),
            "user_id": int(row.user_id) if row.user_id is not None else None,
            "conversation_id": row.conversation_id,
            "trace_id": row.trace_id,
            "question_text": row.question_text,
            "detected_intent": row.detected_intent,
            "context_type": row.context_type,
            "context_severity": row.context_severity,
            "llm_used": bool(row.llm_used),
            "fallback_mode": row.fallback_mode,
            "plan": row.plan_json or {},
            "tool_trace": row.tool_trace_json or [],
            "response_signature": row.response_signature_json or {},
            "result_summary": row.result_summary_json or {},
            "created_at": str(row.created_at) if row.created_at is not None else None,
        }
