from __future__ import annotations

import json
import os
import re
import time
from typing import Any, Dict, Iterable, Optional

from app.services.assistant.assistant_metrics_service import AssistantMetricsService
from app.services.assistant.contracts import LLMGenerationResult
from app.services.assistant.llm_client import GeminiLLMClient
from app.services.platform.redis_cache_service import RedisCacheService


class LLMAdapter:
    """
    Thin adapter around the Gemini client so assistant orchestration
    remains deterministic even when LLM access is unavailable.
    """

    def __init__(self, client: Optional[GeminiLLMClient] = None) -> None:
        self.client = client or GeminiLLMClient()
        self.failure_threshold = self._env_int("ASSISTANT_LLM_FAILURE_THRESHOLD", 3, 1, 20)
        self.cooldown_seconds = self._env_int("ASSISTANT_LLM_CIRCUIT_COOLDOWN_SECONDS", 60, 10, 3600)
        self.failure_ttl_seconds = self._env_int("ASSISTANT_LLM_FAILURE_TTL_SECONDS", 300, 30, 3600)
        self.retry_max = self._env_int("ASSISTANT_LLM_RETRY_MAX", 1, 0, 5)

    @staticmethod
    def _env_int(name: str, default: int, minimum: int, maximum: int) -> int:
        raw = os.getenv(name)
        if raw is None:
            return default
        try:
            parsed = int(raw)
        except ValueError:
            return default
        return max(minimum, min(maximum, parsed))

    @property
    def enabled(self) -> bool:
        return bool(getattr(self.client, "enabled", False))

    @property
    def provider(self) -> str:
        return str(getattr(self.client, "provider", "gemini"))

    @property
    def model(self) -> str | None:
        return getattr(self.client, "model", None)

    def classify_intent(
        self,
        *,
        question: str,
        allowed_intents: Iterable[str],
        context: Optional[Dict[str, Any]] = None,
    ) -> str | None:
        if not self.enabled or self.is_circuit_open():
            return None

        allowed = [str(item).strip() for item in allowed_intents if str(item).strip()]
        if not allowed:
            return None

        previous_topics = [str(item).strip() for item in list((context or {}).get("previous_topics") or []) if str(item).strip()]
        last_recommendation = str((context or {}).get("last_recommendation") or "").strip()
        context_lines = []
        if previous_topics:
            context_lines.append(f"Previous topics: {', '.join(previous_topics[:4])}")
        if last_recommendation:
            context_lines.append(f"Last recommendation: {last_recommendation}")
        context_text = "\n".join(context_lines)

        context_block = f"Conversation context:\n{context_text}\n" if context_text else ""
        AssistantMetricsService.record_llm_attempt()
        result = self._generate_with_resilience(
            message=(
                "Classify the user question into exactly one of the allowed intents and return only the intent name.\n"
                f"Allowed intents: {', '.join(allowed)}\n"
                f"{context_block}"
                "If the question is a short follow-up to the previous recommendation, prefer the intent implied by that recommendation.\n"
                f"Question: {question}"
            ),
            intent_name="intent_classification",
            response_style="brief",
            tool_payload={"allowed_intents": allowed, "context": context or {}},
            history=[],
        )
        if not result.used or not result.text:
            return None

        normalized = str(result.text or "").strip().lower()
        for item in allowed:
            if normalized == item.lower():
                return item
        for item in allowed:
            if item.lower() in normalized:
                return item
        return None

    def interpret_business_question(
        self,
        *,
        question: str,
        context: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any] | None:
        if not self.enabled or self.is_circuit_open():
            return None

        AssistantMetricsService.record_llm_attempt()
        result = self._generate_with_resilience(
            message=(
                "Interpret the business question and return only valid JSON with keys "
                "business_goal, decision_type, time_horizon, urgency, confidence, rationale.\n"
                "Allowed business_goal: growth, risk_reduction, stability, diagnosis.\n"
                "Allowed decision_type: strategy, analysis, forecast, recovery.\n"
                "Allowed time_horizon: short_term, medium_term, long_term.\n"
                "Allowed urgency: low, medium, high.\n"
                "Do not compute metrics. Do not invent business facts.\n"
                f"Question: {question}"
            ),
            intent_name="business_interpretation",
            response_style="brief",
            tool_payload={"context": context or {}},
            history=[],
        )
        if not result.used or not result.text:
            return None
        return self._parse_json_object(result.text)

    def narrate_response(
        self,
        *,
        question: str,
        response_style: str,
        structured_payload: Dict[str, Any],
        history: list[dict[str, str]] | None = None,
    ) -> LLMGenerationResult:
        if self.is_circuit_open():
            return LLMGenerationResult(
                used=False,
                provider=self.provider,
                model=self.model,
                text="",
                error="llm_circuit_open",
            )
        compact_payload = json.loads(json.dumps(structured_payload, default=str))
        AssistantMetricsService.record_llm_attempt()
        return self._generate_with_resilience(
            message=question,
            intent_name=str(structured_payload.get("intent") or "executive_response"),
            response_style=response_style,
            tool_payload=compact_payload,
            history=history or [],
        )

    def is_circuit_open(self) -> bool:
        payload = RedisCacheService.get_json(self._circuit_key())
        if not isinstance(payload, dict):
            return False
        return str(payload.get("state") or "").strip().lower() == "open"

    def circuit_state(self) -> Dict[str, Any]:
        payload = RedisCacheService.get_json(self._circuit_key())
        if isinstance(payload, dict):
            return payload
        return {"state": "closed"}

    def _generate_with_resilience(self, **kwargs: Any) -> LLMGenerationResult:
        attempts = max(1, self.retry_max + 1)
        last_result: LLMGenerationResult | None = None
        for _ in range(attempts):
            result = self.client.generate(**kwargs)
            last_result = result
            if result.used and result.text:
                self._reset_failure_counter()
                AssistantMetricsService.record_circuit_closed()
                return result
            if self._is_hard_failure(result.error):
                self._record_failure(result.error or "llm_generation_failed", immediate_open=True)
                return result
            self._record_failure(result.error or "llm_generation_failed", immediate_open=False)
        return last_result or LLMGenerationResult(
            used=False,
            provider=self.provider,
            model=self.model,
            text="",
            error="llm_generation_failed",
        )

    @staticmethod
    def _parse_json_object(text: str) -> Dict[str, Any] | None:
        raw = str(text or "").strip()
        if not raw:
            return None
        candidates = [raw]
        fenced = re.findall(r"\{.*\}", raw, flags=re.DOTALL)
        candidates.extend(fenced)
        for candidate in candidates:
            try:
                parsed = json.loads(candidate)
            except Exception:  # noqa: BLE001
                continue
            if isinstance(parsed, dict):
                return parsed
        return None

    def _record_failure(self, error: str, *, immediate_open: bool) -> None:
        AssistantMetricsService.record_llm_failure()
        if immediate_open:
            RedisCacheService.delete(self._failure_key())
            self._open_circuit(error)
            return
        failures = RedisCacheService.increment(self._failure_key(), ttl_seconds=self.failure_ttl_seconds)
        if failures >= self.failure_threshold:
            self._open_circuit(error)

    @staticmethod
    def _is_hard_failure(error: str | None) -> bool:
        normalized = str(error or "").strip().lower()
        if not normalized:
            return False
        return any(
            token in normalized
            for token in (
                "insufficient_quota",
                "billing_hard_limit_reached",
                "incorrect api key",
                "invalid_api_key",
                "authentication",
                "401",
            )
        )

    def _reset_failure_counter(self) -> None:
        RedisCacheService.delete(self._failure_key())
        RedisCacheService.delete(self._circuit_key())

    def _open_circuit(self, error: str) -> None:
        now = time.time()
        RedisCacheService.set_json(
            self._circuit_key(),
            {
                "state": "open",
                "opened_at_epoch": now,
                "cooldown_seconds": self.cooldown_seconds,
                "last_error": str(error)[:500],
            },
            ttl_seconds=self.cooldown_seconds,
        )
        AssistantMetricsService.record_circuit_open()

    @staticmethod
    def _failure_key() -> str:
        return "resilytics:assistant:llm:failures"

    @staticmethod
    def _circuit_key() -> str:
        return "resilytics:assistant:llm:circuit"
