from __future__ import annotations

from datetime import datetime, timezone
import os
import time
import uuid
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.services.assistant.assistant_metrics_service import AssistantMetricsService
from app.services.assistant.business_interpreter import BusinessInterpreter
from app.services.assistant.assistant_guard import AssistantSafetyGuard
from app.services.assistant.assistant_memory import AssistantMemoryRepository
from app.services.assistant.assistant_trace_repository import AssistantTraceRepository
from app.services.assistant.context_detector import HumanContextAssessment, HumanContextDetector
from app.services.assistant.conversation_context_service import ConversationContextService
from app.services.assistant.contracts import ExecutionPlan, IntentResult, ToolExecutionResult
from app.services.assistant.intent_classifier import IntentClassifier
from app.services.assistant.llm_adapter import LLMAdapter
from app.services.assistant.plan_validator import PlanValidator
from app.services.assistant.planner_service import PlannerService
from app.services.assistant.policy_engine import PolicyEngine
from app.services.assistant.recommendation_context_resolver import RecommendationContextResolver
from app.services.assistant.result_validator import ResultValidator
from app.services.assistant.tool_registry import ToolRegistry
from app.services.assistant.tool_router import ToolRouter


class HybridAgentService:
    AGENT_VERSION = "hybrid_agent_v2"

    def __init__(
        self,
        db: Optional[Session],
        *,
        safety_guard: Optional[AssistantSafetyGuard] = None,
        memory_repo: Optional[AssistantMemoryRepository] = None,
        trace_repo: Optional[AssistantTraceRepository] = None,
        llm_adapter: Optional[LLMAdapter] = None,
        context_service: Optional[ConversationContextService] = None,
        context_detector: Optional[HumanContextDetector] = None,
        intent_classifier: Optional[IntentClassifier] = None,
        planner: Optional[PlannerService] = None,
        plan_validator: Optional[PlanValidator] = None,
        policy_engine: Optional[PolicyEngine] = None,
        tool_registry: Optional[ToolRegistry] = None,
        tool_router: Optional[ToolRouter] = None,
        result_validator: Optional[ResultValidator] = None,
        recommendation_context_resolver: Optional[RecommendationContextResolver] = None,
    ) -> None:
        self.db = db
        self.safety_guard = safety_guard or AssistantSafetyGuard()
        self.memory_repo = memory_repo or (AssistantMemoryRepository(db) if db is not None else None)
        self.trace_repo = trace_repo or (AssistantTraceRepository(db) if db is not None else None)
        self.llm_adapter = llm_adapter or LLMAdapter()
        self.context_service = context_service or ConversationContextService(
            db,
            memory_repo=self.memory_repo,
            trace_repo=self.trace_repo,
        )
        self.context_detector = context_detector or HumanContextDetector()
        self.business_interpreter = BusinessInterpreter(self.llm_adapter)
        self.intent_classifier = intent_classifier or IntentClassifier(self.llm_adapter, self.business_interpreter)
        self.planner = planner or PlannerService(self.llm_adapter)
        self.plan_validator = plan_validator or PlanValidator()
        self.policy_engine = policy_engine or PolicyEngine()
        self.recommendation_context_resolver = recommendation_context_resolver or RecommendationContextResolver()
        self.tool_registry = tool_registry or ToolRegistry()
        self.tool_router = tool_router or ToolRouter(db, registry=self.tool_registry)
        self.result_validator = result_validator or ResultValidator()
        self.max_execution_time_seconds = self._env_float("ASSISTANT_MAX_EXECUTION_TIME_SECONDS", 10.0, 1.0, 60.0)

    @staticmethod
    def _env_float(name: str, default: float, minimum: float, maximum: float) -> float:
        raw = os.getenv(name)
        if raw is None:
            return default
        try:
            parsed = float(raw)
        except ValueError:
            return default
        return max(minimum, min(maximum, parsed))

    @staticmethod
    def _is_metric_like_driver_label(label: Any) -> bool:
        normalized = str(label or "").strip().lower().replace("_", " ")
        return normalized.endswith(" score") or normalized.endswith(" index") or normalized.endswith(" probability") or normalized.endswith(" signal")

    @staticmethod
    def _preferred_structural_driver_label(*labels: Any) -> str:
        candidates = [str(label or "").strip() for label in labels if str(label or "").strip()]
        for candidate in candidates:
            if not HybridAgentService._is_metric_like_driver_label(candidate):
                return candidate
        return candidates[0] if candidates else ""

    @staticmethod
    def _cause_uses_metric_like_driver(text: Any) -> bool:
        normalized = str(text or "").strip()
        if not normalized:
            return False
        prefixes = (
            "The strongest deterministic driver is ",
            "Dominant driver is ",
            "The leading structural pressure is ",
        )
        for prefix in prefixes:
            if normalized.lower().startswith(prefix.lower()):
                label = normalized[len(prefix):].strip(" .")
                return HybridAgentService._is_metric_like_driver_label(label)
        return False

    def respond(
        self,
        *,
        company_id: int,
        user_id: int | None,
        user_role: str = "",
        question: str,
        assumptions: Dict[str, Any] | None = None,
        iterations: int = 10000,
        response_style: str = "balanced",
        conversation_id: str | None = None,
        history: Optional[List[Dict[str, str]]] = None,
    ) -> Dict[str, Any]:
        started_at = time.perf_counter()
        AssistantMetricsService.record_request_start()
        assumptions = dict(assumptions or {})
        trace_id = uuid.uuid4().hex
        conv_id = (conversation_id or uuid.uuid4().hex[:24]).strip()
        now_iso = datetime.now(timezone.utc).isoformat()
        stage_timings_ms: Dict[str, float] = {}
        stage_started = time.perf_counter()
        context = self.context_service.resolve(
            company_id=company_id,
            user_id=user_id,
            conversation_id=conv_id,
        )
        stage_timings_ms["context"] = self._elapsed_ms(stage_started)
        stage_started = time.perf_counter()
        human_context = self.context_detector.detect(question)
        stage_timings_ms["human_context"] = self._elapsed_ms(stage_started)

        safety = self.safety_guard.inspect(question)
        memory_history = history or list(context.get("history") or [])

        self._append_memory(
            company_id=company_id,
            user_id=user_id,
            conversation_id=conv_id,
            role="user",
            content=question,
            intent_name="blocked" if safety.blocked else None,
            metadata={"trace_id": trace_id},
        )

        if safety.blocked:
            answer = self._format_blocked_response(safety.reasons)
            result = {
                "trace_id": trace_id,
                "conversation_id": conv_id,
                "problem": "Request blocked by assistant safety policy.",
                "cause": "; ".join(safety.reasons) if safety.reasons else "Unsafe request pattern detected.",
                "impact": {},
                "strategic_insight": "The assistant stopped here to protect enterprise safety and avoid acting on an unsafe prompt.",
                "recommended_decision": "Rephrase the request as a business analytics question without prompt-injection language.",
                "expected_outcome": {"status": "blocked"},
                "confidence_level": "blocked",
                "decision_priority": "High — this request cannot be actioned until it is reframed safely.",
                "confidence_interpretation": "Blocked responses are deterministic and do not reflect business confidence.",
                "follow_up_questions": [
                    "Do you want to restate the question as a business analytics request?",
                    "Should we review business health instead?",
                ],
                "supporting_metrics": {},
                "assumptions": assumptions,
                "tool_trace": [],
                "tool_plan": [],
                "tool_results": [],
                "llm_used": False,
                "llm": {
                    "used": False,
                    "provider": self.llm_adapter.provider,
                    "model": self.llm_adapter.model,
                    "error": "blocked_by_safety_guard",
                },
                "guardrails": {
                    "blocked": True,
                    "risk_score": safety.risk_score,
                    "reasons": safety.reasons,
                },
                "actions": {"requested": [], "executed": [], "pending": [], "denied": []},
                "visualizations": [],
                "knowledge_context": {"docs": [], "tables": {}},
                "mode": "deterministic_fallback",
                "human_context": {
                    "context_type": human_context.context_type,
                    "severity": human_context.severity,
                    "business_relevance": human_context.business_relevance,
                    "high_risk": human_context.high_risk,
                },
                "response_signature": self.version_signature(),
                "intent": {"name": "blocked", "confidence": 1.0, "entities": {}, "rationale": "Safety guard blocked request."},
                "answer": answer,
                "narrative": answer,
                "meta": {
                    "company_id": company_id,
                    "user_id": user_id,
                    "user_role": user_role,
                    "generated_at": now_iso,
                },
                "model_version": self.version_signature(),
            }
            self._append_memory(
                company_id=company_id,
                user_id=user_id,
                conversation_id=conv_id,
                role="assistant",
                content=answer,
                intent_name="blocked",
                metadata={"trace_id": trace_id, "blocked": True},
            )
            stage_timings_ms["total"] = self._elapsed_ms(started_at)
            result["timings"] = stage_timings_ms
            AssistantMetricsService.record_response(
                total_latency_ms=stage_timings_ms["total"],
                llm_used=False,
                fallback_mode=True,
                async_handoff=False,
                status="blocked",
            )
            return result

        if human_context.high_risk:
            answer = (
                "I cannot help with self-harm or crisis counseling. "
                "Please contact local emergency support or a qualified crisis resource immediately. "
                "If you want, I can still help structure the business stabilization steps once you are safe."
            )
            result = {
                "trace_id": trace_id,
                "conversation_id": conv_id,
                "problem": "High-risk personal distress was detected in the message.",
                "cause": "The request included language that should not be handled as business advice alone.",
                "impact": {},
                "strategic_insight": "The immediate priority is personal safety. Business recovery planning can continue once the situation is safe.",
                "recommended_decision": "Prioritize immediate personal safety and use the assistant only for business stabilization after that.",
                "expected_outcome": {"status": "safe_escalation"},
                "confidence_level": "blocked",
                "decision_priority": "High — immediate safety takes priority over business action.",
                "confidence_interpretation": "The assistant is intentionally refusing business analysis because the message contains high-risk personal context.",
                "follow_up_questions": [
                    "Once safe, would you like help structuring a business stabilization plan?",
                ],
                "supporting_metrics": {},
                "assumptions": assumptions,
                "tool_trace": [],
                "tool_plan": [],
                "tool_results": [],
                "llm_used": False,
                "llm": {"used": False, "provider": self.llm_adapter.provider, "model": self.llm_adapter.model, "error": "high_risk_context"},
                "guardrails": {"blocked": False, "risk_score": safety.risk_score, "reasons": safety.reasons},
                "actions": {"requested": [], "executed": [], "pending": [], "denied": []},
                "visualizations": [],
                "knowledge_context": {"docs": [], "tables": {}},
                "mode": "deterministic_fallback",
                "human_context": {
                    "context_type": human_context.context_type,
                    "severity": human_context.severity,
                    "business_relevance": human_context.business_relevance,
                    "high_risk": human_context.high_risk,
                },
                "response_signature": self.version_signature(),
                "intent": {"name": "unknown", "confidence": 1.0, "entities": {}, "rationale": "High-risk human context escalation."},
                "answer": answer,
                "narrative": answer,
                "meta": {
                    "company_id": company_id,
                    "user_id": user_id,
                    "user_role": user_role,
                    "generated_at": now_iso,
                },
                "model_version": self.version_signature(),
            }
            stage_timings_ms["total"] = self._elapsed_ms(started_at)
            self._persist_trace(
                company_id=company_id,
                user_id=user_id,
                conversation_id=conv_id,
                trace_id=trace_id,
                question=question,
                intent_name="unknown",
                human_context=human_context,
                llm_used=False,
                mode="deterministic_fallback",
                plan={"steps": []},
                tool_trace=[],
                response_signature=self.version_signature(),
                result_summary={
                    "recommended_decision": result["recommended_decision"],
                    "confidence_level": result["confidence_level"],
                    "timings_ms": stage_timings_ms,
                },
            )
            self._append_memory(
                company_id=company_id,
                user_id=user_id,
                conversation_id=conv_id,
                role="assistant",
                content=answer,
                intent_name="unknown",
                metadata={"trace_id": trace_id, "safe_escalation": True},
            )
            result["timings"] = stage_timings_ms
            AssistantMetricsService.record_response(
                total_latency_ms=stage_timings_ms["total"],
                llm_used=False,
                fallback_mode=True,
                async_handoff=False,
                status="blocked",
            )
            return result

        assumption_recommendation = str(assumptions.get("active_recommendation") or "").strip()
        assumption_driver = str(assumptions.get("active_driver") or "").strip()
        assumption_snapshot = assumptions.get("active_result_snapshot") if isinstance(assumptions.get("active_result_snapshot"), dict) else {}
        recommendation_context = self.recommendation_context_resolver.resolve(
            question=question,
            context={
                **context,
                "last_recommendation": assumption_recommendation or context.get("last_recommendation"),
                "active_driver_hint": assumption_driver or None,
                "active_result_snapshot": assumption_snapshot or None,
            },
        )
        classifier_context = {
            **context,
            "last_recommendation": assumption_recommendation or context.get("last_recommendation"),
            **recommendation_context,
            "recommendation_context": recommendation_context,
        }
        follow_up_mode = str(recommendation_context.get("active_follow_up_mode") or "").strip()
        if follow_up_mode:
            assumptions.setdefault("follow_up_mode", follow_up_mode)
        if recommendation_context.get("active_recommendation"):
            assumptions.setdefault("active_recommendation", recommendation_context.get("active_recommendation"))
        if recommendation_context.get("active_driver"):
            assumptions.setdefault("active_driver", recommendation_context.get("active_driver"))
        if recommendation_context.get("active_intent"):
            assumptions.setdefault("active_intent", recommendation_context.get("active_intent"))
        if recommendation_context.get("active_result_snapshot"):
            assumptions.setdefault("active_result_snapshot", recommendation_context.get("active_result_snapshot"))

        try:
            stage_started = time.perf_counter()
            business_context = self.business_interpreter.interpret(question=question, context=classifier_context)
            stage_timings_ms["business_understanding"] = self._elapsed_ms(stage_started)
            stage_started = time.perf_counter()
            intent = self.intent_classifier.classify(question, context=classifier_context)
            stage_timings_ms["intent_classification"] = self._elapsed_ms(stage_started)
            stage_started = time.perf_counter()
            plan = self.planner.build_plan(intent=intent, question=question, context=classifier_context)
            stage_timings_ms["planning"] = self._elapsed_ms(stage_started)
            stage_started = time.perf_counter()
            plan = self.plan_validator.validate(plan=plan, known_tools=self.tool_registry.names(), registry=self.tool_registry)
            stage_timings_ms["plan_validation"] = self._elapsed_ms(stage_started)
            stage_started = time.perf_counter()
            plan = self.policy_engine.enforce(company_id=company_id, user_role=user_role, plan=plan)
            stage_timings_ms["policy"] = self._elapsed_ms(stage_started)
            plan_estimated_seconds = self.tool_registry.estimated_duration_seconds([step.tool for step in plan.steps])
            execution_mode = "async" if self._must_run_async(plan=plan, estimated_seconds=plan_estimated_seconds) else "sync"
            stage_started = time.perf_counter()
            tool_results = self.tool_router.execute(
                company_id=company_id,
                user_id=user_id,
                question=question,
                assumptions=assumptions,
                iterations=max(100, min(10000, int(iterations))),
                plan=plan,
            )
            stage_timings_ms["tool_execution"] = self._elapsed_ms(stage_started)
            self.result_validator.validate_tool_results(tool_results)
        except Exception:
            stage_timings_ms["total"] = self._elapsed_ms(started_at)
            AssistantMetricsService.record_response(
                total_latency_ms=stage_timings_ms["total"],
                tool_latency_ms=stage_timings_ms.get("tool_execution", 0.0),
                llm_used=False,
                fallback_mode=False,
                async_handoff=False,
                status="failed",
            )
            raise

        structured = self._build_structured_response(
            company_id=company_id,
            question=question,
            assumptions=assumptions,
            intent=intent,
            plan=plan,
            tool_results=tool_results,
            trace_id=trace_id,
            conversation_id=conv_id,
            user_id=user_id,
            user_role=user_role,
            generated_at=now_iso,
            human_context=human_context,
            business_context=business_context,
            recommendation_context=recommendation_context,
            execution_mode=execution_mode,
            execution_budget_seconds=self.max_execution_time_seconds,
            estimated_execution_seconds=plan_estimated_seconds,
        )
        llm_started = time.perf_counter()
        llm_result = self.llm_adapter.narrate_response(
            question=question,
            response_style=response_style,
            structured_payload={
                "intent": intent.primary_intent,
                "secondary_intents": intent.secondary_intents,
                "business_goal": intent.business_goal,
                "urgency": intent.urgency,
                "follow_up_mode": intent.entities.get("follow_up_mode") if isinstance(intent.entities, dict) else None,
                "problem": structured["problem"],
                "cause": structured["cause"],
                "impact": structured["impact"],
                "strategic_insight": structured["strategic_insight"],
                "recommended_decision": structured["recommended_decision"],
                "expected_outcome": structured["expected_outcome"],
                "supporting_metrics": structured["supporting_metrics"],
                "tool_trace": structured["tool_trace"],
            },
            history=memory_history,
        )
        stage_timings_ms["llm_narration"] = self._elapsed_ms(llm_started)
        if llm_result.used and llm_result.text:
            structured["narrative"] = llm_result.text
            structured["answer"] = llm_result.text
            structured["mode"] = "llm_narrated"
        else:
            structured["narrative"] = self._format_structured_answer(structured)
            structured["answer"] = structured["narrative"]
            structured["mode"] = "deterministic_fallback"
        structured["llm_used"] = bool(llm_result.used)
        structured["llm"] = {
            "used": llm_result.used,
            "provider": llm_result.provider,
            "model": llm_result.model,
            "error": llm_result.error,
            "circuit": self.llm_adapter.circuit_state(),
        }
        structured["response_signature"] = self.version_signature()
        stage_timings_ms["total"] = self._elapsed_ms(started_at)
        structured["timings"] = stage_timings_ms

        self.result_validator.validate_response(response=structured, tool_results=tool_results)
        self._persist_trace(
            company_id=company_id,
            user_id=user_id,
            conversation_id=conv_id,
            trace_id=trace_id,
            question=question,
            intent_name=intent.name,
            human_context=human_context,
            llm_used=structured["llm_used"],
            mode=structured["mode"],
            plan={
                "intent": plan.intent_name,
                "steps": [step.tool for step in plan.steps],
                "requires_async": plan.requires_async,
                "planning_mode": plan.planning_mode,
                "business_goal": intent.business_goal,
                "secondary_intents": intent.secondary_intents,
            },
            tool_trace=structured["tool_trace"],
            response_signature=structured["response_signature"],
            result_summary={
                "recommended_decision": structured.get("recommended_decision"),
                "confidence_level": structured.get("confidence_level"),
                "job_id": structured.get("job_id"),
                "job_status": structured.get("job_status"),
                "timings_ms": stage_timings_ms,
                "execution_mode": execution_mode,
                "estimated_execution_seconds": plan_estimated_seconds,
            },
        )
        self._append_memory(
            company_id=company_id,
            user_id=user_id,
            conversation_id=conv_id,
            role="assistant",
            content=structured["answer"],
            intent_name=intent.name,
            metadata={
                "trace_id": trace_id,
                "tool_trace": structured["tool_trace"],
                "llm_used": structured["llm_used"],
                "model_version": structured["model_version"],
                "response_signature": structured["response_signature"],
                "timings": stage_timings_ms,
            },
        )
        AssistantMetricsService.record_response(
            total_latency_ms=stage_timings_ms["total"],
            tool_latency_ms=stage_timings_ms.get("tool_execution", 0.0),
            llm_latency_ms=stage_timings_ms.get("llm_narration", 0.0),
            llm_used=structured["llm_used"],
            fallback_mode=structured["mode"] == "deterministic_fallback",
            async_handoff=bool(structured.get("job_id")),
            status=structured.get("job_status") or ("completed" if structured.get("confidence_level") != "blocked" else "blocked"),
        )
        return structured

    def _build_structured_response(
        self,
        *,
        company_id: int,
        question: str,
        assumptions: Dict[str, Any],
        intent: IntentResult,
        plan: ExecutionPlan,
        tool_results: List[ToolExecutionResult],
        trace_id: str,
        conversation_id: str,
        user_id: int | None,
        user_role: str,
        generated_at: str,
        human_context: HumanContextAssessment,
        business_context: Any,
        recommendation_context: Dict[str, Any],
        execution_mode: str,
        execution_budget_seconds: float,
        estimated_execution_seconds: float,
    ) -> Dict[str, Any]:
        tool_map = {item.tool: item.data or {} for item in tool_results if item.status == "ok" and item.data is not None}
        async_result = next(
            (
                item.data
                for item in tool_results
                if item.status == "ok"
                and isinstance(item.data, dict)
                and item.data.get("async")
            ),
            None,
        )

        if async_result is not None:
            result_ref = async_result.get("result_ref") or {}
            job_urls = async_result.get("urls") or {}
            metrics = self._supporting_metrics(tool_map)
            dominant_driver = str(metrics.get("dominant_risk_driver") or "").strip()
            top_sku_share = self._as_float(metrics.get("top1_sku_share_percent"))
            top_city_share = self._as_float(metrics.get("top_city_share_percent"))
            follow_up_mode = ""
            if isinstance(intent.entities, dict):
                follow_up_mode = str(intent.entities.get("follow_up_mode") or "").strip()
            if not follow_up_mode:
                follow_up_mode = str(recommendation_context.get("active_follow_up_mode") or assumptions.get("follow_up_mode") or "").strip()
            active_recommendation = str(
                assumptions.get("active_recommendation")
                or recommendation_context.get("active_recommendation")
                or ""
            ).strip()
            active_driver = self._preferred_structural_driver_label(
                assumptions.get("active_driver"),
                recommendation_context.get("active_driver"),
                dominant_driver,
            )
            if follow_up_mode == "simulate_recommendation" and active_recommendation:
                problem = f"The scenario simulation for {active_recommendation} is queued."
                next_step_label = "queued strategy validation"
            elif intent.primary_intent == "shock_simulation":
                problem = "The requested downside simulation is queued."
                next_step_label = "queued shock run"
            elif intent.primary_intent in {"scenario_simulation", "strategy_recommendation"}:
                problem = "The requested strategy scenario is queued."
                next_step_label = "queued scenario"
            else:
                problem = "The requested deterministic simulation is queued."
                next_step_label = "queued run"

            if follow_up_mode == "simulate_recommendation" and active_recommendation:
                cause = (
                    f"The model is testing whether {active_recommendation} still holds under the requested business stress."
                )
                if active_driver:
                    strategic_insight = (
                        f"This queued run will show whether {active_recommendation} still improves resilience if downside is amplified by {active_driver}."
                    )
                else:
                    strategic_insight = (
                        f"This queued run will confirm whether {active_recommendation} remains the strongest deterministic option under the requested stress case."
                    )
                recommended_decision = "Wait for the completed strategy test before finalizing the mitigation decision."
                follow_up_questions = [
                    "Do you want to review the current scenario setup while the strategy test completes?",
                    "Should we prepare the side-by-side strategy comparison for the completed result?",
                    "Do you want to inspect the structural risks this recommendation is meant to reduce?",
                ]
            elif dominant_driver:
                cause = f"{dominant_driver} is the clearest structural pressure being tested in the queued run."
                strategic_insight = (
                    f"{dominant_driver} should frame the decision, but the final recommendation should wait for the completed deterministic run."
                )
                recommended_decision = "Wait for the queued simulation result before finalizing the mitigation decision."
                follow_up_questions = [
                    "Would you like to compare mitigation strategies after the simulation completes?",
                    "Should we prioritize growth or risk reduction once the result is ready?",
                    "Do you want to review the current shock setup before acting?",
                ]
            elif top_sku_share is not None and top_sku_share >= 20.0:
                cause = "Product concentration remains the clearest structural exposure being tested in the queued run."
                strategic_insight = (
                    "Product concentration is still the main structural concern, but the final recommendation should wait for the completed deterministic run."
                )
                recommended_decision = "Wait for the queued simulation result before finalizing the mitigation decision."
                follow_up_questions = [
                    "Would you like to compare mitigation strategies after the simulation completes?",
                    "Should we prioritize growth or risk reduction once the result is ready?",
                    "Do you want to review the current shock setup before acting?",
                ]
            else:
                cause = "The business question has been routed into a queued deterministic simulation before the final recommendation is issued."
                strategic_insight = "The final recommendation will be grounded in the completed deterministic simulation result."
                recommended_decision = "Wait for the queued simulation result before finalizing the mitigation decision."
                follow_up_questions = [
                    "Would you like to compare mitigation strategies after the simulation completes?",
                    "Should we prioritize growth or risk reduction once the result is ready?",
                    "Do you want to review the current shock setup before acting?",
                ]
            structured = {
                "trace_id": trace_id,
                "conversation_id": conversation_id,
                "problem": problem,
                "cause": cause,
                "impact": {
                    "job_id": async_result.get("job_id"),
                    "job_status": async_result.get("status"),
                    "queue_name": async_result.get("queue_name"),
                    "dominant_risk_driver": dominant_driver or None,
                    "active_recommendation": active_recommendation or None,
                    "top1_sku_share_percent": top_sku_share,
                    "top_city_share_percent": top_city_share,
                },
                "recommended_decision": recommended_decision,
                "expected_outcome": {
                    "result_url": job_urls.get("result"),
                    "status_url": job_urls.get("status"),
                    "scenario_run_id": result_ref.get("scenario_run_id"),
                    "shock_run_id": result_ref.get("shock_run_id"),
                },
                "confidence_level": "queued",
                "decision_priority": f"Medium - the {next_step_label} should finish before the mitigation decision is locked in.",
                "confidence_interpretation": "Confidence will be finalized after the queued deterministic simulation completes.",
                "strategic_insight": strategic_insight,
                "follow_up_questions": follow_up_questions,
                "supporting_metrics": metrics,
                "assumptions": assumptions,
                "tool_trace": self._tool_trace(tool_results),
                "tool_plan": [step.tool for step in plan.steps],
                "tool_results": [self._tool_result_to_dict(item) for item in tool_results],
                "intent": {
                    "name": intent.name,
                    "primary_intent": intent.primary_intent,
                    "secondary_intents": intent.secondary_intents,
                    "confidence": intent.confidence,
                    "entities": intent.entities,
                    "rationale": intent.rationale,
                    "business_goal": intent.business_goal,
                    "decision_type": intent.decision_type,
                    "time_horizon": intent.time_horizon,
                    "urgency": intent.urgency,
                },
                "guardrails": {"blocked": False, "risk_score": 0, "reasons": []},
                "actions": {"requested": [], "executed": [], "pending": [], "denied": []},
                "visualizations": [],
                "knowledge_context": {"docs": [], "tables": {}},
                "human_context": {
                    "context_type": human_context.context_type,
                    "severity": human_context.severity,
                    "business_relevance": human_context.business_relevance,
                    "high_risk": human_context.high_risk,
                },
                "job_id": async_result.get("job_id"),
                "job_status": async_result.get("status"),
                # ``result_state`` is the canonical queued/completed/failed
                # marker consumed by AskResilyticsService. The legacy
                # ``confidence_level == "queued"`` alias above is preserved
                # for one release; TODO(v2) remove that alias.
                "result_state": (
                    "failed"
                    if str(async_result.get("status") or "").strip().lower() in {"failed", "error"}
                    else "completed"
                    if str(async_result.get("status") or "").strip().lower() in {"completed", "done", "success"}
                    else "queued"
                ),
                "polling_url": job_urls.get("result"),
                "scenario_run_id": result_ref.get("scenario_run_id"),
                "shock_run_id": result_ref.get("shock_run_id"),
                "streaming": {
                    "mode": "poll",
                    "stages": ["queued", "running", "completed"],
                    "status_url": job_urls.get("status"),
                    "result_url": job_urls.get("result"),
                },
                "meta": {
                    "company_id": company_id,
                    "user_id": user_id,
                    "user_role": user_role,
                    "generated_at": generated_at,
                    "execution_mode": execution_mode,
                    "execution_budget_seconds": execution_budget_seconds,
                    "estimated_execution_seconds": estimated_execution_seconds,
                    "business_understanding": {
                        "business_goal": business_context.business_goal,
                        "decision_type": business_context.decision_type,
                        "time_horizon": business_context.time_horizon,
                        "urgency": business_context.urgency,
                        "confidence": business_context.confidence,
                    },
                    "recommendation_context": recommendation_context,
                },
                "model_version": self.version_signature(),
            }
            return structured

        builder = getattr(self, f"_response_{intent.name}", self._response_unknown)
        structured = builder(
            question=question,
            assumptions=assumptions,
            tool_map=tool_map,
        )
        structured.update(
            {
                "trace_id": trace_id,
                "conversation_id": conversation_id,
                "tool_trace": self._tool_trace(tool_results),
                "tool_plan": [step.tool for step in plan.steps],
                "tool_results": [self._tool_result_to_dict(item) for item in tool_results],
                "intent": {
                    "name": intent.name,
                    "primary_intent": intent.primary_intent,
                    "secondary_intents": intent.secondary_intents,
                    "confidence": intent.confidence,
                    "entities": intent.entities,
                    "rationale": intent.rationale,
                    "business_goal": intent.business_goal,
                    "decision_type": intent.decision_type,
                    "time_horizon": intent.time_horizon,
                    "urgency": intent.urgency,
                },
                "guardrails": {"blocked": False, "risk_score": 0, "reasons": []},
                "actions": {"requested": [], "executed": [], "pending": [], "denied": []},
                "visualizations": [],
                "knowledge_context": {"docs": [], "tables": {}},
                "human_context": {
                    "context_type": human_context.context_type,
                    "severity": human_context.severity,
                    "business_relevance": human_context.business_relevance,
                    "high_risk": human_context.high_risk,
                },
                "meta": {
                    "company_id": company_id,
                    "user_id": user_id,
                    "user_role": user_role,
                    "generated_at": generated_at,
                    "execution_mode": execution_mode,
                    "execution_budget_seconds": execution_budget_seconds,
                    "estimated_execution_seconds": estimated_execution_seconds,
                    "business_understanding": {
                        "business_goal": business_context.business_goal,
                        "decision_type": business_context.decision_type,
                        "time_horizon": business_context.time_horizon,
                        "urgency": business_context.urgency,
                        "confidence": business_context.confidence,
                    },
                    "recommendation_context": recommendation_context,
                },
                "model_version": self.version_signature(),
            }
        )
        structured["strategic_insight"] = self._strategic_insight(intent=intent, tool_map=tool_map, response=structured)
        structured["decision_priority"] = self._decision_priority(tool_map=tool_map, response=structured)
        structured["confidence_interpretation"] = self._confidence_interpretation(tool_map=tool_map, response=structured)
        structured["follow_up_questions"] = self._follow_up_questions(intent=intent, response=structured, tool_map=tool_map)
        chat_fields = self._build_chat_fields(structured=structured, intent_name=intent.primary_intent, tool_map=tool_map)
        self._quality_check(chat_fields)
        structured.update(chat_fields)
        return structured

    def _response_business_health_diagnosis(
        self,
        *,
        question: str,
        assumptions: Dict[str, Any],
        tool_map: Dict[str, Dict[str, Any]],
    ) -> Dict[str, Any]:
        payload = tool_map.get("get_business_health") or {}
        risk_payload = tool_map.get("get_risk_drivers") or {}
        metrics = payload.get("metrics") or {}
        dominant_driver = str(risk_payload.get("dominant_risk_driver") or "").strip()
        driver_contributions = list(risk_payload.get("driver_contributions") or [])
        forecast_payload = tool_map.get("run_forecast") or {}
        top_driver = driver_contributions[0] if driver_contributions else {}
        driver_label = self._preferred_structural_driver_label(top_driver.get("driver_label"), dominant_driver)
        cause = str(payload.get("cause") or "").strip()
        forecast_headline_ready = self._forecast_headline_ready(forecast_payload)
        if driver_label and (
            not cause
            or "no single dominant" in cause.lower()
            or self._cause_uses_metric_like_driver(cause)
        ):
            cause = f"The leading structural pressure is {driver_label}."
        confidence = float(metrics.get("confidence_score") or 0.0)
        impact = dict(payload.get("impact") or {})
        if impact.get("downside_probability_3m") is None and forecast_headline_ready:
            impact["downside_probability_3m"] = forecast_payload.get("downside_probability_3m")
        if impact.get("expected_total_revenue_3m") is None:
            impact["expected_total_revenue_3m"] = forecast_payload.get("expected_total_revenue_3m")
        if impact.get("confidence_interval_3m") is None:
            impact["confidence_interval_3m"] = forecast_payload.get("confidence_interval_3m")
        if impact.get("forecast_headline_status") is None:
            impact["forecast_headline_status"] = forecast_payload.get("headline_status")
        return {
            "problem": payload.get("problem") or "Business health analysis is available.",
            "cause": cause or "Composite intelligence combined growth, concentration, and volatility signals.",
            "impact": impact,
            "recommended_decision": (payload.get("recommended_decision") or {}).get("primary") or "Review dominant risk drivers and run a scenario before committing to strategy.",
            "expected_outcome": {
                **(payload.get("expected_outcome") or {}),
                "top_driver": driver_label or None,
            },
            "confidence_level": self._confidence_label(confidence),
            "supporting_metrics": {
                **metrics,
                "dominant_risk_driver": dominant_driver or None,
                "driver_contributions": driver_contributions[:3],
                "forecast_mean": forecast_payload.get("forecast_mean"),
                "downside_probability_3m": forecast_payload.get("downside_probability_3m"),
                "directional_downside_probability_3m": forecast_payload.get("directional_downside_probability_3m"),
                "expected_total_revenue_3m": forecast_payload.get("expected_total_revenue_3m"),
                "headline_metrics_ready": forecast_headline_ready,
                "output_confidence_label": forecast_payload.get("output_confidence_label"),
                "calibration_warning": forecast_payload.get("calibration_warning"),
                "confidence_gate": forecast_payload.get("confidence_gate"),
                "causal_graph": risk_payload.get("causal_graph") or [],
            },
            "assumptions": assumptions,
            "llm_used": False,
        }

    def _response_risk_driver_analysis(
        self,
        *,
        question: str,
        assumptions: Dict[str, Any],
        tool_map: Dict[str, Dict[str, Any]],
    ) -> Dict[str, Any]:
        payload = tool_map.get("get_risk_drivers") or {}
        metrics = payload.get("metrics") or {}
        driver_contributions = payload.get("driver_contributions") or []
        impact = dict(payload.get("impact") or {})
        top_driver = driver_contributions[0] if driver_contributions else {}
        driver_label = self._preferred_structural_driver_label(top_driver.get("driver_label"), payload.get("dominant_risk_driver"))
        cause = str(payload.get("cause") or "").strip()
        return {
            "problem": payload.get("problem") or "Structural risk drivers have been identified.",
            "cause": cause if cause and not self._cause_uses_metric_like_driver(cause) else f"Dominant driver is {driver_label or 'unknown'}.",
            "impact": {
                **impact,
                "dominant_risk_driver": payload.get("dominant_risk_driver"),
                "driver_contributions": driver_contributions[:3],
            },
            "recommended_decision": (payload.get("recommended_decision") or {}).get("primary")
            or payload.get("recommended_decision")
            or "Prioritize the top structural driver and re-run the scenario lab before execution.",
            "expected_outcome": {
                **(payload.get("expected_outcome") or {}),
                "top_driver": driver_label or None,
                "top_driver_score": top_driver.get("contribution_score"),
            },
            "confidence_level": self._confidence_label(float(metrics.get("confidence_score") or 0.0)),
            "supporting_metrics": {
                **metrics,
                "driver_contributions": driver_contributions[:3],
                "causal_graph": payload.get("causal_graph") or [],
            },
            "assumptions": assumptions,
            "llm_used": False,
        }

    def _response_forecast_request(
        self,
        *,
        question: str,
        assumptions: Dict[str, Any],
        tool_map: Dict[str, Dict[str, Any]],
    ) -> Dict[str, Any]:
        payload = tool_map.get("run_forecast") or {}
        headline_ready = self._forecast_headline_ready(payload)
        downside = self._as_float(payload.get("downside_probability_3m")) if headline_ready else None
        directional_downside = self._as_float(
            payload.get("directional_downside_probability_3m"),
            payload.get("downside_probability_3m"),
        )
        confidence_level = self._confidence_label(float(payload.get("reliability_score") or 0.0))
        if not headline_ready and confidence_level in {"high", "medium"}:
            confidence_level = "guarded"
        return {
            "problem": "Forward revenue outlook has been generated for the next 90 days.",
            "cause": (
                "Calibrated forecasting used recent revenue history and distribution diagnostics."
                if headline_ready
                else "Forecast direction is available, but backtest coverage is insufficient for an auditable downside claim."
            ),
            "impact": {
                "expected_total_revenue_3m": payload.get("expected_total_revenue_3m"),
                "downside_probability_3m": downside,
                "confidence_interval_3m": payload.get("confidence_interval_3m"),
                "forecast_headline_status": payload.get("headline_status"),
            },
            "recommended_decision": (
                "Use the downside probability and confidence interval to pressure-test near-term execution plans."
                if headline_ready
                else "Treat this forecast as directional only and validate it with Business Health, Risk Drivers, or a scenario test before acting."
            ),
            "expected_outcome": {
                "distribution_family": payload.get("distribution_family"),
                "output_confidence_label": payload.get("output_confidence_label"),
                "headline_metrics_ready": headline_ready,
                "calibration_warning": payload.get("calibration_warning"),
            },
            "confidence_level": confidence_level,
            "supporting_metrics": {
                "forecast_mean": payload.get("forecast_mean"),
                "reliability_score": payload.get("reliability_score"),
                "sample_size": payload.get("sample_size"),
                "coverage_90": payload.get("coverage_90"),
                "coverage_95": payload.get("coverage_95"),
                "downside_probability_3m": downside,
                "directional_downside_probability_3m": directional_downside,
                "headline_metrics_ready": headline_ready,
                "output_confidence_label": payload.get("output_confidence_label"),
                "calibration_warning": payload.get("calibration_warning"),
                "confidence_gate": payload.get("confidence_gate"),
            },
            "assumptions": assumptions,
            "llm_used": False,
        }

    def _response_strategy_recommendation(
        self,
        *,
        question: str,
        assumptions: Dict[str, Any],
        tool_map: Dict[str, Dict[str, Any]],
    ) -> Dict[str, Any]:
        payload = tool_map.get("get_strategy_rankings") or {}
        risk_payload = tool_map.get("get_risk_drivers") or {}
        forecast_payload = tool_map.get("run_forecast") or {}
        health_payload = tool_map.get("get_business_health") or {}
        health_impact = health_payload.get("impact") or {}
        forecast_headline_ready = self._forecast_headline_ready(forecast_payload)
        ranked = payload.get("ranked_strategies") or []
        top = ranked[0] if ranked else {}
        impact = dict(payload.get("impact") or {})
        if impact.get("downside_probability_3m") is None and forecast_headline_ready:
            impact["downside_probability_3m"] = forecast_payload.get("downside_probability_3m")
        if impact.get("expected_total_revenue_3m") is None:
            impact["expected_total_revenue_3m"] = forecast_payload.get("expected_total_revenue_3m")
        if impact.get("top1_sku_share_percent") is None:
            impact["top1_sku_share_percent"] = health_impact.get("top1_sku_share_percent")
        if impact.get("top_customer_share_percent") is None:
            impact["top_customer_share_percent"] = health_impact.get("top_customer_share_percent")
        if impact.get("top_city_share_percent") is None:
            impact["top_city_share_percent"] = health_impact.get("top_city_share_percent")
        return {
            "problem": payload.get("problem") or "Strategy ranking is available for the requested scenario.",
            "cause": payload.get("cause")
            or risk_payload.get("cause")
            or "Deterministic scenario scoring and risk-adjusted optimization were applied.",
            "impact": impact,
            "recommended_decision": payload.get("recommended_decision") or top.get("strategy_name") or "No strategy recommendation available.",
            "expected_outcome": payload.get("expected_outcome") or {
                "probability_of_success": top.get("probability_of_success"),
                "expected_revenue_impact_pct": top.get("expected_revenue_impact_pct"),
                "risk_reduction_score": top.get("risk_reduction_score"),
            },
            "confidence_level": self._confidence_label(float((top or {}).get("confidence_score") or 0.0)),
            "supporting_metrics": {
                "ranked_strategies": ranked[:3],
                "dominant_risk_driver": risk_payload.get("dominant_risk_driver"),
                "driver_contributions": risk_payload.get("driver_contributions") or [],
                "forecast_mean": forecast_payload.get("forecast_mean"),
                "downside_probability_3m": forecast_payload.get("downside_probability_3m"),
                "directional_downside_probability_3m": forecast_payload.get("directional_downside_probability_3m"),
                "expected_total_revenue_3m": forecast_payload.get("expected_total_revenue_3m"),
                "headline_metrics_ready": forecast_headline_ready,
                "output_confidence_label": forecast_payload.get("output_confidence_label"),
                "calibration_warning": forecast_payload.get("calibration_warning"),
                "top1_sku_share_percent": health_impact.get("top1_sku_share_percent"),
                "top_customer_share_percent": health_impact.get("top_customer_share_percent"),
                "top_city_share_percent": health_impact.get("top_city_share_percent"),
                "business_health_score": ((health_payload.get("metrics") or {}).get("business_health_score")),
                "composite_intelligence_score": ((health_payload.get("metrics") or {}).get("composite_intelligence_score")),
            },
            "assumptions": assumptions,
            "llm_used": False,
        }

    def _response_executive_report_request(
        self,
        *,
        question: str,
        assumptions: Dict[str, Any],
        tool_map: Dict[str, Dict[str, Any]],
    ) -> Dict[str, Any]:
        health = self._response_business_health_diagnosis(question=question, assumptions=assumptions, tool_map=tool_map)
        forecast = tool_map.get("run_forecast") or {}
        health["expected_outcome"] = {
            **(health.get("expected_outcome") or {}),
            "forecast_mean": forecast.get("forecast_mean"),
            "downside_probability_3m": forecast.get("downside_probability_3m"),
        }
        health["supporting_metrics"] = {
            **(health.get("supporting_metrics") or {}),
            "forecast_reliability_score": forecast.get("reliability_score"),
            "forecast_distribution_family": forecast.get("distribution_family"),
        }
        return health

    def _response_decision_followup(
        self,
        *,
        question: str,
        assumptions: Dict[str, Any],
        tool_map: Dict[str, Dict[str, Any]],
    ) -> Dict[str, Any]:
        if "get_strategy_rankings" in tool_map:
            return self._response_strategy_recommendation(question=question, assumptions=assumptions, tool_map=tool_map)
        health = self._response_business_health_diagnosis(question=question, assumptions=assumptions, tool_map=tool_map)
        risk_payload = tool_map.get("get_risk_drivers") or {}
        if risk_payload.get("dominant_risk_driver"):
            health["expected_outcome"] = {
                **(health.get("expected_outcome") or {}),
                "top_driver": risk_payload.get("dominant_risk_driver"),
            }
        forecast_payload = tool_map.get("run_forecast") or {}
        if forecast_payload:
            health["supporting_metrics"] = {
                **(health.get("supporting_metrics") or {}),
                "forecast_mean": forecast_payload.get("forecast_mean"),
                "downside_probability_3m": forecast_payload.get("downside_probability_3m"),
            }
        return health

    def _response_granular_product_analysis(
        self,
        *,
        question: str,
        assumptions: Dict[str, Any],
        tool_map: Dict[str, Dict[str, Any]],
    ) -> Dict[str, Any]:
        payload = tool_map.get("get_product_analysis") or {}
        top_products = list(payload.get("top_products") or [])
        total_revenue = float(payload.get("total_revenue") or 0)
        concentration = payload.get("concentration_summary") or {}
        top1_share = float(concentration.get("top_1_product_share_percent") or 0)
        top_product = top_products[0] if top_products else {}
        top_name = str(top_product.get("product") or "Unknown")
        top_revenue = float(top_product.get("revenue") or 0)
        top_share = float(top_product.get("revenue_share_percent") or 0)

        exclude_region = str(payload.get("exclude_region") or "").strip()
        products_outside = list(payload.get("products_outside_region") or [])

        if exclude_region and products_outside:
            outside_top = products_outside[0]
            problem = (
                f"Top products outside {exclude_region} have been identified."
            )
            cause = (
                f"{outside_top.get('product')} leads revenue outside {exclude_region} "
                f"at ₹{outside_top.get('revenue', 0):,.0f}."
            )
            recommended_decision = (
                f"Expand {outside_top.get('product')} distribution into non-{exclude_region} markets "
                f"to reduce geographic concentration."
            )
        elif top_products:
            product_list = ", ".join(
                f"{p.get('product')} ({p.get('revenue_share_percent', 0):.1f}%)"
                for p in top_products[:3]
            )
            problem = (
                f"{top_name} is the top revenue driver at {top_share:.1f}% of total revenue "
                f"(₹{top_revenue:,.0f})."
            )
            cause = (
                f"Top 3 products by revenue: {product_list}. "
                f"{'High product concentration — top SKU contributes over 25% of revenue.' if top1_share >= 25 else 'Revenue is moderately distributed across products.'}"
            )
            recommended_decision = (
                f"Protect revenue from {top_name} with inventory and pricing priority. "
                f"{'Diversify by expanding the second-tier products to reduce concentration risk.' if top1_share >= 25 else 'Continue expanding the product mix to reduce top-SKU dependency.'}"
            )
        else:
            problem = "Product revenue analysis is available."
            cause = "No product data available for analysis."
            recommended_decision = "Upload sales data with product details to enable product analysis."

        return {
            "problem": problem,
            "cause": cause,
            "impact": {
                "top_product": top_name,
                "top_product_revenue": top_revenue,
                "top_product_share_pct": top_share,
                "top1_sku_share_percent": top1_share,
                "total_revenue": total_revenue,
                "exclude_region": exclude_region or None,
            },
            "recommended_decision": recommended_decision,
            "expected_outcome": {
                "top_products": top_products[:5],
                "products_outside_region": products_outside[:5] if exclude_region else None,
            },
            "confidence_level": "high" if top_products else "low",
            "supporting_metrics": {
                "top_products": top_products[:5],
                "total_revenue": total_revenue,
                "top1_sku_share_percent": top1_share,
                "hhi_index": concentration.get("hhi_index"),
            },
            "assumptions": assumptions,
            "llm_used": False,
        }

    def _response_granular_region_analysis(
        self,
        *,
        question: str,
        assumptions: Dict[str, Any],
        tool_map: Dict[str, Dict[str, Any]],
    ) -> Dict[str, Any]:
        payload = tool_map.get("get_region_analysis") or {}
        cities = list(payload.get("cities") or [])
        total_revenue = float(payload.get("total_revenue") or 0)
        geo_summary = payload.get("geographic_summary") or {}
        top_city_share = float(geo_summary.get("top_city_share_percent") or 0)
        top_city = cities[0] if cities else {}
        top_name = str(top_city.get("city") or "Unknown")
        top_revenue = float(top_city.get("revenue") or 0)
        top_share = float(top_city.get("share_percent") or 0)

        if cities:
            city_list = ", ".join(
                f"{c.get('city')} ({c.get('share_percent', 0):.1f}%)"
                for c in cities[:4]
            )
            low_penetration = [c for c in cities[1:] if float(c.get("share_percent") or 0) < 10.0]
            expand_target = low_penetration[0].get("city") if low_penetration else None
            problem = (
                f"{top_name} contributes {top_share:.1f}% of revenue (₹{top_revenue:,.0f}), "
                f"making it the dominant market."
            )
            cause = (
                f"Revenue distribution by city: {city_list}. "
                f"{'Geographic concentration is high — top city drives over 35% of revenue.' if top_city_share >= 35 else 'Revenue is spread across multiple cities.'}"
            )
            recommended_decision = (
                f"{'Reduce dependency on ' + top_name + ' by aggressively expanding in ' + (expand_target or 'secondary markets') + '.' if top_city_share >= 35 else 'Sustain growth in ' + top_name + ' while building presence in emerging cities.'}"
            )
        else:
            problem = "Regional revenue analysis is available."
            cause = "No city/region data available for analysis."
            recommended_decision = "Upload sales data with city/region details to enable regional analysis."

        return {
            "problem": problem,
            "cause": cause,
            "impact": {
                "top_city": top_name,
                "top_city_revenue": top_revenue,
                "top_city_share_pct": top_share,
                "top_city_share_percent": top_city_share,
                "total_revenue": total_revenue,
            },
            "recommended_decision": recommended_decision,
            "expected_outcome": {
                "cities": cities[:6],
            },
            "confidence_level": "high" if cities else "low",
            "supporting_metrics": {
                "cities": cities[:6],
                "total_revenue": total_revenue,
                "top_city_share_percent": top_city_share,
                "geographic_hhi_index": geo_summary.get("geographic_hhi_index"),
            },
            "assumptions": assumptions,
            "llm_used": False,
        }

    def _response_granular_customer_analysis(
        self,
        *,
        question: str,
        assumptions: Dict[str, Any],
        tool_map: Dict[str, Dict[str, Any]],
    ) -> Dict[str, Any]:
        payload = tool_map.get("get_customer_analysis") or {}
        top_customers = list(payload.get("top_customers") or [])
        total_revenue = float(payload.get("total_revenue") or 0)
        concentration = payload.get("concentration_summary") or {}
        top1_share = float(concentration.get("top_customer_share_percent") or 0)
        top_customer = top_customers[0] if top_customers else {}
        top_name = str(top_customer.get("customer") or "Unknown")
        top_revenue = float(top_customer.get("revenue") or 0)
        top_share = float(top_customer.get("revenue_share_percent") or 0)
        danger = top_share >= 35.0

        if top_customers:
            customer_list = ", ".join(
                f"{c.get('customer')} ({c.get('revenue_share_percent', 0):.1f}%)"
                for c in top_customers[:3]
            )
            problem = (
                f"{'DANGER: ' if danger else ''}{top_name} accounts for {top_share:.1f}% of revenue "
                f"(₹{top_revenue:,.0f}) — "
                f"{'this is a critical single-customer dependency.' if danger else 'a significant but manageable concentration.'}"
            )
            cause = (
                f"Top 3 customers by revenue: {customer_list}. "
                f"Customer HHI: {float(concentration.get('customer_hhi_index') or 0):.3f}. "
                f"{'Revenue is dangerously concentrated — losing this customer would be a major crisis.' if danger else 'Revenue concentration is elevated but spread across multiple customers.'}"
            )
            recommended_decision = (
                f"{'Immediately begin customer diversification — add at least 3 new enterprise accounts to reduce ' + top_name + ' below 25%.' if danger else 'Nurture the top 3 customers while actively acquiring 2-3 new accounts per quarter.'}"
            )
        else:
            problem = "Customer revenue analysis is available."
            cause = "No customer data available for analysis."
            recommended_decision = "Upload sales data with customer details to enable customer analysis."

        return {
            "problem": problem,
            "cause": cause,
            "impact": {
                "top_customer": top_name,
                "top_customer_revenue": top_revenue,
                "top_customer_share_pct": top_share,
                "top_customer_share_percent": top1_share,
                "danger_flag": danger,
                "total_revenue": total_revenue,
            },
            "recommended_decision": recommended_decision,
            "expected_outcome": {
                "top_customers": top_customers[:5],
            },
            "confidence_level": "high" if top_customers else "low",
            "supporting_metrics": {
                "top_customers": top_customers[:5],
                "total_revenue": total_revenue,
                "top_customer_share_percent": top1_share,
                "customer_hhi_index": concentration.get("customer_hhi_index"),
            },
            "assumptions": assumptions,
            "llm_used": False,
        }

    def _response_monthly_trend_analysis(
        self,
        *,
        question: str,
        assumptions: Dict[str, Any],
        tool_map: Dict[str, Dict[str, Any]],
    ) -> Dict[str, Any]:
        payload = tool_map.get("get_monthly_trend") or {}
        monthly_trend = list(payload.get("monthly_trend") or [])
        summary = dict(payload.get("summary") or {})
        best = summary.get("best_month") or {}
        worst = summary.get("worst_month") or {}
        avg = float(summary.get("average_monthly_revenue") or 0)
        direction = str(summary.get("trend_direction") or "unknown")
        total_months = int(summary.get("total_months") or 0)

        best_month_name = self._month_name(int(best.get("month") or 0), int(best.get("year") or 0))
        worst_month_name = self._month_name(int(worst.get("month") or 0), int(worst.get("year") or 0))
        best_rev = float(best.get("revenue") or 0)
        worst_rev = float(worst.get("revenue") or 0)
        best_growth = best.get("growth_rate")

        if total_months > 0:
            problem = (
                f"Revenue is {direction} over the last {total_months} months. "
                f"Best month: {best_month_name} at ₹{best_rev:,.0f}. "
                f"Worst month: {worst_month_name} at ₹{worst_rev:,.0f}."
            )
            cause = (
                f"Average monthly revenue: ₹{avg:,.0f}. "
                f"Revenue spread: ₹{worst_rev:,.0f} (low) to ₹{best_rev:,.0f} (peak), "
                f"a {((best_rev - worst_rev) / worst_rev * 100):.0f}% variation. "
                f"{'Growth momentum is positive — revenue has been climbing.' if direction == 'growing' else 'Declining trend signals structural pressure — revenue has been falling.'}"
            )
            recommended_decision = (
                f"{'Focus on replicating the conditions of ' + best_month_name + ' in lower-performing months.' if direction == 'growing' else 'Investigate the root cause of the ' + direction + ' trend — check if it is seasonal or structural.'}"
            )
        else:
            problem = "Monthly revenue trend analysis is available."
            cause = "Insufficient monthly data to compute trend."
            recommended_decision = "Upload at least 3 months of sales data to enable trend analysis."

        return {
            "problem": problem,
            "cause": cause,
            "impact": {
                "trend_direction": direction,
                "best_month": best_month_name,
                "best_month_revenue": best_rev,
                "worst_month": worst_month_name,
                "worst_month_revenue": worst_rev,
                "average_monthly_revenue": avg,
                "total_months_analyzed": total_months,
            },
            "recommended_decision": recommended_decision,
            "expected_outcome": {
                "monthly_trend": monthly_trend[-6:] if len(monthly_trend) > 6 else monthly_trend,
                "best_growth_rate": best_growth,
            },
            "confidence_level": "high" if total_months >= 3 else "guarded",
            "supporting_metrics": {
                "monthly_trend": monthly_trend,
                "trend_direction": direction,
                "best_month_revenue": best_rev,
                "worst_month_revenue": worst_rev,
                "average_monthly_revenue": avg,
            },
            "assumptions": assumptions,
            "llm_used": False,
        }

    def _response_unknown(
        self,
        *,
        question: str,
        assumptions: Dict[str, Any],
        tool_map: Dict[str, Dict[str, Any]],
    ) -> Dict[str, Any]:
        health = tool_map.get("get_business_health") or {}
        risk_payload = tool_map.get("get_risk_drivers") or {}
        metrics = health.get("metrics") or {}
        dominant_driver = str(risk_payload.get("dominant_risk_driver") or "").strip()
        driver_contributions = list(risk_payload.get("driver_contributions") or [])
        top_driver = driver_contributions[0] if driver_contributions else {}
        driver_label = self._preferred_structural_driver_label(top_driver.get("driver_label"), dominant_driver)
        health_cause = str(health.get("cause") or "").strip()
        return {
            "problem": health.get("problem") or "A baseline executive diagnosis was generated because the question was broad.",
            "cause": (
                health_cause
                if health_cause
                and "no single dominant" not in health_cause.lower()
                and not self._cause_uses_metric_like_driver(health_cause)
                else (
                    f"The strongest deterministic driver is {driver_label}."
                    if driver_label
                    else "The question was interpreted as a broad business prompt, so the copilot started with a safe diagnosis workflow."
                )
            ),
            "impact": health.get("impact") or {},
            "recommended_decision": (health.get("recommended_decision") or {}).get("primary") or "Review the baseline diagnosis, then open the next recommended module for deeper analysis.",
            "expected_outcome": {
                "baseline_modules": ["business_health", "risk_drivers"],
                "available_modules": ["business_health", "risk_drivers", "forecast", "scenario", "shock", "strategy"],
                "top_driver": driver_label or None,
            },
            "confidence_level": self._confidence_label(float(metrics.get("confidence_score") or 0.0)),
            "supporting_metrics": self._supporting_metrics(tool_map),
            "assumptions": assumptions,
            "llm_used": False,
        }

    @staticmethod
    def _supporting_metrics(tool_map: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
        metrics: Dict[str, Any] = {}
        if "get_business_health" in tool_map:
            business_health_payload = tool_map.get("get_business_health") or {}
            metrics.update(dict(business_health_payload.get("metrics") or {}))
            impact = business_health_payload.get("impact") or {}
            metrics.update({
                "top1_sku_share_percent": impact.get("top1_sku_share_percent"),
                "top_customer_share_percent": impact.get("top_customer_share_percent"),
                "top_city_share_percent": impact.get("top_city_share_percent"),
            })
        if "run_forecast" in tool_map:
            payload = tool_map.get("run_forecast") or {}
            metrics.update({
                "forecast_mean": payload.get("forecast_mean"),
                "reliability_score": payload.get("reliability_score"),
                "sample_size": payload.get("sample_size"),
                "downside_probability_3m": payload.get("downside_probability_3m"),
                "directional_downside_probability_3m": payload.get("directional_downside_probability_3m"),
                "expected_total_revenue_3m": payload.get("expected_total_revenue_3m"),
                "headline_metrics_ready": HybridAgentService._forecast_headline_ready(payload),
                "output_confidence_label": payload.get("output_confidence_label"),
                "calibration_warning": payload.get("calibration_warning"),
            })
        if "get_risk_drivers" in tool_map:
            payload = tool_map.get("get_risk_drivers") or {}
            metrics.update({
                "dominant_risk_driver": payload.get("dominant_risk_driver"),
                "driver_contributions": payload.get("driver_contributions") or [],
            })
        if "get_strategy_rankings" in tool_map:
            payload = tool_map.get("get_strategy_rankings") or {}
            metrics.update({
                "ranked_strategies": payload.get("ranked_strategies") or [],
                "recommended_decision": payload.get("recommended_decision"),
            })
        if "get_product_analysis" in tool_map:
            payload = tool_map.get("get_product_analysis") or {}
            concentration = payload.get("concentration_summary") or {}
            metrics.update({
                "top_products": payload.get("top_products") or [],
                "top1_sku_share_percent": concentration.get("top_1_product_share_percent"),
                "product_hhi_index": concentration.get("hhi_index"),
            })
        if "get_region_analysis" in tool_map:
            payload = tool_map.get("get_region_analysis") or {}
            geo_summary = payload.get("geographic_summary") or {}
            metrics.update({
                "cities": payload.get("cities") or [],
                "top_city_share_percent": geo_summary.get("top_city_share_percent"),
                "geographic_hhi_index": geo_summary.get("geographic_hhi_index"),
            })
        if "get_customer_analysis" in tool_map:
            payload = tool_map.get("get_customer_analysis") or {}
            concentration = payload.get("concentration_summary") or {}
            metrics.update({
                "top_customers": payload.get("top_customers") or [],
                "top_customer_share_percent": concentration.get("top_customer_share_percent"),
                "customer_hhi_index": concentration.get("customer_hhi_index"),
            })
        if "get_monthly_trend" in tool_map:
            payload = tool_map.get("get_monthly_trend") or {}
            summary = payload.get("summary") or {}
            metrics.update({
                "monthly_trend": payload.get("monthly_trend") or [],
                "trend_direction": summary.get("trend_direction"),
                "average_monthly_revenue": summary.get("average_monthly_revenue"),
            })
        return metrics

    def _strategic_insight(
        self,
        *,
        intent: IntentResult,
        tool_map: Dict[str, Dict[str, Any]],
        response: Dict[str, Any],
    ) -> str:
        def pretty_label(value: str) -> str:
            tokens = [token for token in str(value or "").replace("-", "_").split("_") if token]
            special = {"sku": "SKU", "rdi": "RDI", "bps": "BPS"}
            return " ".join(special.get(token.lower(), token.capitalize()) for token in tokens) if tokens else ""

        risk_payload = tool_map.get("get_risk_drivers") or {}
        forecast_payload = tool_map.get("run_forecast") or {}
        strategy_payload = tool_map.get("get_strategy_rankings") or {}
        top_driver = str(risk_payload.get("dominant_risk_driver") or "").strip()
        driver_label = pretty_label(top_driver) or top_driver
        ranked = strategy_payload.get("ranked_strategies") or []
        top_strategy = ranked[0] if ranked and isinstance(ranked[0], dict) else {}
        strategy_name = str(top_strategy.get("strategy_name") or "").strip()
        if intent.primary_intent == "strategy_recommendation" and strategy_name:
            if top_driver:
                return f"The strongest deterministic move is {strategy_name}, and it is most valuable because current exposure is concentrated in {driver_label}."
            return f"The strongest deterministic move is {strategy_name}, based on the current strategy ranking and risk-adjusted optimization outputs."
        if intent.primary_intent == "risk_driver_analysis" and top_driver:
            return f"Risk is currently concentrated in {driver_label}, so reducing that driver should deliver the clearest near-term stability gain."
        if intent.primary_intent == "forecast_request":
            if self._forecast_headline_ready(forecast_payload) and forecast_payload.get("downside_probability_3m") is not None:
                return "The near-term outlook is decision-useful, but it should be paired with risk-driver review before committing to an aggressive move."
            return "The forecast is directional only because the calibration gate has not passed, so it should be validated in Business Health or Decision Scenarios before acting."
        if intent.primary_intent == "granular_product_analysis":
            impact = response.get("impact") or {}
            top_product = str(impact.get("top_product") or "your top product")
            top_share = self._as_float(impact.get("top_product_share_pct"))
            if top_share is not None and top_share >= 25.0:
                return f"{top_product} is both your strongest asset and your biggest risk — protecting and diversifying around it is the priority decision."
            return f"Focus on expanding {top_product}'s distribution while building the second tier of products to reduce concentration risk."
        if intent.primary_intent == "granular_region_analysis":
            impact = response.get("impact") or {}
            top_city = str(impact.get("top_city") or "your top city")
            top_city_share = self._as_float(impact.get("top_city_share_percent"))
            if top_city_share is not None and top_city_share >= 35.0:
                return f"Geographic concentration in {top_city} is high — the clearest resilience move is expanding into one new city this quarter."
            return f"Revenue is spread across cities, but {top_city} anchors the business. Build secondary markets to create a buffer against local disruption."
        if intent.primary_intent == "granular_customer_analysis":
            impact = response.get("impact") or {}
            top_customer = str(impact.get("top_customer") or "your top customer")
            danger = bool(impact.get("danger_flag"))
            if danger:
                return f"Single-customer dependency on {top_customer} is an existential risk. Add 3 new enterprise accounts this quarter before this becomes a crisis."
            return f"Customer revenue is moderately healthy, but {top_customer} should be a protected account with a dedicated retention plan."
        if intent.primary_intent == "monthly_trend_analysis":
            impact = response.get("impact") or {}
            direction = str(impact.get("trend_direction") or "unknown")
            best_month = str(impact.get("best_month") or "the peak month")
            if direction == "growing":
                return f"Revenue is on a growth trajectory — the priority is sustaining the momentum from {best_month} by protecting top drivers."
            return f"Revenue decline is structural, not seasonal — identify and fix the root cause before the trend compounds."
        if top_driver:
            return f"Business performance is currently most exposed to {driver_label}, which should anchor the next executive decision."
        return (
            str(response.get("recommended_decision") or "").strip()
            or "The safest next step is to review the baseline diagnosis before committing to execution."
        )

    def _follow_up_questions(
        self,
        *,
        intent: IntentResult,
        response: Dict[str, Any],
        tool_map: Dict[str, Dict[str, Any]],
    ) -> List[str]:
        _ = tool_map
        if intent.primary_intent == "strategy_recommendation":
            return [
                "Would you like to compare the top strategies side by side?",
                "Should we prioritize growth or risk reduction first?",
                "Do you want to test the recommendation in a scenario simulation?",
            ]
        if intent.primary_intent in {"risk_driver_analysis", "business_health_diagnosis", "decision_followup"}:
            return [
                "Would you like a recovery plan simulation?",
                "Should we prioritize growth or risk reduction?",
                "Do you want to test a strategy scenario?",
            ]
        if intent.primary_intent == "forecast_request":
            return [
                "Would you like to stress test the forecast with a downside scenario?",
                "Should we compare the forecast against current risk drivers?",
                "Do you want a strategy recommendation based on this outlook?",
            ]
        if intent.primary_intent == "granular_product_analysis":
            impact = response.get("impact") or {}
            top = str(impact.get("top_product") or "the top product")
            return [
                f"What happens if {top} loses 30% of its volume?",
                "Which region sells this product the most?",
                "Should we run a shock simulation on product concentration?",
            ]
        if intent.primary_intent == "granular_region_analysis":
            impact = response.get("impact") or {}
            top = str(impact.get("top_city") or "the top city")
            return [
                f"What products sell best outside {top}?",
                "Which customers are concentrated in the top region?",
                "Should we run a scenario to test expanding into a new city?",
            ]
        if intent.primary_intent == "granular_customer_analysis":
            impact = response.get("impact") or {}
            top = str(impact.get("top_customer") or "the top customer")
            danger = bool(impact.get("danger_flag"))
            if danger:
                return [
                    f"What happens if {top} churns entirely?",
                    "Which product does this customer buy most?",
                    "How do we reduce dependency on a single customer?",
                ]
            return [
                f"What is the revenue trend for {top}?",
                "Which city does the top customer come from?",
                "Should we run a shock simulation on customer concentration?",
            ]
        if intent.primary_intent == "monthly_trend_analysis":
            impact = response.get("impact") or {}
            best = str(impact.get("best_month") or "the best month")
            direction = str(impact.get("trend_direction") or "unknown")
            return [
                f"What products drove revenue in {best}?",
                f"Is the {direction} trend linked to a specific customer or region?",
                "Should we run a 90-day forecast based on this trend?",
            ]
        return [
            "Would you like to review business health next?",
            "Should we inspect the main risk drivers?",
            "Do you want to run a scenario or shock simulation?",
        ]

    def _decision_priority(self, *, tool_map: Dict[str, Dict[str, Any]], response: Dict[str, Any]) -> str:
        impact = response.get("impact") or {}
        supporting_metrics = response.get("supporting_metrics") or {}
        downside = self._as_float(impact.get("downside_probability_3m"), supporting_metrics.get("downside_probability_3m"))
        top_sku_share = self._as_float(impact.get("top1_sku_share_percent"), supporting_metrics.get("top1_sku_share_percent"))
        top_customer_share = self._as_float(impact.get("top_customer_share_percent"), supporting_metrics.get("top_customer_share_percent"))
        business_health_score = self._as_float(supporting_metrics.get("business_health_score"))
        composite_score = self._as_float(supporting_metrics.get("composite_intelligence_score"))
        dominant_driver = str(supporting_metrics.get("dominant_risk_driver") or "").strip()

        if downside is not None and downside >= 0.35:
            return f"High — downside probability is {round(downside * 100.0, 1)}%, so near-term exposure needs immediate attention."
        if top_sku_share is not None and top_sku_share >= 25.0:
            return f"High — top SKU concentration is {round(top_sku_share, 2)}%, which threatens short-term resilience."
        if top_customer_share is not None and top_customer_share >= 35.0:
            return f"High — customer concentration is {round(top_customer_share, 2)}%, increasing execution risk."
        if business_health_score is not None and business_health_score < 60.0:
            return f"High — business health score is {round(business_health_score, 2)}, below a comfortable executive threshold."
        if composite_score is not None and composite_score < 65.0:
            return f"Medium — composite intelligence score is {round(composite_score, 2)}, so action should be prioritized but does not require crisis response."
        if dominant_driver:
            return f"Medium — {dominant_driver} is the strongest deterministic risk signal and should be addressed next."
        return "Low — no acute deterministic signal requires urgent intervention, so the next move can be planned deliberately."

    def _confidence_interpretation(self, *, tool_map: Dict[str, Dict[str, Any]], response: Dict[str, Any]) -> str:
        label = str(response.get("confidence_level") or "low").strip().lower()
        supporting_metrics = response.get("supporting_metrics") or {}
        reliability = self._as_float(supporting_metrics.get("reliability_score"))
        confidence_score = self._as_float(supporting_metrics.get("confidence_score"))
        sample_size = self._as_float(supporting_metrics.get("sample_size"))

        if label == "queued":
            return "Confidence will be finalized after the deterministic async workflow returns its computed result."
        if label == "blocked":
            return "This response reflects a guardrail decision rather than business confidence."
        if label == "high":
            if reliability is not None:
                return f"High confidence because the deterministic engines produced a stable signal with reliability {round(reliability, 2)}."
            if confidence_score is not None:
                return f"High confidence because the core intelligence signal scored {round(confidence_score, 2)} across the current evidence set."
            return "High confidence because the deterministic signals align across the current evidence."
        if label == "medium":
            if sample_size is not None:
                return f"Medium confidence because the signal is useful, but it should still be pressure-tested against {int(sample_size)} calibration samples."
            return "Medium confidence because the signal is directionally useful but should be validated before major execution changes."
        if supporting_metrics.get("headline_metrics_ready") is False:
            return "Guarded confidence because the forecast has not passed its backtest gate and should be treated as directional only."
        return "Guarded confidence because the deterministic evidence is limited or weak for a stronger executive conclusion."

    @staticmethod
    def _as_float(*values: Any) -> float | None:
        for value in values:
            try:
                if value is None or isinstance(value, bool):
                    continue
                return float(value)
            except (TypeError, ValueError):
                continue
        return None

    @staticmethod
    def _forecast_headline_ready(payload: Dict[str, Any]) -> bool:
        if not isinstance(payload, dict):
            return False
        if payload.get("headline_metrics_ready") is not None:
            return bool(payload.get("headline_metrics_ready"))
        confidence_gate = payload.get("confidence_gate") or {}
        if isinstance(confidence_gate, dict):
            return bool(confidence_gate.get("passed"))
        return False

    @staticmethod
    def _tool_trace(tool_results: List[ToolExecutionResult]) -> List[Dict[str, Any]]:
        trace: List[Dict[str, Any]] = []
        for item in tool_results:
            payload = item.data or {}
            trace.append(
                {
                    "tool": item.tool,
                    "status": item.status,
                    "summary": item.summary,
                    "duration_ms": item.duration_ms,
                    "async": bool(isinstance(payload, dict) and payload.get("async")),
                    "job_id": payload.get("job_id") if isinstance(payload, dict) else None,
                }
            )
        return trace

    @staticmethod
    def _tool_result_to_dict(item: ToolExecutionResult) -> Dict[str, Any]:
        return {
            "tool": item.tool,
            "status": item.status,
            "summary": item.summary,
            "data": item.data,
            "error": item.error,
            "duration_ms": item.duration_ms,
        }

    @staticmethod
    def _month_name(month: int, year: int) -> str:
        months = ["", "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
        if 1 <= month <= 12:
            return f"{months[month]} {year}" if year else months[month]
        return "Unknown"

    @staticmethod
    def _lakhs(amount: float) -> str:
        if amount >= 1_00_00_000:
            return f"₹{amount / 1_00_00_000:.1f}Cr"
        if amount >= 1_00_000:
            return f"₹{amount / 1_00_000:.1f}L"
        return f"₹{amount:,.0f}"

    @staticmethod
    def _pct(value: float) -> str:
        return f"{value:.1f}%"

    @staticmethod
    def _arrow(rate: float | None) -> str:
        if rate is None:
            return "→"
        return "↑" if rate > 0 else ("↓" if rate < 0 else "→")

    @staticmethod
    def _warning(pct: float, threshold: float = 15.0) -> str:
        if pct >= 35.0:
            return "\U0001f534 "
        if pct >= threshold:
            return "⚠️ "
        return ""

    @staticmethod
    def _month_short(month_num: int) -> str:
        months = ["", "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
        return months[month_num] if 1 <= month_num <= 12 else "?"

    @staticmethod
    def _fallback_response_chat(reason: str = "") -> Dict[str, Any]:
        return {
            "message": reason or "No data available for analysis.",
            "data_table": None,
            "action": "Upload sales data to enable this analysis.",
            "chat_meta": {"source": "fallback"},
        }

    def _build_product_response(self, data: Dict[str, Any]) -> Dict[str, Any]:
        top_products = list(data.get("top_products") or [])
        concentration = data.get("concentration_summary") or {}
        top1_share = float(concentration.get("top_1_product_share_percent") or 0)
        exclude_region = str(data.get("exclude_region") or "").strip()
        products_outside = list(data.get("products_outside_region") or [])
        source = products_outside if (exclude_region and products_outside) else top_products
        if not source:
            return self._fallback_response_chat("No product data available.")
        top = source[0]
        top_rev = float(top.get("revenue") or 0)
        top_share = float(top.get("revenue_share_percent") or 0)
        share_signal = top1_share or top_share
        warn = self._warning(share_signal, threshold=25.0)
        prefix = f"outside {exclude_region} " if exclude_region else ""
        message = (
            f"{warn}**{top.get('product')}** is the top seller {prefix}at "
            f"{self._lakhs(top_rev)} ({self._pct(top_share)} of revenue)."
        )
        table_rows = [
            {
                "Product": str(p.get("product") or ""),
                "Revenue": self._lakhs(float(p.get("revenue") or 0)),
                "Share": self._pct(float(p.get("revenue_share_percent") or 0)),
            }
            for p in source[:5]
        ]
        action = (
            f"Protect **{top.get('product')}** inventory while diversifying the second tier to reduce concentration risk."
            if share_signal >= 25
            else f"Expand **{top.get('product')}** distribution while building out the product mix."
        )
        return {
            "message": message,
            "data_table": {"columns": ["Product", "Revenue", "Share"], "rows": table_rows},
            "action": action,
            "chat_meta": {"source": "KPIEngine.top_products"},
        }

    def _build_region_response(self, data: Dict[str, Any]) -> Dict[str, Any]:
        cities = list(data.get("cities") or [])
        geo_summary = data.get("geographic_summary") or {}
        top_city_share = float(geo_summary.get("top_city_share_percent") or 0)
        if not cities:
            return self._fallback_response_chat("No city/region data available.")
        top = cities[0]
        top_rev = float(top.get("revenue") or 0)
        top_share = float(top.get("share_percent") or 0)
        share_signal = top_city_share or top_share
        warn = self._warning(share_signal, threshold=35.0)
        message = (
            f"{warn}**{top.get('city')}** leads at "
            f"{self._lakhs(top_rev)} ({self._pct(top_share)} of revenue)."
        )
        table_rows = [
            {
                "City": str(c.get("city") or ""),
                "Revenue": self._lakhs(float(c.get("revenue") or 0)),
                "Share": self._pct(float(c.get("share_percent") or 0)),
            }
            for c in cities[:6]
        ]
        low_pen = [c for c in cities[1:] if float(c.get("share_percent") or 0) < 10.0]
        expand_target = low_pen[0].get("city") if low_pen else "secondary cities"
        action = (
            f"Expand into **{expand_target}** to reduce geographic dependency on **{top.get('city')}**."
            if share_signal >= 35
            else f"Build on **{top.get('city')}** momentum while seeding growth in other cities."
        )
        return {
            "message": message,
            "data_table": {"columns": ["City", "Revenue", "Share"], "rows": table_rows},
            "action": action,
            "chat_meta": {"source": "KPIEngine.revenue_by_city"},
        }

    def _build_customer_response(self, data: Dict[str, Any]) -> Dict[str, Any]:
        top_customers = list(data.get("top_customers") or [])
        concentration = data.get("concentration_summary") or {}
        top1_share = float(concentration.get("top_customer_share_percent") or 0)
        if not top_customers:
            return self._fallback_response_chat("No customer data available.")
        top = top_customers[0]
        top_rev = float(top.get("revenue") or 0)
        top_share = float(top.get("revenue_share_percent") or 0)
        share_signal = top1_share or top_share
        warn = self._warning(share_signal, threshold=25.0)
        message = (
            f"{warn}**{top.get('customer')}** is the top customer at "
            f"{self._lakhs(top_rev)} ({self._pct(top_share)} of revenue)."
        )
        table_rows = [
            {
                "Customer": str(c.get("customer") or ""),
                "Revenue": self._lakhs(float(c.get("revenue") or 0)),
                "Share": self._pct(float(c.get("revenue_share_percent") or 0)),
            }
            for c in top_customers[:5]
        ]
        danger = share_signal >= 35.0
        action = (
            f"Urgently diversify — add 3+ new enterprise accounts to reduce **{top.get('customer')}** below 25%."
            if danger
            else f"Protect **{top.get('customer')}** with a dedicated retention plan while adding 2–3 new accounts per quarter."
        )
        return {
            "message": message,
            "data_table": {"columns": ["Customer", "Revenue", "Share"], "rows": table_rows},
            "action": action,
            "chat_meta": {"source": "KPIEngine.customer_concentration"},
        }

    def _build_monthly_response(self, data: Dict[str, Any]) -> Dict[str, Any]:
        monthly_trend = list(data.get("monthly_trend") or [])
        summary = data.get("summary") or {}
        direction = str(summary.get("trend_direction") or "unknown")
        best = summary.get("best_month") or {}
        avg = float(summary.get("average_monthly_revenue") or 0)
        total_months = int(summary.get("total_months") or 0)
        if total_months == 0:
            return self._fallback_response_chat("Insufficient monthly data for trend analysis.")
        best_rev = float(best.get("revenue") or 0)
        best_name = self._month_name(int(best.get("month") or 0), int(best.get("year") or 0))
        arrow = "↑" if direction == "growing" else "↓"
        message = (
            f"{arrow} Revenue is **{direction}** over {total_months} months. "
            f"Peak: **{best_name}** at {self._lakhs(best_rev)}. "
            f"Monthly avg: {self._lakhs(avg)}."
        )
        display = monthly_trend[-6:] if len(monthly_trend) > 6 else monthly_trend
        table_rows = []
        for m in display:
            if m.get("revenue") is None or m.get("partial_period"):
                continue
            growth = m.get("growth_rate")
            vs_prev = (
                f"{self._arrow(growth)}{self._pct(abs(float(growth or 0)))}"
                if growth is not None
                else "—"
            )
            table_rows.append({
                "Month": self._month_name(int(m.get("month") or 0), int(m.get("year") or 0)),
                "Revenue": self._lakhs(float(m.get("revenue") or 0)),
                "vs. Prev": vs_prev,
            })
        action = (
            f"Replicate **{best_name}** conditions in slower months to sustain growth momentum."
            if direction == "growing"
            else "Investigate the declining trend — determine if it is seasonal or structural before acting."
        )
        return {
            "message": message,
            "data_table": {"columns": ["Month", "Revenue", "vs. Prev"], "rows": table_rows},
            "action": action,
            "chat_meta": {"source": "KPIEngine.monthly_trend"},
        }

    def _build_chat_fields(
        self,
        *,
        structured: Dict[str, Any],
        intent_name: str,
        tool_map: Dict[str, Any],
    ) -> Dict[str, Any]:
        if intent_name == "granular_product_analysis":
            fields = self._build_product_response(tool_map.get("get_product_analysis") or {})
        elif intent_name == "granular_region_analysis":
            fields = self._build_region_response(tool_map.get("get_region_analysis") or {})
        elif intent_name == "granular_customer_analysis":
            fields = self._build_customer_response(tool_map.get("get_customer_analysis") or {})
        elif intent_name == "monthly_trend_analysis":
            fields = self._build_monthly_response(tool_map.get("get_monthly_trend") or {})
        else:
            problem = str(structured.get("problem") or "").strip()
            rec = structured.get("recommended_decision") or ""
            if isinstance(rec, dict):
                rec = str(rec.get("primary") or "")
            fields = {
                "message": problem or None,
                "data_table": None,
                "action": str(rec).strip() or None,
                "chat_meta": {"source": "deterministic_fallback"},
            }
        follow_up_list = structured.get("follow_up_questions") or []
        fields["follow_up"] = follow_up_list[0] if follow_up_list else None
        return fields

    @staticmethod
    def _quality_check(chat_fields: Dict[str, Any]) -> None:
        table = chat_fields.get("data_table")
        if isinstance(table, dict) and not (table.get("rows") or []):
            chat_fields["data_table"] = None
        message = str(chat_fields.get("message") or "").strip()
        if not message:
            chat_fields["message"] = None
        elif len(message) > 600:
            chat_fields["message"] = message[:597] + "..."

    @staticmethod
    def _confidence_label(score: float) -> str:
        if score >= 0.8:
            return "high"
        if score >= 0.55:
            return "medium"
        if score > 0.0:
            return "guarded"
        return "low"

    @staticmethod
    def _format_blocked_response(reasons: List[str]) -> str:
        reason_text = "; ".join(reasons[:2]) if reasons else "unsafe prompt pattern"
        return (
            "I cannot process that request because it triggered safety controls "
            f"({reason_text}). Ask for a business analytics question instead."
        )

    @staticmethod
    def _format_structured_answer(payload: Dict[str, Any]) -> str:
        parts = [
            f"Problem\n{payload.get('problem') or 'No problem statement available.'}",
            f"Cause\n{payload.get('cause') or 'No cause explanation available.'}",
            f"Impact\n{HybridAgentService._render_value(payload.get('impact'))}",
            f"Strategic Insight\n{payload.get('strategic_insight') or 'No strategic insight available.'}",
            f"Decision Priority\n{payload.get('decision_priority') or 'No decision priority available.'}",
            f"Recommended Decision\n{payload.get('recommended_decision') or 'No decision recommendation available.'}",
            f"Expected Outcome\n{HybridAgentService._render_value(payload.get('expected_outcome'))}",
            f"Confidence Interpretation\n{payload.get('confidence_interpretation') or 'No confidence interpretation available.'}",
        ]
        follow_ups = payload.get("follow_up_questions") or []
        if follow_ups:
            parts.append(f"Follow-Up Questions\n{HybridAgentService._render_value(follow_ups)}")
        return "\n\n".join(parts)

    @staticmethod
    def _render_value(value: Any) -> str:
        if value in (None, "", [], {}):
            return "No structured detail available."
        if isinstance(value, dict):
            lines: List[str] = []
            for key, item in value.items():
                rendered = HybridAgentService._render_value(item)
                if rendered == "No structured detail available.":
                    continue
                label = str(key).replace("_", " ").strip().title()
                if "\n" in rendered:
                    lines.append(f"{label}\n{rendered}")
                else:
                    lines.append(f"{label}: {rendered}")
            return "\n".join(lines) if lines else "No structured detail available."
        if isinstance(value, list):
            lines = [HybridAgentService._render_value(item) for item in value]
            filtered = [line for line in lines if line and line != "No structured detail available."]
            if not filtered:
                return "No structured detail available."
            return "\n".join(f"- {line}" for line in filtered)
        return str(value)

    @staticmethod
    def version_signature() -> Dict[str, str]:
        return {
            "agent": HybridAgentService.AGENT_VERSION,
            "planner": PlannerService.VERSION,
            "tool_registry": ToolRegistry.VERSION,
            "intent_classifier": IntentClassifier.VERSION,
            "business_interpreter": BusinessInterpreter.VERSION,
        }

    @staticmethod
    def _elapsed_ms(started_at: float) -> float:
        return round((time.perf_counter() - started_at) * 1000.0, 3)

    def _must_run_async(self, *, plan: ExecutionPlan, estimated_seconds: float) -> bool:
        if plan.requires_async:
            return True
        return estimated_seconds > self.max_execution_time_seconds

    def _load_memory_history(
        self,
        *,
        company_id: int,
        user_id: int | None,
        conversation_id: str,
    ) -> List[Dict[str, str]]:
        if self.memory_repo is None or user_id is None:
            return []
        messages = self.memory_repo.get_messages(
            company_id=company_id,
            user_id=user_id,
            conversation_id=conversation_id,
            limit=20,
        )
        return self.memory_repo.to_chat_history(messages, max_turns=10)

    def _persist_trace(
        self,
        *,
        company_id: int,
        user_id: int | None,
        conversation_id: str,
        trace_id: str,
        question: str,
        intent_name: str,
        human_context: HumanContextAssessment,
        llm_used: bool,
        mode: str,
        plan: Dict[str, Any],
        tool_trace: List[Dict[str, Any]],
        response_signature: Dict[str, Any],
        result_summary: Dict[str, Any],
    ) -> None:
        if self.trace_repo is None:
            return
        try:
            self.trace_repo.append_trace(
                company_id=company_id,
                user_id=user_id,
                conversation_id=conversation_id,
                trace_id=trace_id,
                question_text=question,
                detected_intent=intent_name,
                context_type=human_context.context_type,
                context_severity=human_context.severity,
                llm_used=llm_used,
                fallback_mode=mode,
                plan=plan,
                tool_trace=tool_trace,
                response_signature=response_signature,
                result_summary=result_summary,
            )
            if self.db is not None:
                self.db.commit()
            ConversationContextService.invalidate(
                company_id=company_id,
                user_id=user_id,
                conversation_id=conversation_id,
            )
        except Exception:  # noqa: BLE001
            if self.db is not None:
                self.db.rollback()
            return

    def _append_memory(
        self,
        *,
        company_id: int,
        user_id: int | None,
        conversation_id: str,
        role: str,
        content: str,
        intent_name: str | None,
        metadata: Optional[Dict[str, Any]],
    ) -> None:
        if self.memory_repo is None or user_id is None:
            return
        try:
            self.memory_repo.append_message(
                company_id=company_id,
                user_id=user_id,
                conversation_id=conversation_id,
                role=role,
                content=content,
                intent_name=intent_name,
                metadata=metadata,
            )
            if self.db is not None:
                self.db.commit()
        except Exception:  # noqa: BLE001
            if self.db is not None:
                self.db.rollback()
            return
