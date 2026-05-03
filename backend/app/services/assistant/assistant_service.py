from __future__ import annotations

from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.services.assistant.assistant_memory import AssistantMemoryRepository
from app.services.assistant.hybrid_agent_service import HybridAgentService
from app.services.assistant.llm_adapter import LLMAdapter
from app.services.assistant.tool_registry import ToolRegistry


class AssistantService:
    """
    Backward-compatible wrapper around the Phase 1 hybrid assistant core.
    """

    def __init__(
        self,
        db: Optional[Session],
        *,
        hybrid_agent: Optional[HybridAgentService] = None,
        memory_repo: Optional[AssistantMemoryRepository] = None,
        llm_adapter: Optional[LLMAdapter] = None,
    ) -> None:
        self.db = db
        self.memory_repo = memory_repo or (AssistantMemoryRepository(db) if db is not None else None)
        self.llm_adapter = llm_adapter or LLMAdapter()
        self.hybrid_agent = hybrid_agent or HybridAgentService(
            db,
            memory_repo=self.memory_repo,
            llm_adapter=self.llm_adapter,
        )

    def capabilities(self) -> Dict[str, Any]:
        registry = ToolRegistry()
        return {
            "assistant_mode": "hybrid_agent_phase3",
            "response_signature": self.hybrid_agent.version_signature(),
            "intents": list(self.hybrid_agent.intent_classifier.ALLOWED_INTENTS),
            "tools": [
                {
                    "name": spec.name,
                    "description": spec.description,
                    "allowed_intents": spec.allowed_intents,
                    "requires_async": spec.requires_async,
                    "rate_limit_category": spec.rate_limit_category,
                    "execution_cost_class": spec.execution_cost_class,
                    "tool_dependencies": spec.tool_dependencies,
                    "estimated_duration_seconds": spec.estimated_duration_seconds,
                }
                for spec in registry.all()
            ],
            "llm": {
                "enabled": bool(self.llm_adapter.enabled),
                "provider": self.llm_adapter.provider,
                "model": self.llm_adapter.model,
                "circuit": self.llm_adapter.circuit_state(),
            },
            "response_contract": [
                "problem",
                "cause",
                "impact",
                "recommended_decision",
                "expected_outcome",
                "confidence_level",
                "key_finding",
                "main_drivers",
                "potential_impact",
                "confidence",
                "data_coverage",
                "recommended_next_step",
                "navigation_actions",
                "supporting_metrics",
                "assumptions",
                "tool_trace",
                "llm_used",
            ],
        }

    def chat(
        self,
        *,
        company_id: int,
        user_id: int,
        user_role: str,
        message: str,
        history: Optional[List[Dict[str, str]]] = None,
        response_style: str = "balanced",
        conversation_id: Optional[str] = None,
        confirm_actions: bool = False,
        internal_api_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        _ = confirm_actions, internal_api_key
        return self.hybrid_agent.respond(
            company_id=company_id,
            user_id=user_id,
            user_role=user_role,
            question=message,
            assumptions={},
            response_style=response_style,
            conversation_id=conversation_id,
            history=history,
        )

    def list_conversations(self, *, company_id: int, user_id: int, limit: int = 20) -> List[Dict[str, Any]]:
        if self.memory_repo is None:
            return []
        return self.memory_repo.list_conversations(company_id=company_id, user_id=user_id, limit=limit)

    def get_conversation_messages(
        self,
        *,
        company_id: int,
        user_id: int,
        conversation_id: str,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        if self.memory_repo is None:
            return []
        return self.memory_repo.get_messages(
            company_id=company_id,
            user_id=user_id,
            conversation_id=conversation_id,
            limit=limit,
        )
