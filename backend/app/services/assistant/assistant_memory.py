from __future__ import annotations

from datetime import datetime
import json
from typing import Any, Dict, List

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.fact_assistant_message import FactAssistantMessage


class AssistantMemoryRepository:
    """
    Persistent conversation memory by company/user/conversation.
    """

    def __init__(self, db: Session):
        self.db = db

    def append_message(
        self,
        *,
        company_id: int,
        user_id: int,
        conversation_id: str,
        role: str,
        content: str,
        intent_name: str | None = None,
        metadata: Dict[str, Any] | None = None,
    ) -> int:
        row = FactAssistantMessage(
            company_id=company_id,
            user_id=user_id,
            conversation_id=conversation_id,
            role=(role or "user").strip().lower(),
            content=content,
            intent_name=intent_name,
            metadata_json=json.dumps(metadata or {}, sort_keys=True) if metadata is not None else None,
        )
        self.db.add(row)
        self.db.flush()
        return int(row.id)

    def get_messages(
        self,
        *,
        company_id: int,
        user_id: int,
        conversation_id: str,
        limit: int = 20,
    ) -> List[Dict[str, Any]]:
        rows = (
            self.db.query(FactAssistantMessage)
            .filter(
                FactAssistantMessage.company_id == company_id,
                FactAssistantMessage.user_id == user_id,
                FactAssistantMessage.conversation_id == conversation_id,
            )
            .order_by(FactAssistantMessage.created_at.asc(), FactAssistantMessage.id.asc())
            .limit(max(1, min(200, limit)))
            .all()
        )
        return [self._row_to_dict(row) for row in rows]

    def list_conversations(
        self,
        *,
        company_id: int,
        user_id: int,
        limit: int = 20,
    ) -> List[Dict[str, Any]]:
        rows = (
            self.db.query(
                FactAssistantMessage.conversation_id,
                func.max(FactAssistantMessage.created_at).label("last_at"),
                func.count(FactAssistantMessage.id).label("message_count"),
            )
            .filter(
                FactAssistantMessage.company_id == company_id,
                FactAssistantMessage.user_id == user_id,
            )
            .group_by(FactAssistantMessage.conversation_id)
            .order_by(func.max(FactAssistantMessage.created_at).desc())
            .limit(max(1, min(100, limit)))
            .all()
        )
        return [
            {
                "conversation_id": str(row.conversation_id),
                "last_message_at": str(row.last_at) if row.last_at else None,
                "message_count": int(row.message_count or 0),
            }
            for row in rows
        ]

    @staticmethod
    def to_chat_history(messages: List[Dict[str, Any]], max_turns: int = 10) -> List[Dict[str, str]]:
        if not messages:
            return []
        eligible = [m for m in messages if (m.get("role") or "").lower() in {"user", "assistant"}]
        tail = eligible[-max_turns:]
        return [
            {
                "role": str(m.get("role")),
                "content": str(m.get("content") or ""),
            }
            for m in tail
            if m.get("content")
        ]

    @staticmethod
    def _row_to_dict(row: FactAssistantMessage) -> Dict[str, Any]:
        metadata = None
        if row.metadata_json:
            try:
                metadata = json.loads(row.metadata_json)
            except json.JSONDecodeError:
                metadata = {"raw": row.metadata_json}
        return {
            "id": int(row.id),
            "company_id": int(row.company_id),
            "user_id": int(row.user_id),
            "conversation_id": row.conversation_id,
            "role": row.role,
            "content": row.content,
            "intent_name": row.intent_name,
            "metadata": metadata,
            "created_at": str(row.created_at) if isinstance(row.created_at, datetime) else str(row.created_at),
        }
