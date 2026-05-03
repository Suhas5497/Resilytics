from __future__ import annotations

from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.services.assistant.assistant_memory import AssistantMemoryRepository
from app.services.assistant.assistant_trace_repository import AssistantTraceRepository
from app.services.platform.redis_cache_service import RedisCacheService


class ConversationContextService:
    CACHE_TTL_SECONDS = 90

    def __init__(
        self,
        db: Optional[Session],
        *,
        memory_repo: Optional[AssistantMemoryRepository] = None,
        trace_repo: Optional[AssistantTraceRepository] = None,
    ) -> None:
        self.db = db
        self.memory_repo = memory_repo or (AssistantMemoryRepository(db) if db is not None else None)
        self.trace_repo = trace_repo or (AssistantTraceRepository(db) if db is not None else None)

    def resolve(
        self,
        *,
        company_id: int,
        user_id: int | None,
        conversation_id: str | None,
    ) -> Dict[str, Any]:
        if user_id is None or not conversation_id:
            return {"history": [], "previous_topics": [], "last_recommendation": None, "last_trace": None}

        cache_key = f"assistant:context:{company_id}:{user_id}:{conversation_id}"
        cached = RedisCacheService.get_json(cache_key)
        if isinstance(cached, dict):
            return cached

        history = []
        if self.memory_repo is not None:
            messages = self.memory_repo.get_messages(
                company_id=company_id,
                user_id=user_id,
                conversation_id=conversation_id,
                limit=12,
            )
            history = self.memory_repo.to_chat_history(messages, max_turns=8)

        traces: List[Dict[str, Any]] = []
        if self.trace_repo is not None:
            traces = self.trace_repo.latest_for_conversation(
                company_id=company_id,
                user_id=user_id,
                conversation_id=conversation_id,
                limit=4,
            )

        previous_topics = []
        last_recommendation = None
        if traces:
            previous_topics = [
                str(item.get("detected_intent") or "")
                for item in traces
                if str(item.get("detected_intent") or "").strip()
            ]
            last_summary = traces[0].get("result_summary") or {}
            last_recommendation = last_summary.get("recommended_decision")

        payload = {
            "history": history,
            "previous_topics": previous_topics,
            "last_recommendation": last_recommendation,
            "last_trace": traces[0] if traces else None,
        }
        RedisCacheService.set_json(cache_key, payload, ttl_seconds=self.CACHE_TTL_SECONDS)
        return payload

    @staticmethod
    def invalidate(*, company_id: int, user_id: int | None, conversation_id: str | None) -> None:
        if user_id is None or not conversation_id:
            return
        RedisCacheService.delete_prefix(f"assistant:context:{company_id}:{user_id}:{conversation_id}")
