from __future__ import annotations

from types import SimpleNamespace

from app.services import monitoring_service as monitoring_module
from app.services.assistant.assistant_metrics_service import AssistantMetricsService
from app.services.assistant.ask_resilytics_service import AskResilyticsService
from app.services.assistant.assistant_service import AssistantService
from app.services.assistant.context_detector import HumanContextDetector
from app.services.assistant.conversation_context_service import ConversationContextService
from app.services.assistant.contracts import ExecutionPlan, LLMGenerationResult, PlanStep, ToolExecutionResult
from app.services.assistant.hybrid_agent_service import HybridAgentService
from app.services.assistant.intent_classifier import IntentClassifier
from app.services.assistant.llm_adapter import LLMAdapter
from app.services.assistant.plan_validator import PlanValidator
from app.services.assistant.planner_service import PlannerService
from app.services.assistant.policy_engine import PolicyEngine
from app.services.assistant.recommendation_context_resolver import RecommendationContextResolver
from app.services.assistant.result_validator import ResultValidator
from app.services.assistant.tool_rate_limiter import AssistantToolRateLimiter, ToolRateLimitExceeded
from app.services.assistant.tool_registry import ToolRegistry
from app.services.monitoring_service import MonitoringService
from app.services.platform.redis_cache_service import RedisCacheService


class StubLLMAdapter(LLMAdapter):
    def __init__(self, *, used: bool = False, text: str = "", error: str | None = "LLM not configured.") -> None:
        self._used = used
        self._text = text
        self._error = error

    @property
    def enabled(self) -> bool:
        return self._used

    @property
    def provider(self) -> str:
        return "stub"

    @property
    def model(self) -> str | None:
        return "stub-model"

    def classify_intent(self, *, question: str, allowed_intents, context=None):  # noqa: ANN001
        _ = question, allowed_intents, context
        return None

    def interpret_business_question(self, *, question: str, context=None):  # noqa: ANN001
        _ = question, context
        return None

    def narrate_response(self, *, question: str, response_style: str, structured_payload, history=None):  # noqa: ANN001
        _ = question, response_style, structured_payload, history
        return LLMGenerationResult(
            used=self._used,
            provider=self.provider,
            model=self.model,
            text=self._text,
            error=self._error,
        )


class StubToolRouter:
    def __init__(self, results):
        self.results = results
        self.calls = []

    def execute(self, **kwargs):
        self.calls.append(kwargs)
        return list(self.results)


class FailingLLMClient:
    def __init__(self) -> None:
        self.enabled = True
        self.provider = "gemini"
        self.model = "test-model"

    def generate(self, **_kwargs):
        return LLMGenerationResult(
            used=False,
            provider=self.provider,
            model=self.model,
            text="",
            error="provider_down",
        )


class QuotaFailingLLMClient:
    def __init__(self) -> None:
        self.enabled = True
        self.provider = "gemini"
        self.model = "test-model"

    def generate(self, **_kwargs):
        return LLMGenerationResult(
            used=False,
            provider=self.provider,
            model=self.model,
            text="",
            error="LLM HTTP 429 (insufficient_quota): You exceeded your current quota.",
        )


def _hybrid_service(tool_results, *, llm_used: bool = False, llm_text: str = ""):
    llm = StubLLMAdapter(used=llm_used, text=llm_text, error=None if llm_used else "disabled")
    return HybridAgentService(
        db=None,
        llm_adapter=llm,
        intent_classifier=IntentClassifier(llm),
        planner=PlannerService(),
        plan_validator=PlanValidator(),
        tool_router=StubToolRouter(tool_results),
        result_validator=ResultValidator(),
    )


def test_intent_classifier_routes_shock_query():
    classifier = IntentClassifier(StubLLMAdapter())
    result = classifier.classify("What happens if revenue drops 20%?")
    assert result.name == "shock_simulation"
    assert result.entities["percentage"] == 20.0


def test_intent_classifier_routes_operational_risk_query():
    classifier = IntentClassifier(StubLLMAdapter())
    result = classifier.classify("Which drivers are increasing our operational risk?")

    assert result.name == "risk_driver_analysis"


def test_intent_classifier_routes_growth_outlook_strategy_query():
    classifier = IntentClassifier(StubLLMAdapter())
    result = classifier.classify("What strategic decision would improve our growth outlook?")

    assert result.name == "strategy_recommendation"


def test_intent_classifier_routes_broad_decision_query_without_unknown():
    classifier = IntentClassifier(StubLLMAdapter())
    result = classifier.classify("What should we do now?")

    assert result.name == "strategy_recommendation"
    assert "forecast_request" in result.secondary_intents
    assert result.business_goal in {"growth", "stability", "diagnosis", "risk_reduction"}


def test_intent_classifier_routes_broad_next_step_query_without_unknown():
    classifier = IntentClassifier(StubLLMAdapter())
    result = classifier.classify("What can I do next?")

    assert result.name == "strategy_recommendation"


def test_intent_classifier_uses_context_for_short_follow_up():
    class FollowupLLMAdapter(StubLLMAdapter):
        def classify_intent(self, *, question: str, allowed_intents, context=None):  # noqa: ANN001
            _ = allowed_intents
            if question == "I like a recovery plan simulation?" and context and context.get("last_recommendation"):
                return "scenario_simulation"
            return None

    classifier = IntentClassifier(FollowupLLMAdapter())
    result = classifier.classify(
        "I like a recovery plan simulation?",
        context={
            "previous_topics": ["risk_driver_analysis"],
            "last_recommendation": "Would you like a recovery plan simulation?",
        },
    )

    assert result.name == "scenario_simulation"
    assert result.llm_used is True


def test_intent_classifier_marks_compare_strategy_followup_mode():
    classifier = IntentClassifier(StubLLMAdapter())
    result = classifier.classify(
        "I'd like to compare the top strategies side by side.",
        context={
            "last_recommendation": "Mitigation: SKU Diversification Program",
            "recommendation_context": {
                "active_recommendation": "Mitigation: SKU Diversification Program",
            },
        },
    )

    assert result.name == "strategy_recommendation"
    assert result.entities["follow_up_mode"] == "compare_strategies"
    assert result.entities["active_recommendation"] == "Mitigation: SKU Diversification Program"


def test_intent_classifier_marks_prioritize_followup_mode():
    classifier = IntentClassifier(StubLLMAdapter())
    result = classifier.classify(
        "Should we prioritize growth or risk reduction first?",
        context={
            "last_recommendation": "Mitigation: SKU Diversification Program",
            "recommendation_context": {
                "active_recommendation": "Mitigation: SKU Diversification Program",
            },
        },
    )

    assert result.name == "strategy_recommendation"
    assert result.entities["follow_up_mode"] == "prioritize_objective"


def test_intent_classifier_marks_simulate_recommendation_followup_mode():
    classifier = IntentClassifier(StubLLMAdapter())
    result = classifier.classify(
        "I want to test the recommendation in a scenario simulation.",
        context={
            "last_recommendation": "Mitigation: SKU Diversification Program",
            "recommendation_context": {
                "active_recommendation": "Mitigation: SKU Diversification Program",
            },
        },
    )

    assert result.name == "scenario_simulation"
    assert result.entities["follow_up_mode"] == "simulate_recommendation"
    assert result.entities["active_recommendation"] == "Mitigation: SKU Diversification Program"


def test_intent_classifier_marks_artifact_creation_followup_mode():
    classifier = IntentClassifier(StubLLMAdapter())
    result = classifier.classify(
        "Can you create a graph for me?",
        context={
            "previous_topics": ["risk_driver_analysis"],
            "last_recommendation": "Prioritize SKU Dependency Risk.",
            "recommendation_context": {
                "active_recommendation": "Prioritize SKU Dependency Risk.",
                "active_intent": "risk_driver_analysis",
            },
        },
    )

    assert result.name == "risk_driver_analysis"
    assert result.entities["follow_up_mode"] == "artifact_creation"


def test_intent_classifier_marks_manager_report_as_artifact_followup():
    classifier = IntentClassifier(StubLLMAdapter())
    result = classifier.classify(
        "Create report for my manager",
        context={
            "previous_topics": ["forecast_request"],
            "active_intent": "forecast_request",
            "recommendation_context": {
                "active_intent": "forecast_request",
            },
        },
    )

    assert result.name == "forecast_request"
    assert result.entities["follow_up_mode"] == "artifact_creation"


def test_intent_classifier_marks_next_step_followup_mode():
    classifier = IntentClassifier(StubLLMAdapter())
    result = classifier.classify(
        "What is my next step?",
        context={
            "last_recommendation": "Mitigation: Portfolio Diversification",
            "recommendation_context": {
                "active_recommendation": "Mitigation: Portfolio Diversification",
            },
        },
    )

    assert result.name == "strategy_recommendation"
    assert result.entities["follow_up_mode"] == "next_step_recommendation"


def test_recommendation_context_resolver_detects_named_strategy_question():
    resolver = RecommendationContextResolver()

    context = resolver.resolve(
        question="How to solve Concentration Risk Reduction Program?",
        context={
            "active_result_snapshot": {
                "recommended_decision": "Concentration Risk Reduction Program",
                "supporting_metrics": {
                    "ranked_strategies": [
                        {"strategy_name": "Concentration Risk Reduction Program"},
                        {"strategy_name": "Operational Volatility Compression"},
                    ]
                },
            }
        },
    )

    assert context["active_follow_up_mode"] == "explain_strategy_option"
    assert context["active_recommendation"] == "Concentration Risk Reduction Program"


def test_recommendation_context_resolver_named_strategy_question_overrides_stale_followup_mode():
    resolver = RecommendationContextResolver()

    context = resolver.resolve(
        question="How do we execute Concentration Risk Reduction Program?",
        context={
            "active_recommendation": "Portfolio Rationalization",
            "active_intent": "strategy_recommendation",
            "active_result_snapshot": {
                "recommended_decision": "Portfolio Rationalization",
                "supporting_metrics": {
                    "ranked_strategies": [
                        {"strategy_name": "Portfolio Rationalization"},
                        {"strategy_name": "Concentration Risk Reduction Program"},
                    ]
                },
            },
        },
    )

    assert context["active_follow_up_mode"] == "explain_strategy_option"
    assert context["active_recommendation"] == "Concentration Risk Reduction Program"


def test_intent_classifier_routes_named_strategy_question_to_strategy_explainer():
    classifier = IntentClassifier(StubLLMAdapter())
    result = classifier.classify(
        "How to solve Concentration Risk Reduction Program?",
        context={
            "recommendation_context": {
                "active_follow_up_mode": "explain_strategy_option",
                "active_recommendation": "Concentration Risk Reduction Program",
            }
        },
    )

    assert result.name == "strategy_recommendation"
    assert result.entities["follow_up_mode"] == "explain_strategy_option"
    assert result.entities["active_recommendation"] == "Concentration Risk Reduction Program"


def test_intent_classifier_forecast_trust_question_ignores_stale_followup_mode():
    classifier = IntentClassifier(StubLLMAdapter())
    result = classifier.classify(
        "Should we trust this forecast enough to act? Why or why not?",
        context={
            "recommendation_context": {
                "active_follow_up_mode": "next_step_recommendation",
                "active_recommendation": "Portfolio Rationalization",
            }
        },
    )

    assert result.name == "forecast_request"
    assert result.entities["forecast_judgment"] == "trust_to_act"
    assert "follow_up_mode" not in result.entities


def test_intent_classifier_ceo_paragraph_question_is_not_forced_into_artifact_mode():
    classifier = IntentClassifier(StubLLMAdapter())
    result = classifier.classify(
        "What would you tell the CEO in one paragraph?",
        context={
            "recommendation_context": {
                "active_follow_up_mode": "artifact_creation",
                "active_recommendation": "Portfolio Rationalization",
            }
        },
    )

    assert "follow_up_mode" not in result.entities


def test_intent_classifier_routes_near_term_revenue_risk_query():
    classifier = IntentClassifier(StubLLMAdapter())
    result = classifier.classify("What is the biggest risk to our revenue next quarter?")

    assert result.name == "business_health_diagnosis"
    assert "risk_driver_analysis" in result.secondary_intents
    assert "forecast_request" in result.secondary_intents


def test_planner_uses_deterministic_plan_template():
    classifier = IntentClassifier(StubLLMAdapter())
    intent = classifier.classify("What happens if revenue drops 20%?")
    plan = PlannerService().build_plan(intent=intent)
    assert [step.tool for step in plan.steps] == ["get_risk_drivers", "run_shock_simulation"]
    assert plan.requires_async is True


def test_dynamic_planner_builds_broad_strategy_plan():
    classifier = IntentClassifier(StubLLMAdapter())
    intent = classifier.classify("What should we do now?")
    plan = PlannerService().build_plan(intent=intent, question="What should we do now?")

    assert [step.tool for step in plan.steps] == [
        "get_business_health",
        "get_risk_drivers",
        "run_forecast",
        "get_strategy_rankings",
    ]
    assert plan.planning_mode == "deterministic"


def test_planner_expands_strategy_validation_followup_plan():
    classifier = IntentClassifier(StubLLMAdapter())
    intent = classifier.classify(
        "I want to test the recommendation in a scenario simulation.",
        context={
            "last_recommendation": "Mitigation: SKU Diversification Program",
            "recommendation_context": {
                "active_recommendation": "Mitigation: SKU Diversification Program",
            },
        },
    )
    plan = PlannerService().build_plan(intent=intent, question="I want to test the recommendation in a scenario simulation.")

    assert [step.tool for step in plan.steps] == [
        "get_business_health",
        "get_risk_drivers",
        "get_strategy_rankings",
        "run_scenario_simulation",
    ]


def test_planner_keeps_artifact_creation_on_existing_analysis_plan():
    classifier = IntentClassifier(StubLLMAdapter())
    intent = classifier.classify(
        "Create a graph for me.",
        context={
            "previous_topics": ["risk_driver_analysis"],
            "recommendation_context": {
                "active_intent": "risk_driver_analysis",
            },
        },
    )
    plan = PlannerService().build_plan(intent=intent, question="Create a graph for me.")

    assert [step.tool for step in plan.steps] == ["get_risk_drivers", "get_customer_analysis"]
    assert plan.requires_async is False


def test_planner_uses_strategy_plan_for_next_step_followup():
    classifier = IntentClassifier(StubLLMAdapter())
    intent = classifier.classify(
        "What is my next step?",
        context={
            "last_recommendation": "Mitigation: Portfolio Diversification",
            "recommendation_context": {
                "active_recommendation": "Mitigation: Portfolio Diversification",
            },
        },
    )
    plan = PlannerService().build_plan(intent=intent, question="What is my next step?")

    assert [step.tool for step in plan.steps] == [
        "get_business_health",
        "get_risk_drivers",
        "run_forecast",
        "get_strategy_rankings",
    ]


def test_planner_adds_forecast_for_near_term_risk_diagnosis():
    classifier = IntentClassifier(StubLLMAdapter())
    intent = classifier.classify("What is the biggest risk to our revenue next quarter?")
    plan = PlannerService().build_plan(intent=intent, question="What is the biggest risk to our revenue next quarter?")

    assert [step.tool for step in plan.steps] == [
        "get_business_health",
        "get_risk_drivers",
        "run_forecast",
    ]


def test_plan_validator_rejects_repeated_tools():
    plan = ExecutionPlan(
        intent_name="shock_simulation",
        steps=[PlanStep("run_shock_simulation", async_allowed=True), PlanStep("run_shock_simulation", async_allowed=True)],
    )
    validator = PlanValidator()
    try:
        validator.validate(plan=plan, known_tools={"run_shock_simulation"})
    except ValueError as exc:
        assert "repeats tool" in str(exc) or "multiple async tools" in str(exc)
    else:
        raise AssertionError("PlanValidator should reject invalid repeated async tools.")


def test_hybrid_agent_returns_structured_deterministic_fallback():
    results = [
        ToolExecutionResult(
            tool="get_business_health",
            status="ok",
            summary="Business health computed.",
            data={
                "problem": "Composite intelligence score is below executive target.",
                "cause": "High top-SKU concentration; Elevated operational volatility",
                "impact": {"downside_probability_3m": 0.42},
                "recommended_decision": {"primary": "Diversify product mix."},
                "expected_outcome": {"projected_downside_reduction_pct": 18.0},
                "metrics": {
                    "business_health_score": 64.0,
                    "composite_intelligence_score": 68.5,
                    "confidence_score": 0.81,
                },
            },
        ),
        ToolExecutionResult(
            tool="get_risk_drivers",
            status="ok",
            summary="Risk drivers loaded.",
            data={
                "dominant_risk_driver": "sku_dependency_risk",
                "driver_contributions": [{"driver_label": "SKU Dependency Risk", "contribution_score": 72.0}],
                "metrics": {"confidence_score": 0.81},
            },
        ),
    ]
    service = _hybrid_service(results)

    response = service.respond(
        company_id=1,
        user_id=2,
        user_role="admin",
        question="How is business health doing?",
        assumptions={},
    )

    assert response["llm_used"] is False
    assert response["mode"] == "deterministic_fallback"
    assert response["problem"] == "Composite intelligence score is below executive target."
    assert response["recommended_decision"] == "Diversify product mix."
    assert response["confidence_level"] == "high"
    assert response["strategic_insight"]
    assert len(response["tool_trace"]) == 2
    assert "Problem" in response["answer"]
    assert response["response_signature"]["agent"] == "hybrid_agent_v2"
    assert response["human_context"]["context_type"] == "strategic_question"


def test_hybrid_agent_async_handoff_returns_job_metadata():
    results = [
        ToolExecutionResult(
            tool="get_risk_drivers",
            status="ok",
            summary="Risk drivers loaded.",
            data={
                "dominant_risk_driver": "revenue_fragility_index",
                "driver_contributions": [{"driver_label": "Revenue Fragility", "contribution_score": 63.0}],
                "metrics": {"confidence_score": 0.77, "composite_intelligence_score": 71.0},
            },
        ),
        ToolExecutionResult(
            tool="run_shock_simulation",
            status="ok",
            summary="Async job queued.",
            data={
                "async": True,
                "job_id": "job_123",
                "status": "queued",
                "queue_name": "simulations",
                "urls": {"status": "/api/v2/jobs/job_123", "result": "/api/v2/jobs/job_123/result"},
                "result_ref": {"type": "shock_run", "shock_run_id": "shock_456"},
            },
        ),
    ]
    service = _hybrid_service(results)

    response = service.respond(
        company_id=1,
        user_id=2,
        user_role="admin",
        question="What happens if revenue drops 20%?",
        assumptions={},
    )

    assert response["job_id"] == "job_123"
    assert response["job_status"] == "queued"
    assert response["polling_url"] == "/api/v2/jobs/job_123/result"
    assert response["shock_run_id"] == "shock_456"
    assert response["confidence_level"] == "queued"
    assert response["problem"] == "The requested downside simulation is queued."
    assert "background execution" not in response["cause"].lower()
    assert "workflow" not in response["strategic_insight"].lower()
    assert response["impact"]["dominant_risk_driver"] == "revenue_fragility_index"
    assert response["streaming"]["mode"] == "poll"
    assert response["meta"]["execution_mode"] == "async"
    assert response["meta"]["estimated_execution_seconds"] > response["meta"]["execution_budget_seconds"]


def test_hybrid_agent_async_strategy_validation_mentions_active_recommendation():
    results = [
        ToolExecutionResult(
            tool="get_business_health",
            status="ok",
            summary="Business health computed.",
            data={
                "impact": {
                    "top1_sku_share_percent": 29.97,
                    "top_city_share_percent": 21.02,
                },
                "metrics": {
                    "business_health_score": 57.5,
                    "confidence_score": 0.79,
                },
            },
        ),
        ToolExecutionResult(
            tool="get_risk_drivers",
            status="ok",
            summary="Risk drivers loaded.",
            data={
                "dominant_risk_driver": "sku_dependency_risk",
                "driver_contributions": [{"driver_label": "SKU Dependency Risk", "contribution_score": 46.37}],
            },
        ),
        ToolExecutionResult(
            tool="get_strategy_rankings",
            status="ok",
            summary="Strategy rankings computed.",
            data={
                "recommended_decision": "Mitigation: SKU Diversification Program",
                "ranked_strategies": [
                    {
                        "strategy_name": "Mitigation: SKU Diversification Program",
                        "expected_revenue_impact_pct": 2.8,
                        "risk_reduction_score": 4.1,
                        "confidence_score": 0.79,
                        "probability_of_success": 0.805,
                    }
                ],
            },
        ),
        ToolExecutionResult(
            tool="run_scenario_simulation",
            status="ok",
            summary="Async job queued.",
            data={
                "async": True,
                "job_id": "job_strategy_test",
                "status": "queued",
                "queue_name": "simulations",
                "urls": {
                    "status": "/api/v2/jobs/job_strategy_test",
                    "result": "/api/v2/jobs/job_strategy_test/result",
                },
                "result_ref": {"type": "scenario_run", "scenario_run_id": "scenario_123"},
            },
        ),
    ]
    service = _hybrid_service(results)

    response = service.respond(
        company_id=1,
        user_id=2,
        user_role="admin",
        question="I want to test the recommendation in a scenario simulation.",
        assumptions={
            "follow_up_mode": "simulate_recommendation",
            "active_recommendation": "Mitigation: SKU Diversification Program",
        },
    )

    assert response["problem"] == "The scenario simulation for Mitigation: SKU Diversification Program is queued."
    assert "still holds under the requested business stress" in response["cause"]
    assert "Mitigation: SKU Diversification Program" in response["strategic_insight"]
    assert response["recommended_decision"] == "Wait for the completed strategy test before finalizing the mitigation decision."


def test_hybrid_unknown_prefers_structural_driver_over_metric_cause():
    service = _hybrid_service([])

    response = service._response_unknown(
        question="What can I do next?",
        assumptions={},
        tool_map={
            "get_business_health": {
                "problem": "Composite intelligence score is below executive target.",
                "cause": "The strongest deterministic driver is Business Health Score.",
                "metrics": {"confidence_score": 0.81},
            },
            "get_risk_drivers": {
                "dominant_risk_driver": "sku_dependency_risk",
                "driver_contributions": [
                    {"driver_label": "Business Health Score", "contribution_score": 54.38},
                ],
            },
        },
    )

    assert response["cause"] == "The strongest deterministic driver is sku_dependency_risk."
    assert response["expected_outcome"]["top_driver"] == "sku_dependency_risk"


def test_result_validator_rejects_fabricated_numeric_output():
    validator = ResultValidator()
    tool_results = [
        ToolExecutionResult(
            tool="run_forecast",
            status="ok",
            summary="Forecast generated.",
            data={"expected_total_revenue_3m": 100.0, "downside_probability_3m": 0.2},
        )
    ]
    response = {
        "problem": "Forecast generated.",
        "cause": "Deterministic model executed.",
        "impact": {"expected_total_revenue_3m": 999.0},
        "strategic_insight": "Use the deterministic forecast to pressure-test execution.",
        "decision_priority": "Medium — this should be reviewed before execution.",
        "recommended_decision": "Wait.",
        "expected_outcome": {"downside_probability_3m": 0.2},
        "confidence_level": "medium",
        "confidence_interpretation": "Medium confidence because the deterministic signal is directionally useful.",
        "supporting_metrics": {},
        "assumptions": {},
        "tool_trace": [],
        "llm_used": False,
    }

    try:
        validator.validate_response(response=response, tool_results=tool_results)
    except ValueError as exc:
        assert "not backed by tool outputs" in str(exc)
    else:
        raise AssertionError("ResultValidator should reject fabricated numeric values.")


def test_assistant_service_wrapper_preserves_chat_contract():
    hybrid = _hybrid_service(
        [
            ToolExecutionResult(
                tool="run_forecast",
                status="ok",
                summary="Forecast generated.",
                data={
                    "expected_total_revenue_3m": 1500.0,
                    "downside_probability_3m": 0.18,
                    "confidence_interval_3m": [1200.0, 1800.0],
                    "forecast_mean": 1500.0,
                    "reliability_score": 0.73,
                    "sample_size": 120,
                    "coverage_90": 0.9,
                    "coverage_95": 0.95,
                    "distribution_family": "lognormal",
                    "output_confidence_label": "calibrated",
                },
            )
        ]
    )
    service = AssistantService(db=None, hybrid_agent=hybrid)

    response = service.chat(
        company_id=1,
        user_id=2,
        user_role="admin",
        message="Forecast next quarter revenue.",
    )

    assert response["answer"]
    assert response["conversation_id"]
    assert response["intent"]["name"] == "forecast_request"
    assert response["llm"]["used"] is False
    assert isinstance(response["tool_results"], list)
    assert response["strategic_insight"]
    assert "timings" in response


def test_assistant_service_keeps_provisional_forecast_guarded():
    hybrid = _hybrid_service(
        [
            ToolExecutionResult(
                tool="run_forecast",
                status="ok",
                summary="Forecast generated.",
                data={
                    "expected_total_revenue_3m": 1500.0,
                    "downside_probability_3m": None,
                    "directional_downside_probability_3m": 0.18,
                    "confidence_interval_3m": [1200.0, 1800.0],
                    "forecast_mean": 1500.0,
                    "reliability_score": 0.73,
                    "sample_size": 120,
                    "coverage_90": 0.0,
                    "coverage_95": 0.0,
                    "distribution_family": "lognormal",
                    "output_confidence_label": "provisional",
                    "headline_metrics_ready": False,
                    "headline_status": "directional_only",
                    "calibration_warning": "Backtest coverage is insufficient.",
                    "confidence_gate": {"passed": False, "reason": "Backtest coverage metrics are missing or zero."},
                },
            )
        ]
    )
    service = AssistantService(db=None, hybrid_agent=hybrid)

    response = service.chat(
        company_id=1,
        user_id=2,
        user_role="admin",
        message="Forecast next quarter revenue.",
    )

    assert response["confidence_level"] == "guarded"
    assert response["impact"]["downside_probability_3m"] is None
    assert response["supporting_metrics"]["headline_metrics_ready"] is False
    assert "directional only" in response["answer"].lower()


def test_human_context_detector_flags_stress():
    detector = HumanContextDetector()
    result = detector.detect("I am overwhelmed managing the company right now.")
    assert result.context_type == "emotional_stress"
    assert result.business_relevance is True


def test_policy_engine_blocks_viewer_for_heavy_tool():
    policy = PolicyEngine()
    plan = ExecutionPlan(
        intent_name="shock_simulation",
        steps=[PlanStep("run_shock_simulation", async_allowed=True)],
        requires_async=True,
    )
    try:
        policy.enforce(company_id=1, user_role="viewer", plan=plan)
    except PermissionError as exc:
        assert "not permitted" in str(exc)
    else:
        raise AssertionError("PolicyEngine should block viewer access to heavy simulation tools.")


def test_conversation_context_service_combines_history_and_trace():
    class StubMemoryRepo:
        def get_messages(self, **_kwargs):
            return [
                {"role": "user", "content": "What changed?"},
                {"role": "assistant", "content": "Risk increased."},
            ]

        def to_chat_history(self, messages, max_turns=10):  # noqa: ANN001
            return list(messages)[-max_turns:]

    class StubTraceRepo:
        def latest_for_conversation(self, **_kwargs):
            return [
                {
                    "detected_intent": "risk_driver_analysis",
                    "result_summary": {"recommended_decision": "Reduce concentration."},
                }
            ]

    context = ConversationContextService(
        db=None,
        memory_repo=StubMemoryRepo(),
        trace_repo=StubTraceRepo(),
    ).resolve(company_id=1, user_id=2, conversation_id="conv_1")

    assert len(context["history"]) == 2
    assert context["previous_topics"] == ["risk_driver_analysis"]
    assert context["last_recommendation"] == "Reduce concentration."


def test_tool_rate_limiter_enforces_memory_fallback():
    AssistantToolRateLimiter.reset_for_tests()
    original_client_or_none = AssistantToolRateLimiter._client_or_none
    AssistantToolRateLimiter._client_or_none = classmethod(lambda cls: None)
    original_user_limit = AssistantToolRateLimiter.USER_LIMIT
    original_tenant_limit = AssistantToolRateLimiter.TENANT_LIMIT
    try:
        AssistantToolRateLimiter.USER_LIMIT = 1
        AssistantToolRateLimiter.TENANT_LIMIT = 10
        AssistantToolRateLimiter.check(company_id=1, user_id=2, tool_name="run_shock_simulation")
        try:
            AssistantToolRateLimiter.check(company_id=1, user_id=2, tool_name="run_shock_simulation")
        except ToolRateLimitExceeded as exc:
            assert "rate limit exceeded" in str(exc).lower()
        else:
            raise AssertionError("Expected tool limiter to block repeated heavy tool execution.")
    finally:
        AssistantToolRateLimiter.USER_LIMIT = original_user_limit
        AssistantToolRateLimiter.TENANT_LIMIT = original_tenant_limit
        AssistantToolRateLimiter._client_or_none = original_client_or_none
        AssistantToolRateLimiter.reset_for_tests()


def test_plan_validator_enforces_dependency_order():
    validator = PlanValidator()
    registry = ToolRegistry()
    plan = ExecutionPlan(
        intent_name="strategy_recommendation",
        steps=[PlanStep("get_strategy_rankings")],
    )
    try:
        validator.validate(plan=plan, known_tools=registry.names(), registry=registry)
    except ValueError as exc:
        assert "dependencies are satisfied" in str(exc)
    else:
        raise AssertionError("PlanValidator should reject plans that violate tool dependencies.")


def test_llm_adapter_opens_circuit_after_repeated_failures(monkeypatch):
    RedisCacheService.reset_for_tests()
    AssistantMetricsService.reset_for_tests()
    monkeypatch.setenv("ASSISTANT_LLM_FAILURE_THRESHOLD", "2")
    monkeypatch.setenv("ASSISTANT_LLM_CIRCUIT_COOLDOWN_SECONDS", "60")
    monkeypatch.setenv("ASSISTANT_LLM_RETRY_MAX", "0")

    adapter = LLMAdapter(client=FailingLLMClient())
    result = adapter.narrate_response(
        question="Summarize this.",
        response_style="brief",
        structured_payload={"intent": "executive_response", "problem": "x"},
        history=[],
    )
    assert result.used is False

    result = adapter.narrate_response(
        question="Summarize this again.",
        response_style="brief",
        structured_payload={"intent": "executive_response", "problem": "x"},
        history=[],
    )
    assert result.used is False
    assert adapter.is_circuit_open() is True

    third = adapter.narrate_response(
        question="Third try.",
        response_style="brief",
        structured_payload={"intent": "executive_response", "problem": "x"},
        history=[],
    )
    assert third.error == "llm_circuit_open"


def test_llm_adapter_opens_circuit_immediately_for_quota_failures(monkeypatch):
    monkeypatch.setenv("ASSISTANT_LLM_FAILURE_THRESHOLD", "3")
    monkeypatch.setenv("ASSISTANT_LLM_CIRCUIT_COOLDOWN_SECONDS", "60")
    monkeypatch.setenv("ASSISTANT_LLM_RETRY_MAX", "0")

    adapter = LLMAdapter(client=QuotaFailingLLMClient())
    opened_errors: list[str] = []
    monkeypatch.setattr(adapter, "is_circuit_open", lambda: False)
    monkeypatch.setattr(adapter, "_open_circuit", lambda error: opened_errors.append(str(error)))
    result = adapter.narrate_response(
        question="Summarize this.",
        response_style="brief",
        structured_payload={"intent": "executive_response", "problem": "x"},
        history=[],
    )

    assert result.used is False
    assert opened_errors
    assert "insufficient_quota" in opened_errors[0].lower()


def test_monitoring_metrics_include_assistant_telemetry(monkeypatch):
    AssistantMetricsService.reset_for_tests()
    monkeypatch.setattr(AssistantMetricsService, "_client_or_none", classmethod(lambda cls: None))
    AssistantMetricsService.record_request_start()
    AssistantMetricsService.record_response(
        total_latency_ms=10.0,
        tool_latency_ms=4.0,
        llm_latency_ms=0.0,
        llm_used=False,
        fallback_mode=True,
        async_handoff=False,
        status="completed",
    )

    counts = iter([0, 0, 0, 0, 0, 0, 0, 0, 0])

    class FakeQuery:
        def filter(self, *args, **kwargs):
            return self

        def count(self):
            return next(counts)

    class FakeSession:
        def query(self, model):
            return FakeQuery()

        def close(self):
            return None

    monkeypatch.setattr(monitoring_module, "SessionLocal", lambda: FakeSession())
    monkeypatch.setattr(monitoring_module, "security_controls", SimpleNamespace(snapshot=lambda: {"mode": "test"}))
    monkeypatch.setattr(
        monitoring_module,
        "EventStreamService",
        SimpleNamespace(status=lambda: {"enabled": False, "telemetry": {"backlog_proxy": {"retry_events": 0}}}),
    )

    metrics = MonitoringService.metrics()
    assert metrics["assistant"]["requests"] == 1
    assert metrics["assistant"]["responses"] == 1
    assert metrics["assistant"]["deterministic_fallbacks"] == 1


def test_ask_resilytics_guides_no_data_tenants_without_invoking_hybrid(monkeypatch):
    class StubStateService:
        def evaluate(self, *, company_id: int, module_key: str):
            _ = company_id, module_key
            return {
                "data_state": "no_data",
                "data_state_reason": "No company dataset uploaded.",
                "data_state_next_action": "Upload a dataset first.",
                "dataset_version_count": 0,
                "sales_row_count": 0,
                "daily_revenue_points": 0,
                "minimum_required_daily_points": 30,
            }

    class StubHybrid:
        def __init__(self, *_args, **_kwargs):
            self.called = False

        def respond(self, **_kwargs):
            self.called = True
            raise AssertionError("Hybrid agent should not run for no-data tenants.")

        @staticmethod
        def version_signature():
            return {"agent": "hybrid_agent_v1"}

    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.TenantDataStateService",
        lambda db: StubStateService(),
    )
    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.HybridAgentService",
        lambda db: StubHybrid(),
    )

    response = AskResilyticsService(db=None).ask(
        company_id=1,
        user_id=2,
        user_role="executive",
        question="Explain my business health.",
        assumptions={},
    )

    assert response["data_state"] == "no_data"
    assert response["assistant_mode"] == "onboarding"
    assert response["llm_used"] is False
    assert "tool_trace" not in response
    assert response["navigation_actions"] == []
    assert response["provenance"]["data_state"] == "no_data"
    assert response["provenance"]["confidence_level"] == "unavailable"
    assert response["key_finding"] == "No company dataset uploaded."
    assert response["main_drivers"]
    assert response["potential_impact"]
    assert response["confidence"]["label"] == "guided"
    assert response["recommended_next_step"]["label"] == "Complete onboarding"
    assert "path" not in response["recommended_next_step"]


def test_ask_resilytics_labels_sample_dataset_answers(monkeypatch):
    class StubStateService:
        def evaluate(self, *, company_id: int, module_key: str):
            _ = company_id, module_key
            return {
                "data_state": "sample_data",
                "data_state_reason": "Sample data.",
                "data_state_next_action": "Upload real data.",
                "dataset_version_count": 1,
                "sales_row_count": 100,
                "daily_revenue_points": 45,
                "minimum_required_daily_points": 30,
            }

    class StubHybrid:
        def __init__(self, *_args, **_kwargs):
            pass

        def respond(self, **_kwargs):
            return {
                "problem": "Revenue concentration risk is elevated.",
                "cause": "Top three customers dominate revenue.",
                "impact": {"downside_probability_3m": 0.33},
                "recommended_decision": "Broaden the customer base.",
                "expected_outcome": {"risk_reduction": "moderate"},
                "intent": {"name": "risk_driver_analysis"},
                "tool_trace": [],
                "llm_used": False,
            }

        @staticmethod
        def version_signature():
            return {"agent": "hybrid_agent_v1"}

    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.TenantDataStateService",
        lambda db: StubStateService(),
    )
    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.HybridAgentService",
        lambda db: StubHybrid(),
    )

    response = AskResilyticsService(db=None).ask(
        company_id=1,
        user_id=2,
        user_role="executive",
        question="What risks are increasing?",
        assumptions={},
    )

    assert response["data_state"] == "sample_data"
    assert response["assistant_mode"] == "exploration"
    assert response["sample_notice"] == "Sample Dataset"
    assert response["demo_intelligence"] is True
    assert "sample dataset" in str(response["data_state_reason"]).lower()
    assert response["provenance"]["data_state"] == "sample_data"
    assert response["provenance"]["confidence_level"] == "sample_only"
    assert response["key_finding"] == "Revenue concentration risk is elevated."
    assert response["main_drivers"]
    assert response["confidence"]["label"] == "guided"
    assert response["recommended_next_step"]["label"]
    assert "path" not in response["recommended_next_step"]


def test_ask_resilytics_broad_question_uses_real_driver_and_actionable_summary(monkeypatch):
    class StubStateService:
        def evaluate(self, *, company_id: int, module_key: str):
            _ = company_id, module_key
            return {
                "data_state": "live_data",
                "data_state_reason": "Live data available.",
                "data_state_next_action": "Review executive output.",
                "dataset_version_count": 1,
                "sales_row_count": 5100,
                "daily_revenue_points": 1461,
                "minimum_required_daily_points": 30,
            }

    class StubHybrid:
        def __init__(self, *_args, **_kwargs):
            pass

        def respond(self, **_kwargs):
            return {
                "problem": "Composite intelligence score is below executive target.",
                "cause": "No single dominant instability detected",
                "impact": {
                    "downside_probability_3m": 0.0,
                    "expected_total_revenue_3m": 1875456.3,
                    "top1_sku_share_percent": 29.97,
                    "top_city_share_percent": 21.02,
                },
                "strategic_insight": "Business performance is currently most exposed to sku_dependency_risk, which should anchor the next executive decision.",
                "recommended_decision": "Reduce hero-SKU dependency via cross-sell bundles and portfolio mix expansion.",
                "expected_outcome": {
                    "baseline_modules": ["business_health", "risk_drivers"],
                    "available_modules": ["business_health", "risk_drivers", "forecast", "scenario", "shock", "strategy"],
                },
                "confidence_level": "high",
                "decision_priority": "Medium — composite intelligence score is below target.",
                "confidence_interpretation": "High confidence because deterministic evidence is stable.",
                "supporting_metrics": {
                    "business_health_score": 64.0,
                    "composite_intelligence_score": 68.5,
                    "dominant_risk_driver": "sku_dependency_risk",
                    "driver_contributions": [{"driver_label": "SKU Dependency Risk", "contribution_score": 54.38}],
                    "confidence_score": 0.83,
                },
                "intent": {"name": "business_health_diagnosis"},
                "tool_trace": [],
                "llm_used": False,
            }

        @staticmethod
        def version_signature():
            return {"agent": "hybrid_agent_v2"}

    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.TenantDataStateService",
        lambda db: StubStateService(),
    )
    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.HybridAgentService",
        lambda db: StubHybrid(),
    )

    response = AskResilyticsService(db=None).ask(
        company_id=1,
        user_id=2,
        user_role="executive",
        question="What can I do next?",
        assumptions={},
    )

    assert response["main_drivers"]
    assert any("SKU Dependency Risk" in driver for driver in response["main_drivers"])
    assert "No single dominant instability detected" not in response["main_drivers"]
    assert "Expected 90-day revenue" in response["potential_impact"] or "Top SKU concentration" in response["potential_impact"]
    assert "Based on 1461 days" not in response["potential_impact"]
    assert response["recommended_next_step"]["label"] == "Review structural driver"
    assert "path" not in response["recommended_next_step"]
    assert "Analyze SKU Dependency Risk" in response["recommended_next_step"]["reason"]
    assert response["decision_priority"].startswith("High")
    assert "High confidence" in response["confidence_interpretation"]
    assert "{" not in response["narrative"]
    assert "}" not in response["narrative"]


def test_ask_resilytics_strategy_answer_is_business_first_and_low_risk_explanatory(monkeypatch):
    class StubStateService:
        def evaluate(self, *, company_id: int, module_key: str):
            _ = company_id, module_key
            return {
                "data_state": "live_data",
                "data_state_reason": "Live data available.",
                "data_state_next_action": "Review executive output.",
                "dataset_version_count": 1,
                "sales_row_count": 5100,
                "daily_revenue_points": 1461,
                "minimum_required_daily_points": 30,
            }

    class StubHybrid:
        def __init__(self, *_args, **_kwargs):
            pass

        def respond(self, **_kwargs):
            return {
                "problem": "Requested strategic shock and mitigation simulation for executive decision support.",
                "cause": "Scenario perturbation applied to baseline structural risk and resilience profile.",
                "impact": {
                    "downside_probability_3m": 0.0,
                    "projected_revenue_delta_pct": 2.8,
                },
                "strategic_insight": (
                    "The strongest deterministic move is Mitigation: SKU Diversification Program, "
                    "and it is most valuable because current exposure is concentrated in sku_dependency_risk."
                ),
                "recommended_decision": "Mitigation: SKU Diversification Program",
                "expected_outcome": {
                    "probability_of_success": 0.805,
                    "expected_revenue_impact_pct": 2.8,
                    "risk_reduction_score": 4.1,
                },
                "confidence_level": "medium",
                "supporting_metrics": {
                    "dominant_risk_driver": "sku_dependency_risk",
                    "ranked_strategies": [
                        {
                            "strategy_name": "Mitigation: SKU Diversification Program",
                            "probability_of_success": 0.805,
                            "expected_revenue_impact_pct": 2.8,
                            "risk_reduction_score": 4.1,
                        }
                    ],
                    "top1_sku_share_percent": 29.97,
                    "composite_intelligence_score": 57.5,
                },
                "intent": {"name": "strategy_recommendation"},
                "tool_trace": [],
                "llm_used": False,
            }

        @staticmethod
        def version_signature():
            return {"agent": "hybrid_agent_v2"}

    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.TenantDataStateService",
        lambda db: StubStateService(),
    )
    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.HybridAgentService",
        lambda db: StubHybrid(),
    )

    response = AskResilyticsService(db=None).ask(
        company_id=1,
        user_id=2,
        user_role="executive",
        question="Which strategy help my business?",
        assumptions={},
    )

    assert response["key_finding"] == "The best current strategy is Mitigation: SKU Diversification Program."
    assert all("scenario perturbation" not in driver.lower() for driver in response["main_drivers"])
    assert "sku dependency" in response["cause"].lower()
    assert response["potential_impact"].startswith("Near-term downside risk remains low")
    assert "structural weakness" in response["potential_impact"] or "proactive resilience move" in response["potential_impact"]
    assert response["recommended_next_step"]["label"] == "Compare deterministic options"
    assert "path" not in response["recommended_next_step"]
    assert "compare mitigation: sku diversification program" in response["recommended_next_step"]["reason"].lower()
    assert response["expected_outcome"]["probability_of_success"] == "80.5%"
    assert response["expected_outcome"]["expected_revenue_impact_pct"] == "2.80%"
    assert response["expected_outcome"]["risk_reduction_score"] == "4.10"
    assert "requested strategic shock" not in response["narrative"].lower()
    assert "scenario perturbation" not in response["narrative"].lower()


def test_ask_resilytics_queued_churn_answer_stays_question_specific(monkeypatch):
    class StubStateService:
        def evaluate(self, *, company_id: int, module_key: str):
            _ = company_id, module_key
            return {
                "data_state": "live_data",
                "data_state_reason": "Live data available.",
                "data_state_next_action": "Review executive output.",
                "dataset_version_count": 1,
                "sales_row_count": 5100,
                "daily_revenue_points": 1461,
                "minimum_required_daily_points": 30,
            }

    class StubHybrid:
        def __init__(self, *_args, **_kwargs):
            pass

        def respond(self, **_kwargs):
            return {
                "problem": "The requested downside simulation is queued.",
                "cause": "Customer churn is being evaluated through the queued deterministic run.",
                "impact": {
                    "job_status": "queued",
                    "queue_name": "simulations",
                    "dominant_risk_driver": "sku_dependency_risk",
                    "top1_sku_share_percent": 29.97,
                },
                "recommended_decision": "Wait for the queued simulation result before finalizing the mitigation decision.",
                "expected_outcome": {
                    "result_url": "/api/v2/jobs/job_123/result",
                    "status_url": "/api/v2/jobs/job_123",
                    "shock_run_id": "shock_123",
                },
                "confidence_level": "queued",
                "supporting_metrics": {
                    "dominant_risk_driver": "sku_dependency_risk",
                    "top1_sku_share_percent": 29.97,
                    "top_city_share_percent": 21.02,
                },
                "job_id": "job_123",
                "job_status": "queued",
                "shock_run_id": "shock_123",
                "intent": {"name": "shock_simulation"},
                "tool_trace": [],
                "llm_used": False,
            }

        @staticmethod
        def version_signature():
            return {"agent": "hybrid_agent_v2"}

    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.TenantDataStateService",
        lambda db: StubStateService(),
    )
    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.HybridAgentService",
        lambda db: StubHybrid(),
    )

    response = AskResilyticsService(db=None).ask(
        company_id=1,
        user_id=2,
        user_role="executive",
        question="What happens if customer churn rises 10%?",
        assumptions={},
    )

    assert response["key_finding"] == "The 10% customer churn simulation is queued."
    assert response["cause"] == "The model is testing how a 10% customer churn shock propagates through the current business structure."
    # Queued contract: first driver echoes the user's trigger, not the baseline structural risk.
    assert "churn" in response["main_drivers"][0].lower()
    assert "The biggest current business risk is SKU Dependency Risk." != response["key_finding"]
    assert "Baseline signals suggest the final downside may be amplified by SKU Dependency Risk" in response["potential_impact"]
    assert response["decision_priority"].startswith("Medium - the customer churn simulation is running")
    assert "review the current shock setup while the run completes" in response["follow_up_questions"][0].lower()
    assert response["recommended_next_step"]["label"] == "Track queued simulation"
    assert "path" not in response["recommended_next_step"]
    assert "customer churn shock" in response["recommended_next_step"]["reason"].lower()


def test_ask_resilytics_queued_recovery_plan_answer_uses_recovery_language(monkeypatch):
    class StubStateService:
        def evaluate(self, *, company_id: int, module_key: str):
            _ = company_id, module_key
            return {
                "data_state": "live_data",
                "data_state_reason": "Live data available.",
                "data_state_next_action": "Review executive output.",
                "dataset_version_count": 1,
                "sales_row_count": 5100,
                "daily_revenue_points": 1461,
                "minimum_required_daily_points": 30,
            }

    class StubHybrid:
        def __init__(self, *_args, **_kwargs):
            pass

        def respond(self, **_kwargs):
            return {
                "problem": "The requested simulation is queued.",
                "cause": "Recovery planning is being evaluated through the queued deterministic run.",
                "impact": {
                    "job_status": "queued",
                    "top1_sku_share_percent": 29.97,
                },
                "recommended_decision": "Wait for the queued simulation result before finalizing the mitigation decision.",
                "expected_outcome": {
                    "result_url": "/api/v2/jobs/job_456/result",
                    "status_url": "/api/v2/jobs/job_456",
                    "scenario_run_id": "scenario_456",
                },
                "confidence_level": "queued",
                "supporting_metrics": {
                    "dominant_risk_driver": "sku_dependency_risk",
                    "top1_sku_share_percent": 29.97,
                    "top_city_share_percent": 21.02,
                },
                "job_id": "job_456",
                "job_status": "queued",
                "scenario_run_id": "scenario_456",
                "intent": {"name": "scenario_simulation"},
                "tool_trace": [],
                "llm_used": False,
            }

        @staticmethod
        def version_signature():
            return {"agent": "hybrid_agent_v2"}

    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.TenantDataStateService",
        lambda db: StubStateService(),
    )
    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.HybridAgentService",
        lambda db: StubHybrid(),
    )

    response = AskResilyticsService(db=None).ask(
        company_id=1,
        user_id=2,
        user_role="executive",
        question="I would like a recovery plan simulation?",
        assumptions={},
    )

    assert response["key_finding"] == "The recovery plan simulation is queued."
    assert response["cause"] == "The model is comparing recovery options against the current business structure."
    # Queued contract: first driver echoes the user's trigger, not the baseline structural risk.
    assert "recovery" in response["main_drivers"][0].lower()
    assert "downside scenario" not in response["key_finding"].lower()
    assert "recovery performance may still be constrained by SKU Dependency Risk" in response["potential_impact"]
    assert response["recommended_next_step"]["label"] == "Compare options when ready"
    assert "path" not in response["recommended_next_step"]
    assert "queued recovery plan simulation" in response["recommended_next_step"]["reason"].lower()
    assert "recovery plan assumptions" in response["follow_up_questions"][0].lower()


def test_ask_resilytics_data_coverage_summary_omits_confidence_wording(monkeypatch):
    class StubStateService:
        def evaluate(self, *, company_id: int, module_key: str):
            _ = company_id, module_key
            return {
                "data_state": "live_data",
                "data_state_reason": "Live data available.",
                "data_state_next_action": "Review executive output.",
                "dataset_version_count": 1,
                "sales_row_count": 5100,
                "daily_revenue_points": 1461,
                "minimum_required_daily_points": 30,
            }

    class StubHybrid:
        def __init__(self, *_args, **_kwargs):
            pass

        def respond(self, **_kwargs):
            return {
                "problem": "Composite intelligence score is below executive target.",
                "cause": "SKU dependency is the main structural issue.",
                "impact": {"top1_sku_share_percent": 29.97},
                "recommended_decision": "Reduce hero-SKU dependency.",
                "expected_outcome": {"top_driver": "sku_dependency_risk"},
                "confidence_level": "high",
                "supporting_metrics": {"dominant_risk_driver": "sku_dependency_risk"},
                "intent": {"name": "business_health_diagnosis"},
                "tool_trace": [],
                "llm_used": False,
            }

        @staticmethod
        def version_signature():
            return {"agent": "hybrid_agent_v2"}

    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.TenantDataStateService",
        lambda db: StubStateService(),
    )
    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.HybridAgentService",
        lambda db: StubHybrid(),
    )

    response = AskResilyticsService(db=None).ask(
        company_id=1,
        user_id=2,
        user_role="executive",
        question="What business health tells me?",
        assumptions={},
    )

    assert response["data_coverage"]["provenance_summary"]
    assert "confidence" not in str(response["data_coverage"]["provenance_summary"]).lower()


def test_ask_resilytics_operational_risk_answer_rewrites_generic_cause_and_metric_driver(monkeypatch):
    class StubStateService:
        def evaluate(self, *, company_id: int, module_key: str):
            _ = company_id, module_key
            return {
                "data_state": "live_data",
                "data_state_reason": "Live data available.",
                "data_state_next_action": "Review executive output.",
                "dataset_version_count": 1,
                "sales_row_count": 5100,
                "daily_revenue_points": 1461,
                "minimum_required_daily_points": 30,
            }

    class StubHybrid:
        def __init__(self, *_args, **_kwargs):
            pass

        def respond(self, **_kwargs):
            return {
                "problem": "Structural risk drivers have been identified.",
                "cause": "No single dominant instability detected",
                "impact": {"dominant_risk_driver": "sku_dependency_risk"},
                "recommended_decision": "Prioritize the top structural driver and re-run the scenario lab before execution.",
                "expected_outcome": {
                    "top_driver": "Business Health Score",
                    "top_driver_score": 54.38,
                },
                "confidence_level": "high",
                "supporting_metrics": {
                    "dominant_risk_driver": "sku_dependency_risk",
                    "driver_contributions": [
                        {"driver_label": "SKU Dependency Risk", "contribution_score": 46.37},
                    ],
                    "business_health_score": 54.38,
                },
                "intent": {"name": "risk_driver_analysis"},
                "tool_trace": [],
                "llm_used": False,
            }

        @staticmethod
        def version_signature():
            return {"agent": "hybrid_agent_v2"}

    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.TenantDataStateService",
        lambda db: StubStateService(),
    )
    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.HybridAgentService",
        lambda db: StubHybrid(),
    )

    response = AskResilyticsService(db=None).ask(
        company_id=1,
        user_id=2,
        user_role="executive",
        question="Which drivers are increasing our operational risk?",
        assumptions={},
    )

    assert "sku dependency" in response["cause"].lower()
    assert "revenue fragility" in response["cause"].lower()
    assert response["expected_outcome"]["top_driver"] == "SKU Dependency Risk"
    assert response["expected_outcome"]["top_driver_score"] == 46.37
    assert "No single dominant instability detected" not in response["narrative"]
    assert "confidence" not in str(response["data_coverage"]["provenance_summary"]).lower()
    assert "live data" in str(response["data_coverage"]["provenance_summary"]).lower()


def test_ask_resilytics_broad_recovery_prompt_rewrites_metric_cause(monkeypatch):
    class StubStateService:
        def evaluate(self, *, company_id: int, module_key: str):
            _ = company_id, module_key
            return {
                "data_state": "live_data",
                "data_state_reason": "Live data available.",
                "data_state_next_action": "Review executive output.",
                "dataset_version_count": 1,
                "sales_row_count": 5100,
                "daily_revenue_points": 1461,
                "minimum_required_daily_points": 30,
            }

    class StubHybrid:
        def __init__(self, *_args, **_kwargs):
            pass

        def respond(self, **_kwargs):
            return {
                "problem": "Composite intelligence score is below executive target.",
                "cause": "The strongest deterministic driver is Business Health Score.",
                "impact": {
                    "downside_probability_3m": 0.0,
                    "expected_total_revenue_3m": 1_875_629.81,
                    "top1_sku_share_percent": 29.97,
                    "top_city_share_percent": 21.02,
                },
                "recommended_decision": "Reduce Hero SKU dependency via cross-sell bundles and portfolio mix expansion.",
                "expected_outcome": {
                    "baseline_modules": ["Business Health", "Risk Drivers"],
                    "available_modules": ["Business Health", "Risk Drivers", "forecast", "scenario", "shock", "strategy"],
                    "top_driver": "Business Health Score",
                    "top_driver_score": 54.38,
                },
                "confidence_level": "high",
                "supporting_metrics": {
                    "dominant_risk_driver": "sku_dependency_risk",
                    "driver_contributions": [
                        {"driver_label": "Business Health Score", "contribution_score": 54.38},
                        {"driver_label": "Growth Momentum Signal", "contribution_score": 22.0},
                    ],
                    "business_health_score": 54.38,
                    "top1_sku_share_percent": 29.97,
                    "top_city_share_percent": 21.02,
                },
                "intent": {"name": "strategy_recommendation"},
                "tool_trace": [],
                "llm_used": False,
            }

        @staticmethod
        def version_signature():
            return {"agent": "hybrid_agent_v2"}

    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.TenantDataStateService",
        lambda db: StubStateService(),
    )
    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.HybridAgentService",
        lambda db: StubHybrid(),
    )

    response = AskResilyticsService(db=None).ask(
        company_id=1,
        user_id=2,
        user_role="executive",
        question="I like a recovery plan simulation?",
        assumptions={},
    )

    # _apply_completed_causal_bridge may append a bridge sentence; verify the base text.
    assert response["cause"].startswith("SKU Dependency Risk is the strongest structural pressure in the current business.")
    assert response["expected_outcome"]["top_driver"] == "SKU Dependency Risk"
    assert "Growth Momentum Signal" not in response["main_drivers"]
    assert response["key_finding"] == "Business performance is currently constrained by SKU concentration risk."


def test_ask_resilytics_risk_diagnosis_contract_answers_revenue_resilience_question(monkeypatch):
    class StubStateService:
        def evaluate(self, *, company_id: int, module_key: str):
            _ = company_id, module_key
            return {
                "data_state": "live_data",
                "data_state_reason": "Live data available.",
                "data_state_next_action": "Review executive output.",
                "dataset_version_count": 1,
                "sales_row_count": 5100,
                "daily_revenue_points": 274,
                "minimum_required_daily_points": 30,
            }

    class StubHybrid:
        def __init__(self, *_args, **_kwargs):
            self.llm_adapter = StubLLMAdapter(
                used=True,
                text="This wrapper text should not replace the diagnosis contract.",
                error=None,
            )

        def respond(self, **_kwargs):
            return {
                "problem": "Composite intelligence score is below executive target.",
                "cause": "High top-SKU concentration; Elevated operational volatility",
                "impact": {
                    "top1_sku_share_percent": 78.07,
                    "top_customer_share_percent": 8.55,
                    "top_city_share_percent": 17.4,
                },
                "recommended_decision": "Reduce hero-SKU dependency via cross-sell bundles and portfolio mix expansion.",
                "expected_outcome": {
                    "projected_composite_score_delta": 10.07,
                    "projected_downside_reduction_pct": 29.38,
                    "top_driver": "SKU Dependency Risk",
                },
                "confidence_level": "high",
                "supporting_metrics": {
                    "dominant_risk_driver": "sku_dependency_risk",
                    "driver_contributions": [
                        {
                            "driver_key": "sku_dependency_risk",
                            "driver_label": "SKU Dependency Risk",
                            "contribution_score": 77.64,
                            "evidence": {"top1_share": 78.07, "top3_share": 94.81},
                        },
                        {
                            "driver_key": "operational_volatility_score",
                            "driver_label": "Operational Volatility Score",
                            "contribution_score": 69.26,
                            "evidence": {"volatility_index": 0.44},
                        },
                    ],
                    "revenue_fragility_index": 82.69,
                    "operational_volatility_score": 69.26,
                    "headline_metrics_ready": False,
                    "calibration_warning": "Backtest coverage is insufficient for an auditable downside claim.",
                    "causal_graph": [
                        {
                            "source_driver": "sku_dependency_risk",
                            "target_driver": "revenue_fragility_index",
                            "effect_size": 0.7026,
                            "confidence": 0.8694,
                        },
                        {
                            "source_driver": "operational_volatility_score",
                            "target_driver": "business_health_score",
                            "effect_size": 0.8396,
                            "confidence": 0.8194,
                        },
                    ],
                },
                "intent": {"name": "business_health_diagnosis"},
                "tool_trace": [],
                "llm_used": True,
                "llm": {"used": True, "provider": "gemini", "model": "gemini-1.5-flash", "error": None, "circuit": {"state": "closed"}},
                "narrative": "This wrapper text should not replace the diagnosis contract.",
                "mode": "llm_narrated",
            }

        @staticmethod
        def version_signature():
            return {"agent": "hybrid_agent_v2"}

    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.TenantDataStateService",
        lambda db: StubStateService(),
    )
    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.HybridAgentService",
        lambda db: StubHybrid(),
    )

    response = AskResilyticsService(db=None).ask(
        company_id=1,
        user_id=2,
        user_role="executive",
        question="What is hurting revenue resilience most right now?",
        assumptions={},
    )

    assert response["key_finding"].startswith("Revenue resilience is being hurt most by extreme SKU concentration.")
    assert "Forecast outputs are directional only" not in response["potential_impact"]
    assert "Why it matters:" in response["narrative"]
    assert "What to do now:" in response["narrative"]
    assert "What to monitor:" in response["narrative"]
    assert "Expected outcome:" in response["narrative"]
    assert "This wrapper text should not replace" not in response["narrative"]
    assert "The top three SKUs already make up 94.8% of revenue" in response["cause"]
    assert response["expected_outcome"]["answer_contract"] == "risk_diagnosis"
    assert response["expected_outcome"]["primary_actions"][2] == "Set explicit concentration guardrails for the top SKU and top-3 SKU mix, then review them weekly."
    assert response["expected_outcome"]["monitoring_metrics"][0] == "Top-SKU share (78.1% now)"
    assert response["expected_outcome"]["execution_target"] == "Reduce top-SKU share below 65% over the next two quarters, then below 55% in the following two quarters."


def test_ask_resilytics_forecast_contract_answers_with_outlook_brief(monkeypatch):
    class StubStateService:
        def evaluate(self, *, company_id: int, module_key: str):
            _ = company_id, module_key
            return {
                "data_state": "live_data",
                "data_state_reason": "Live data available.",
                "data_state_next_action": "Review executive output.",
                "dataset_version_count": 1,
                "sales_row_count": 5100,
                "daily_revenue_points": 274,
                "minimum_required_daily_points": 30,
            }

    class StubHybrid:
        def __init__(self, *_args, **_kwargs):
            self.llm_adapter = StubLLMAdapter(
                used=True,
                text="This wrapper text should not replace the forecast contract.",
                error=None,
            )

        def respond(self, **_kwargs):
            return {
                "problem": "Forward revenue outlook has been generated for the next 90 days.",
                "cause": "Forecast direction is available, but backtest coverage is insufficient for an auditable downside claim.",
                "impact": {
                    "expected_total_revenue_3m": 7_560_519.49,
                    "downside_probability_3m": None,
                    "confidence_interval_3m": [6_982_184.97, 8_186_548.26],
                    "forecast_headline_status": "directional_only",
                },
                "recommended_decision": "Treat this forecast as directional only and validate it before acting.",
                "expected_outcome": {
                    "distribution_family": "Student T",
                    "output_confidence_label": "provisional",
                    "headline_metrics_ready": False,
                    "calibration_warning": "Backtest interval coverage is below the auditable threshold, so confidence must stay provisional.",
                },
                "confidence_level": "guarded",
                "supporting_metrics": {
                    "forecast_mean": 7_560_519.49,
                    "reliability_score": 0.6443,
                    "sample_size": 266,
                    "coverage_90": 0.25,
                    "coverage_95": 0.75,
                    "headline_metrics_ready": False,
                    "output_confidence_label": "provisional",
                    "calibration_warning": "Backtest interval coverage is below the auditable threshold, so confidence must stay provisional.",
                },
                "intent": {"name": "forecast_request"},
                "tool_trace": [],
                "llm_used": True,
                "llm": {"used": True, "provider": "gemini", "model": "gemini-1.5-flash", "error": None, "circuit": {"state": "closed"}},
                "narrative": "This wrapper text should not replace the forecast contract.",
                "mode": "llm_narrated",
            }

        @staticmethod
        def version_signature():
            return {"agent": "hybrid_agent_v2"}

    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.TenantDataStateService",
        lambda db: StubStateService(),
    )
    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.HybridAgentService",
        lambda db: StubHybrid(),
    )

    response = AskResilyticsService(db=None).ask(
        company_id=1,
        user_id=2,
        user_role="executive",
        question="What is the revenue outlook for the next 90 days?",
        assumptions={},
    )

    assert response["expected_outcome"]["answer_contract"] == "forecast_outlook"
    assert response["key_finding"].startswith("The next 90-day revenue outlook is about $7.56M")
    assert "calibration gate has not passed" in response["cause"]
    assert response["potential_impact"].startswith("Backtest interval coverage is below the auditable threshold")
    assert "Outlook:" in response["narrative"]
    assert "Confidence:" in response["narrative"]
    assert "Decision implication:" in response["narrative"]
    assert "What to watch:" in response["narrative"]
    assert "This wrapper text should not replace" not in response["narrative"]


def test_ask_resilytics_compare_strategies_followup_returns_tradeoff_view(monkeypatch):
    class StubStateService:
        def evaluate(self, *, company_id: int, module_key: str):
            _ = company_id, module_key
            return {
                "data_state": "live_data",
                "data_state_reason": "Live data available.",
                "data_state_next_action": "Review executive output.",
                "dataset_version_count": 1,
                "sales_row_count": 5100,
                "daily_revenue_points": 1461,
                "minimum_required_daily_points": 30,
            }

    class StubHybrid:
        def __init__(self, *_args, **_kwargs):
            pass

        def respond(self, **_kwargs):
            return {
                "problem": "Strategy ranking is available for the requested scenario.",
                "cause": "Deterministic scenario scoring and risk-adjusted optimization were applied.",
                "impact": {
                    "top1_sku_share_percent": 29.97,
                    "top_city_share_percent": 21.02,
                    "downside_probability_3m": 0.0,
                },
                "recommended_decision": "Mitigation: SKU Diversification Program",
                "expected_outcome": {
                    "probability_of_success": 0.805,
                    "expected_revenue_impact_pct": 2.8,
                    "risk_reduction_score": 4.1,
                },
                "confidence_level": "medium",
                "supporting_metrics": {
                    "dominant_risk_driver": "sku_dependency_risk",
                    "top1_sku_share_percent": 29.97,
                    "top_city_share_percent": 21.02,
                    "ranked_strategies": [
                        {
                            "strategy_name": "Mitigation: SKU Diversification Program",
                            "expected_revenue_impact_pct": 2.8,
                            "risk_reduction_score": 4.1,
                            "confidence_score": 0.79,
                            "probability_of_success": 0.805,
                            "downside_probability": 0.0,
                            "operational_feasibility": 0.71,
                            "strategy_score": 3.05,
                        },
                        {
                            "strategy_name": "Mitigation: Retention + Pricing Defense",
                            "expected_revenue_impact_pct": 3.2,
                            "risk_reduction_score": 3.4,
                            "confidence_score": 0.82,
                            "probability_of_success": 0.74,
                            "downside_probability": 0.02,
                            "operational_feasibility": 0.79,
                            "strategy_score": 2.86,
                        },
                        {
                            "strategy_name": "Mitigation: Operational Volatility Compression",
                            "expected_revenue_impact_pct": 2.1,
                            "risk_reduction_score": 4.8,
                            "confidence_score": 0.81,
                            "probability_of_success": 0.69,
                            "downside_probability": 0.0,
                            "operational_feasibility": 0.62,
                            "strategy_score": 2.76,
                        },
                    ],
                },
                "intent": {"name": "strategy_recommendation", "entities": {"follow_up_mode": "compare_strategies"}},
                "tool_trace": [],
                "llm_used": False,
            }

        @staticmethod
        def version_signature():
            return {"agent": "hybrid_agent_v2"}

    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.TenantDataStateService",
        lambda db: StubStateService(),
    )
    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.HybridAgentService",
        lambda db: StubHybrid(),
    )

    response = AskResilyticsService(db=None).ask(
        company_id=1,
        user_id=2,
        user_role="executive",
        question="I'd like to compare the top strategies side by side.",
        assumptions={"follow_up_mode": "compare_strategies", "active_recommendation": "Mitigation: SKU Diversification Program"},
    )

    assert "most balanced current strategy" in response["key_finding"].lower()
    assert response["recommended_decision"] == "Mitigation: SKU Diversification Program"
    assert "highest upside" in response["strategic_insight"].lower()
    assert len(response["expected_outcome"]["ranked_options"]) == 3
    assert "Mitigation: Retention + Pricing Defense offers" in response["potential_impact"]
    assert "modeled revenue impact" in response["potential_impact"]
    assert "modeled downside" in response["potential_impact"]


def test_ask_resilytics_risk_diagnosis_rewrites_misaligned_customer_recommendation_to_sku_action(monkeypatch):
    class StubStateService:
        def evaluate(self, *, company_id: int, module_key: str):
            _ = company_id, module_key
            return {
                "data_state": "live_data",
                "data_state_reason": "Live data available.",
                "data_state_next_action": "Review executive output.",
                "dataset_version_count": 1,
                "sales_row_count": 5100,
                "daily_revenue_points": 2172,
                "minimum_required_daily_points": 30,
            }

    class StubHybrid:
        def __init__(self, *_args, **_kwargs):
            self.llm_adapter = StubLLMAdapter(used=False, text="", error="disabled")

        def respond(self, **_kwargs):
            return {
                "problem": "Composite intelligence score is below executive target.",
                "cause": "High top-SKU concentration; Elevated operational volatility",
                "impact": {
                    "top1_sku_share_percent": 29.97,
                    "top_customer_share_percent": 8.55,
                    "top_city_share_percent": 17.4,
                },
                "recommended_decision": "Diversify top-account and contract concentration with retention guardrails.",
                "expected_outcome": {
                    "projected_composite_score_delta": 3.94,
                    "projected_downside_reduction_pct": 11.49,
                    "top_driver": "SKU Dependency Risk",
                },
                "supporting_metrics": {
                    "dominant_risk_driver": "sku_dependency_risk",
                    "driver_contributions": [
                        {
                            "driver_key": "sku_dependency_risk",
                            "driver_label": "SKU Dependency Risk",
                            "contribution_score": 51.9,
                            "evidence": {"top1_share": 29.97, "top3_share": 47.55},
                        }
                    ],
                },
                "intent": {"name": "business_health_diagnosis"},
                "tool_trace": [],
                "llm_used": False,
            }

        @staticmethod
        def version_signature():
            return {"agent": "hybrid_agent_v2"}

    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.TenantDataStateService",
        lambda db: StubStateService(),
    )
    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.HybridAgentService",
        lambda db: StubHybrid(),
    )

    response = AskResilyticsService(db=None).ask(
        company_id=1,
        user_id=2,
        user_role="executive",
        question="What is hurting revenue resilience most right now?",
        assumptions={},
    )

    assert response["recommended_decision"] == "Reduce hero-SKU dependency via cross-sell bundles and portfolio mix expansion."
    assert "top-account" not in response["recommended_decision"].lower()
    assert response["expected_outcome"]["primary_actions"][2] == "Set explicit concentration guardrails for the top SKU and top-3 SKU mix, then review them weekly."


def test_ask_resilytics_risk_diagnosis_uses_threshold_backed_severity_wording(monkeypatch):
    class StubStateService:
        def evaluate(self, *, company_id: int, module_key: str):
            _ = company_id, module_key
            return {
                "data_state": "live_data",
                "data_state_reason": "Live data available.",
                "data_state_next_action": "Review executive output.",
                "dataset_version_count": 1,
                "sales_row_count": 5100,
                "daily_revenue_points": 2172,
                "minimum_required_daily_points": 30,
            }

    class StubHybrid:
        def __init__(self, *_args, **_kwargs):
            self.llm_adapter = StubLLMAdapter(used=False, text="", error="disabled")

        def respond(self, **_kwargs):
            return {
                "problem": "Composite intelligence score is below executive target.",
                "cause": "High top-SKU concentration.",
                "impact": {
                    "top1_sku_share_percent": 21.88,
                },
                "recommended_decision": "Reduce hero-SKU dependency via cross-sell bundles and portfolio mix expansion.",
                "expected_outcome": {
                    "top_driver": "SKU Dependency Risk",
                },
                "supporting_metrics": {
                    "dominant_risk_driver": "sku_dependency_risk",
                    "driver_contributions": [
                        {
                            "driver_key": "sku_dependency_risk",
                            "driver_label": "SKU Dependency Risk",
                            "contribution_score": 51.9,
                            "evidence": {"top1_share": 21.88, "top3_share": 47.55},
                        }
                    ],
                },
                "intent": {"name": "business_health_diagnosis"},
                "tool_trace": [],
                "llm_used": False,
            }

        @staticmethod
        def version_signature():
            return {"agent": "hybrid_agent_v2"}

    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.TenantDataStateService",
        lambda db: StubStateService(),
    )
    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.HybridAgentService",
        lambda db: StubHybrid(),
    )

    response = AskResilyticsService(db=None).ask(
        company_id=1,
        user_id=2,
        user_role="executive",
        question="What is hurting revenue resilience most right now?",
        assumptions={},
    )

    assert "elevated SKU concentration" in response["key_finding"]
    assert "extreme SKU concentration" not in response["key_finding"]


def test_ask_resilytics_prioritize_followup_answers_directly(monkeypatch):
    class StubStateService:
        def evaluate(self, *, company_id: int, module_key: str):
            _ = company_id, module_key
            return {
                "data_state": "live_data",
                "data_state_reason": "Live data available.",
                "data_state_next_action": "Review executive output.",
                "dataset_version_count": 1,
                "sales_row_count": 5100,
                "daily_revenue_points": 1461,
                "minimum_required_daily_points": 30,
            }

    class StubHybrid:
        def __init__(self, *_args, **_kwargs):
            pass

        def respond(self, **_kwargs):
            return {
                "problem": "Strategy ranking is available for the requested scenario.",
                "cause": "Deterministic scenario scoring and risk-adjusted optimization were applied.",
                "impact": {
                    "top1_sku_share_percent": 29.97,
                    "downside_probability_3m": 0.0,
                },
                "recommended_decision": "Mitigation: SKU Diversification Program",
                "expected_outcome": {
                    "probability_of_success": 0.805,
                    "expected_revenue_impact_pct": 2.8,
                    "risk_reduction_score": 4.1,
                },
                "confidence_level": "medium",
                "supporting_metrics": {
                    "dominant_risk_driver": "sku_dependency_risk",
                    "business_health_score": 57.5,
                    "top1_sku_share_percent": 29.97,
                    "ranked_strategies": [
                        {
                            "strategy_name": "Mitigation: SKU Diversification Program",
                            "expected_revenue_impact_pct": 2.8,
                            "risk_reduction_score": 4.1,
                            "confidence_score": 0.79,
                            "probability_of_success": 0.805,
                            "downside_probability": 0.0,
                        }
                    ],
                },
                "intent": {"name": "strategy_recommendation", "entities": {"follow_up_mode": "prioritize_objective"}},
                "tool_trace": [],
                "llm_used": False,
            }

        @staticmethod
        def version_signature():
            return {"agent": "hybrid_agent_v2"}

    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.TenantDataStateService",
        lambda db: StubStateService(),
    )
    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.HybridAgentService",
        lambda db: StubHybrid(),
    )

    response = AskResilyticsService(db=None).ask(
        company_id=1,
        user_id=2,
        user_role="executive",
        question="Should we prioritize growth or risk reduction first?",
        assumptions={"follow_up_mode": "prioritize_objective", "active_recommendation": "Mitigation: SKU Diversification Program"},
    )

    assert response["key_finding"] == "Risk reduction should come before aggressive growth."
    assert response["expected_outcome"]["priority_order"] == ["risk_reduction", "growth"]
    assert "risk reduction should come first" in response["potential_impact"].lower()
    assert "staged execution plan" in response["follow_up_questions"][2].lower()


def test_ask_resilytics_named_strategy_question_returns_strategy_playbook(monkeypatch):
    class StubStateService:
        def evaluate(self, *, company_id: int, module_key: str):
            _ = company_id, module_key
            return {
                "data_state": "live_data",
                "data_state_reason": "Live data available.",
                "data_state_next_action": "Review executive output.",
                "dataset_version_count": 1,
                "sales_row_count": 5100,
                "daily_revenue_points": 1461,
                "minimum_required_daily_points": 30,
            }

    class StubHybrid:
        def __init__(self, *_args, **_kwargs):
            self.llm_adapter = StubLLMAdapter(used=False, text="", error="disabled")

        def respond(self, **_kwargs):
            return {
                "problem": "Strategy ranking is available for the requested scenario.",
                "cause": "Deterministic scenario scoring and risk-adjusted optimization were applied.",
                "impact": {
                    "top1_sku_share_percent": 33.5,
                },
                "recommended_decision": "Concentration Risk Reduction Program",
                "expected_outcome": {
                    "probability_of_success": 0.81,
                    "expected_revenue_impact_pct": 2.5,
                    "risk_reduction_score": 8.4,
                },
                "confidence_level": "high",
                "supporting_metrics": {
                    "dominant_risk_driver": "sku_dependency_risk",
                    "ranked_strategies": [
                        {
                            "strategy_name": "Concentration Risk Reduction Program",
                            "rank": 1,
                            "expected_revenue_impact_pct": 2.5,
                            "expected_margin_impact_pct": 2.0,
                            "risk_reduction_score": 8.4,
                            "probability_of_success": 0.81,
                            "recommended_mitigation": {
                                "rationale": "Primary response when the business is brittle or over-concentrated.",
                            },
                        },
                        {
                            "strategy_name": "Operational Volatility Compression",
                            "rank": 2,
                        },
                    ],
                },
                "intent": {"name": "strategy_recommendation", "entities": {"follow_up_mode": "explain_strategy_option"}},
                "assumptions": {
                    "follow_up_mode": "explain_strategy_option",
                    "active_recommendation": "Concentration Risk Reduction Program",
                },
                "tool_trace": [],
                "llm_used": False,
            }

        @staticmethod
        def version_signature():
            return {"agent": "hybrid_agent_v2"}

    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.TenantDataStateService",
        lambda db: StubStateService(),
    )
    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.HybridAgentService",
        lambda db: StubHybrid(),
    )

    response = AskResilyticsService(db=None).ask(
        company_id=1,
        user_id=2,
        user_role="executive",
        question="How to solve Concentration Risk Reduction Program?",
        assumptions={},
    )

    assert response["recommended_decision"] == "Concentration Risk Reduction Program"
    assert response["expected_outcome"]["is_current_top_strategy"] is True
    assert response["expected_outcome"]["primary_actions"][0].startswith("Shift demand toward secondary SKUs")
    assert response["key_finding"].startswith("Concentration risk is too high because the top SKU still accounts for 33.5%")
    assert response["strategic_insight"] == "This program is the lead option because it lowers concentration without materially hurting revenue."
    assert response["expected_outcome"]["execution_target"] == "Reduce top-SKU share below 28% over the next two quarters."
    assert "What to do now:" in response["narrative"]
    assert "- Shift demand toward secondary SKUs through bundles, attach motions, and channel mix changes." in response["narrative"]
    assert "What to monitor:" in response["narrative"]
    assert "- Top-SKU share (33.5% now)" in response["narrative"]
    assert "Expected outcome: Lower concentration risk, 2.5% modeled revenue lift, 2.0% modeled margin improvement, and stronger resilience." in response["narrative"]
    assert "..." not in response["narrative"]


def test_ask_resilytics_named_strategy_execution_overrides_stale_next_step_context(monkeypatch):
    class StubStateService:
        def evaluate(self, *, company_id: int, module_key: str):
            _ = company_id, module_key
            return {
                "data_state": "live_data",
                "data_state_reason": "Live data available.",
                "data_state_next_action": "Review executive output.",
                "dataset_version_count": 1,
                "sales_row_count": 5100,
                "daily_revenue_points": 1461,
                "minimum_required_daily_points": 30,
            }

    class StubHybrid:
        def __init__(self, *_args, **_kwargs):
            self.llm_adapter = StubLLMAdapter(used=False, text="", error="disabled")

        def respond(self, **_kwargs):
            return {
                "problem": "The current lead strategy is Portfolio Rationalization.",
                "cause": "Strategy comparison ranked Portfolio Rationalization highest overall.",
                "impact": {
                    "top1_sku_share_percent": 21.88,
                    "top3_sku_share_percent": 47.55,
                },
                "recommended_decision": "Portfolio Rationalization",
                "expected_outcome": {
                    "expected_revenue_impact_pct": 2.0,
                    "risk_reduction_score": 2.35,
                },
                "supporting_metrics": {
                    "dominant_risk_driver": "sku_dependency_risk",
                    "ranked_strategies": [
                        {
                            "strategy_name": "Portfolio Rationalization",
                            "rank": 1,
                            "expected_revenue_impact_pct": 2.0,
                            "expected_margin_impact_pct": 3.6,
                            "probability_of_success": 0.84,
                            "risk_reduction_score": 2.35,
                        },
                        {
                            "strategy_name": "Concentration Risk Reduction Program",
                            "rank": 2,
                            "expected_revenue_impact_pct": 2.5,
                            "expected_margin_impact_pct": 2.0,
                            "probability_of_success": 0.862,
                            "risk_reduction_score": 3.9,
                        },
                    ],
                },
                "intent": {"name": "strategy_recommendation", "entities": {"follow_up_mode": "next_step_recommendation"}},
                "assumptions": {
                    "follow_up_mode": "next_step_recommendation",
                    "active_recommendation": "Portfolio Rationalization",
                },
                "tool_trace": [],
                "llm_used": False,
            }

        @staticmethod
        def version_signature():
            return {"agent": "hybrid_agent_v2"}

    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.TenantDataStateService",
        lambda db: StubStateService(),
    )
    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.HybridAgentService",
        lambda db: StubHybrid(),
    )

    response = AskResilyticsService(db=None).ask(
        company_id=1,
        user_id=2,
        user_role="executive",
        question="How do we execute Concentration Risk Reduction Program?",
        assumptions={},
    )

    assert response["recommended_decision"] == "Concentration Risk Reduction Program"
    assert response["expected_outcome"]["answer_contract"] == "named_strategy_execution"
    assert "Portfolio Rationalization" not in response["narrative"]
    assert "Why this strategy:" in response["narrative"]
    assert "What to do now:" in response["narrative"]
    assert "What to monitor:" in response["narrative"]


def test_ask_resilytics_forecast_trust_contract_answers_yes_or_no(monkeypatch):
    class StubStateService:
        def evaluate(self, *, company_id: int, module_key: str):
            _ = company_id, module_key
            return {
                "data_state": "live_data",
                "data_state_reason": "Live data available.",
                "data_state_next_action": "Review executive output.",
                "dataset_version_count": 1,
                "sales_row_count": 5100,
                "daily_revenue_points": 2172,
                "minimum_required_daily_points": 30,
            }

    class StubHybrid:
        def __init__(self, *_args, **_kwargs):
            self.llm_adapter = StubLLMAdapter(used=False, text="", error="disabled")

        def respond(self, **_kwargs):
            return {
                "problem": "The next 90-day revenue outlook is about $80,272.",
                "cause": "Forecast outputs are directional only right now.",
                "impact": {
                    "expected_total_revenue_3m": 80272.0,
                    "confidence_interval_3m": [64748.0, 100534.0],
                },
                "recommended_decision": "Portfolio Rationalization",
                "expected_outcome": {
                    "distribution_family": "lognormal",
                    "calibration_warning": "Backtest coverage metrics are missing or zero, so confidence must stay provisional.",
                },
                "supporting_metrics": {
                    "headline_metrics_ready": False,
                    "forecast_mean": 80272.0,
                    "output_confidence_label": "provisional",
                    "calibration_warning": "Backtest coverage metrics are missing or zero, so confidence must stay provisional.",
                },
                "intent": {"name": "forecast_request", "entities": {"follow_up_mode": "next_step_recommendation"}},
                "assumptions": {
                    "follow_up_mode": "next_step_recommendation",
                    "active_recommendation": "Portfolio Rationalization",
                },
                "tool_trace": [],
                "llm_used": False,
            }

        @staticmethod
        def version_signature():
            return {"agent": "hybrid_agent_v2"}

    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.TenantDataStateService",
        lambda db: StubStateService(),
    )
    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.HybridAgentService",
        lambda db: StubHybrid(),
    )

    response = AskResilyticsService(db=None).ask(
        company_id=1,
        user_id=2,
        user_role="executive",
        question="Should we trust this forecast enough to act? Why or why not?",
        assumptions={},
    )

    assert response["expected_outcome"]["answer_contract"] == "forecast_trust"
    assert response["key_finding"].startswith("No")
    assert "Trust verdict:" in response["narrative"]
    assert "Why:" in response["narrative"]
    assert "How to use it:" in response["narrative"]
    assert "What would make this yes:" in response["narrative"]
    assert "What to watch" not in response["narrative"]
    assert response["recommended_decision"].startswith("Use the forecast directionally")


def test_ask_resilytics_single_decision_contract_answers_with_one_move(monkeypatch):
    class StubStateService:
        def evaluate(self, *, company_id: int, module_key: str):
            _ = company_id, module_key
            return {
                "data_state": "live_data",
                "data_state_reason": "Live data available.",
                "data_state_next_action": "Review executive output.",
                "dataset_version_count": 1,
                "sales_row_count": 5100,
                "daily_revenue_points": 2172,
                "minimum_required_daily_points": 30,
            }

    class StubHybrid:
        def __init__(self, *_args, **_kwargs):
            self.llm_adapter = StubLLMAdapter(used=False, text="", error="disabled")

        def respond(self, **_kwargs):
            return {
                "problem": "The best current strategy is Portfolio Rationalization.",
                "cause": "Revenue Fragility Index is the strongest structural pressure in the current business.",
                "impact": {
                    "top1_sku_share_percent": 21.88,
                    "top3_sku_share_percent": 47.55,
                },
                "recommended_decision": "Portfolio Rationalization",
                "expected_outcome": {
                    "expected_revenue_impact_pct": 2.0,
                    "risk_reduction_score": 2.35,
                },
                "supporting_metrics": {
                    "dominant_risk_driver": "revenue_fragility_index",
                    "ranked_strategies": [
                        {
                            "strategy_name": "Portfolio Rationalization",
                            "rank": 1,
                            "expected_revenue_impact_pct": 2.0,
                            "expected_margin_impact_pct": 3.6,
                            "probability_of_success": 0.84,
                            "risk_reduction_score": 2.35,
                        }
                    ],
                },
                "intent": {"name": "strategy_recommendation", "entities": {"follow_up_mode": "next_step_recommendation"}},
                "assumptions": {
                    "follow_up_mode": "next_step_recommendation",
                    "active_recommendation": "Portfolio Rationalization",
                },
                "tool_trace": [],
                "llm_used": False,
            }

        @staticmethod
        def version_signature():
            return {"agent": "hybrid_agent_v2"}

    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.TenantDataStateService",
        lambda db: StubStateService(),
    )
    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.HybridAgentService",
        lambda db: StubHybrid(),
    )

    response = AskResilyticsService(db=None).ask(
        company_id=1,
        user_id=2,
        user_role="executive",
        question="What is the single most important decision leadership should take right now?",
        assumptions={},
    )

    assert response["expected_outcome"]["answer_contract"] == "single_decision"
    assert response["recommended_decision"] == "Portfolio Rationalization"
    assert response["key_finding"].startswith("The single most important decision is to pursue Portfolio Rationalization now.")
    assert "Recommended Decision: Portfolio Rationalization" in response["narrative"]
    assert "Why now:" in response["narrative"]
    assert "Open Decision Scenarios" not in response["narrative"]


def test_ask_resilytics_next_quarter_risk_contract_avoids_next_step_bleed(monkeypatch):
    class StubStateService:
        def evaluate(self, *, company_id: int, module_key: str):
            _ = company_id, module_key
            return {
                "data_state": "live_data",
                "data_state_reason": "Live data available.",
                "data_state_next_action": "Review executive output.",
                "dataset_version_count": 1,
                "sales_row_count": 5100,
                "daily_revenue_points": 2172,
                "minimum_required_daily_points": 30,
            }

    class StubHybrid:
        def __init__(self, *_args, **_kwargs):
            self.llm_adapter = StubLLMAdapter(used=False, text="", error="disabled")

        def respond(self, **_kwargs):
            return {
                "problem": "Your next step is to move on Portfolio Rationalization.",
                "cause": "Open Decision Scenarios to compare Portfolio Rationalization against the next best options.",
                "impact": {
                    "top1_sku_share_percent": 21.88,
                    "top3_sku_share_percent": 47.55,
                },
                "recommended_decision": "Portfolio Rationalization",
                "expected_outcome": {
                    "expected_revenue_impact_pct": 2.0,
                    "risk_reduction_score": 2.35,
                },
                "supporting_metrics": {
                    "dominant_risk_driver": "sku_dependency_risk",
                },
                "intent": {"name": "strategy_recommendation", "entities": {"follow_up_mode": "next_step_recommendation"}},
                "assumptions": {
                    "follow_up_mode": "next_step_recommendation",
                    "active_recommendation": "Portfolio Rationalization",
                },
                "tool_trace": [],
                "llm_used": False,
            }

        @staticmethod
        def version_signature():
            return {"agent": "hybrid_agent_v2"}

    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.TenantDataStateService",
        lambda db: StubStateService(),
    )
    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.HybridAgentService",
        lambda db: StubHybrid(),
    )

    response = AskResilyticsService(db=None).ask(
        company_id=1,
        user_id=2,
        user_role="executive",
        question="What is the biggest risk to next-quarter revenue?",
        assumptions={},
    )

    assert response["expected_outcome"]["answer_contract"] == "forecast_risk_diagnosis"
    assert response["key_finding"].startswith("The biggest risk to next quarter revenue is SKU concentration.")
    assert response["recommended_decision"].startswith("Reduce hero-SKU dependency")
    assert "Your next step is to move on" not in response["narrative"]
    assert "Portfolio Rationalization" not in response["narrative"]


def test_ask_resilytics_weekly_monitoring_contract_returns_kpis_not_recommendation_rehash(monkeypatch):
    class StubStateService:
        def evaluate(self, *, company_id: int, module_key: str):
            _ = company_id, module_key
            return {
                "data_state": "live_data",
                "data_state_reason": "Live data available.",
                "data_state_next_action": "Review executive output.",
                "dataset_version_count": 1,
                "sales_row_count": 5100,
                "daily_revenue_points": 2172,
                "minimum_required_daily_points": 30,
            }

    class StubHybrid:
        def __init__(self, *_args, **_kwargs):
            self.llm_adapter = StubLLMAdapter(used=False, text="", error="disabled")

        def respond(self, **_kwargs):
            return {
                "problem": "The best current strategy is Concentration Risk Reduction Program.",
                "cause": "SKU Dependency Risk is the strongest structural pressure in the current business.",
                "impact": {
                    "top1_sku_share_percent": 21.88,
                    "top3_sku_share_percent": 47.55,
                },
                "recommended_decision": "Concentration Risk Reduction Program",
                "expected_outcome": {
                    "expected_revenue_impact_pct": 2.5,
                    "risk_reduction_score": 3.9,
                },
                "supporting_metrics": {
                    "dominant_risk_driver": "sku_dependency_risk",
                    "ranked_strategies": [
                        {"strategy_name": "Concentration Risk Reduction Program", "rank": 1}
                    ],
                },
                "intent": {"name": "strategy_recommendation"},
                "tool_trace": [],
                "llm_used": False,
            }

        @staticmethod
        def version_signature():
            return {"agent": "hybrid_agent_v2"}

    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.TenantDataStateService",
        lambda db: StubStateService(),
    )
    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.HybridAgentService",
        lambda db: StubHybrid(),
    )

    response = AskResilyticsService(db=None).ask(
        company_id=1,
        user_id=2,
        user_role="executive",
        question="What should I monitor every week if we follow the lead strategy?",
        assumptions={},
    )

    assert response["expected_outcome"]["answer_contract"] == "weekly_monitoring"
    assert "What to monitor:" in response["narrative"]
    assert "Top-SKU share" in response["narrative"]
    assert "Margin stability" in response["narrative"]
    assert "Open Decision Scenarios" not in response["narrative"]


def test_ask_resilytics_ceo_paragraph_contract_avoids_chart_substitution(monkeypatch):
    class StubStateService:
        def evaluate(self, *, company_id: int, module_key: str):
            _ = company_id, module_key
            return {
                "data_state": "live_data",
                "data_state_reason": "Live data available.",
                "data_state_next_action": "Review executive output.",
                "dataset_version_count": 1,
                "sales_row_count": 5100,
                "daily_revenue_points": 2172,
                "minimum_required_daily_points": 30,
            }

    class StubHybrid:
        def __init__(self, *_args, **_kwargs):
            self.llm_adapter = StubLLMAdapter(used=False, text="", error="disabled")

        def respond(self, **_kwargs):
            return {
                "problem": "The best current strategy is Concentration Risk Reduction Program.",
                "cause": "SKU Dependency Risk is the strongest structural pressure in the current business.",
                "impact": {
                    "top1_sku_share_percent": 78.07,
                    "top3_sku_share_percent": 94.81,
                },
                "recommended_decision": "Concentration Risk Reduction Program",
                "expected_outcome": {
                    "expected_revenue_impact_pct": 2.5,
                    "risk_reduction_score": 3.9,
                },
                "supporting_metrics": {
                    "dominant_risk_driver": "sku_dependency_risk",
                    "ranked_strategies": [
                        {"strategy_name": "Concentration Risk Reduction Program", "rank": 1}
                    ],
                },
                "intent": {"name": "strategy_recommendation", "entities": {"follow_up_mode": "artifact_creation"}},
                "assumptions": {"follow_up_mode": "artifact_creation"},
                "tool_trace": [],
                "llm_used": False,
            }

        @staticmethod
        def version_signature():
            return {"agent": "hybrid_agent_v2"}

    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.TenantDataStateService",
        lambda db: StubStateService(),
    )
    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.HybridAgentService",
        lambda db: StubHybrid(),
    )

    response = AskResilyticsService(db=None).ask(
        company_id=1,
        user_id=2,
        user_role="executive",
        question="What would you tell the CEO in one paragraph?",
        assumptions={},
    )

    assert response["expected_outcome"]["answer_contract"] == "executive_ceo_brief"
    assert "```mermaid" not in response["narrative"]
    assert "| Strategy |" not in response["narrative"]
    assert "\n" not in response["narrative"]
    assert "Concentration Risk Reduction Program" in response["narrative"]


def test_ask_resilytics_board_summary_contract_returns_five_lines(monkeypatch):
    class StubStateService:
        def evaluate(self, *, company_id: int, module_key: str):
            _ = company_id, module_key
            return {
                "data_state": "live_data",
                "data_state_reason": "Live data available.",
                "data_state_next_action": "Review executive output.",
                "dataset_version_count": 1,
                "sales_row_count": 5100,
                "daily_revenue_points": 2172,
                "minimum_required_daily_points": 30,
            }

    class StubHybrid:
        def __init__(self, *_args, **_kwargs):
            self.llm_adapter = StubLLMAdapter(used=False, text="", error="disabled")

        def respond(self, **_kwargs):
            return {
                "problem": "The best current strategy is Concentration Risk Reduction Program.",
                "cause": "SKU Dependency Risk is the strongest structural pressure in the current business.",
                "impact": {"top1_sku_share_percent": 78.07},
                "recommended_decision": "Concentration Risk Reduction Program",
                "expected_outcome": {"expected_revenue_impact_pct": 2.5},
                "supporting_metrics": {"dominant_risk_driver": "sku_dependency_risk"},
                "intent": {"name": "strategy_recommendation", "entities": {"follow_up_mode": "artifact_creation"}},
                "assumptions": {"follow_up_mode": "artifact_creation"},
                "tool_trace": [],
                "llm_used": False,
            }

        @staticmethod
        def version_signature():
            return {"agent": "hybrid_agent_v2"}

    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.TenantDataStateService",
        lambda db: StubStateService(),
    )
    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.HybridAgentService",
        lambda db: StubHybrid(),
    )

    response = AskResilyticsService(db=None).ask(
        company_id=1,
        user_id=2,
        user_role="executive",
        question="Give me a board-ready summary in 5 lines.",
        assumptions={},
    )

    assert response["expected_outcome"]["answer_contract"] == "executive_board_brief"
    assert "```mermaid" not in response["narrative"]
    assert "| Strategy |" not in response["narrative"]
    assert len(response["narrative"].splitlines()) == 5


def test_ask_resilytics_plain_executive_language_contract_avoids_dashboard_tone(monkeypatch):
    class StubStateService:
        def evaluate(self, *, company_id: int, module_key: str):
            _ = company_id, module_key
            return {
                "data_state": "live_data",
                "data_state_reason": "Live data available.",
                "data_state_next_action": "Review executive output.",
                "dataset_version_count": 1,
                "sales_row_count": 5100,
                "daily_revenue_points": 2172,
                "minimum_required_daily_points": 30,
            }

    class StubHybrid:
        def __init__(self, *_args, **_kwargs):
            self.llm_adapter = StubLLMAdapter(used=False, text="", error="disabled")

        def respond(self, **_kwargs):
            return {
                "problem": "The biggest current business risk is Revenue Fragility Index.",
                "cause": "Revenue Fragility Index is the clearest structural pressure in the business and should anchor the next executive decision.",
                "impact": {
                    "top1_sku_share_percent": 78.07,
                    "top3_sku_share_percent": 94.81,
                },
                "recommended_decision": "Concentration Risk Reduction Program",
                "expected_outcome": {"projected_downside_reduction_pct": 29.38},
                "supporting_metrics": {"dominant_risk_driver": "sku_dependency_risk"},
                "intent": {"name": "business_health_diagnosis"},
                "tool_trace": [],
                "llm_used": False,
            }

        @staticmethod
        def version_signature():
            return {"agent": "hybrid_agent_v2"}

    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.TenantDataStateService",
        lambda db: StubStateService(),
    )
    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.HybridAgentService",
        lambda db: StubHybrid(),
    )

    response = AskResilyticsService(db=None).ask(
        company_id=1,
        user_id=2,
        user_role="executive",
        question="Explain the current business problem in plain executive language.",
        assumptions={},
    )

    assert response["expected_outcome"]["answer_contract"] == "executive_plain_english"
    assert "Revenue Fragility Index is the clearest structural pressure" not in response["narrative"]
    assert "Concentration Risk Reduction Program" in response["narrative"]
    assert "dashboard" not in response["narrative"].lower()


def test_ask_resilytics_explain_recommendation_uses_active_strategy_not_top_ranked(monkeypatch):
    class StubStateService:
        def evaluate(self, *, company_id: int, module_key: str):
            _ = company_id, module_key
            return {
                "data_state": "live_data",
                "data_state_reason": "Live data available.",
                "data_state_next_action": "Review executive output.",
                "dataset_version_count": 1,
                "sales_row_count": 5100,
                "daily_revenue_points": 1461,
                "minimum_required_daily_points": 30,
            }

    class StubHybrid:
        def __init__(self, *_args, **_kwargs):
            self.llm_adapter = StubLLMAdapter(used=False, text="", error="disabled")

        def respond(self, **_kwargs):
            return {
                "problem": "Strategy ranking is available for the requested scenario.",
                "cause": "Deterministic scenario scoring and risk-adjusted optimization were applied.",
                "impact": {},
                "recommended_decision": "Balanced Growth And Mix Optimization",
                "expected_outcome": {
                    "probability_of_success": 0.74,
                    "expected_revenue_impact_pct": 4.2,
                    "risk_reduction_score": 5.4,
                },
                "confidence_level": "medium",
                "supporting_metrics": {
                    "dominant_risk_driver": "sku_dependency_risk",
                    "ranked_strategies": [
                        {
                            "strategy_name": "Balanced Growth And Mix Optimization",
                            "rank": 1,
                            "expected_revenue_impact_pct": 4.2,
                            "risk_reduction_score": 5.4,
                            "probability_of_success": 0.74,
                        },
                        {
                            "strategy_name": "Operational Volatility Compression",
                            "rank": 2,
                            "expected_revenue_impact_pct": 2.0,
                            "risk_reduction_score": 7.1,
                            "probability_of_success": 0.8,
                        },
                    ],
                },
                "intent": {"name": "strategy_recommendation", "entities": {"follow_up_mode": "explain_recommendation"}},
                "assumptions": {
                    "follow_up_mode": "explain_recommendation",
                    "active_recommendation": "Operational Volatility Compression",
                },
                "tool_trace": [],
                "llm_used": False,
            }

        @staticmethod
        def version_signature():
            return {"agent": "hybrid_agent_v2"}

    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.TenantDataStateService",
        lambda db: StubStateService(),
    )
    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.HybridAgentService",
        lambda db: StubHybrid(),
    )

    response = AskResilyticsService(db=None).ask(
        company_id=1,
        user_id=2,
        user_role="executive",
        question="Why that strategy?",
        assumptions={"active_recommendation": "Operational Volatility Compression"},
    )

    assert response["recommended_decision"] == "Balanced Growth And Mix Optimization"
    assert response["key_finding"].startswith("Operational Volatility Compression is recommended because")
    assert "Operational Volatility Compression is projected to improve revenue by 2.0%" in response["potential_impact"]


def test_ask_resilytics_preserves_llm_narrative_when_available(monkeypatch):
    class StubStateService:
        def evaluate(self, *, company_id: int, module_key: str):
            _ = company_id, module_key
            return {
                "data_state": "live_data",
                "data_state_reason": "Live data available.",
                "data_state_next_action": "Review executive output.",
                "dataset_version_count": 1,
                "sales_row_count": 5100,
                "daily_revenue_points": 1461,
                "minimum_required_daily_points": 30,
            }

    class StubHybrid:
        def __init__(self, *_args, **_kwargs):
            pass

        def respond(self, **_kwargs):
            return {
                "problem": "Business performance is currently constrained by SKU concentration risk.",
                "cause": "SKU Dependency Risk is the strongest structural pressure in the current business.",
                "impact": {"top1_sku_share_percent": 29.97},
                "recommended_decision": "Reduce Hero SKU dependency via cross-sell bundles and portfolio mix expansion.",
                "expected_outcome": {"top_driver": "SKU Dependency Risk"},
                "confidence_level": "high",
                "supporting_metrics": {"dominant_risk_driver": "sku_dependency_risk"},
                "intent": {"name": "strategy_recommendation"},
                "tool_trace": [],
                "llm_used": True,
                "llm": {"used": True, "provider": "gemini", "model": "gemini-1.5-flash", "error": None, "circuit": {"state": "closed"}},
                "narrative": "LLM executive narrative preserved.",
                "mode": "llm_narrated",
            }

        @staticmethod
        def version_signature():
            return {"agent": "hybrid_agent_v2"}

    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.TenantDataStateService",
        lambda db: StubStateService(),
    )
    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.HybridAgentService",
        lambda db: StubHybrid(),
    )

    response = AskResilyticsService(db=None).ask(
        company_id=1,
        user_id=2,
        user_role="executive",
        question="What should we do now?",
        assumptions={},
    )

    assert response["llm_used"] is True
    assert response["narrative"] == "LLM executive narrative preserved."


def test_ask_resilytics_wrapper_llm_narrates_final_contract(monkeypatch):
    class StubStateService:
        def evaluate(self, *, company_id: int, module_key: str):
            _ = company_id, module_key
            return {
                "data_state": "live_data",
                "data_state_reason": "Live data available.",
                "data_state_next_action": "Review executive output.",
                "dataset_version_count": 1,
                "sales_row_count": 5100,
                "daily_revenue_points": 1461,
                "minimum_required_daily_points": 30,
            }

    class StubHybrid:
        def __init__(self, *_args, **_kwargs):
            self.llm_adapter = StubLLMAdapter(used=True, text="Premium wrapper executive narrative.")

        def respond(self, **_kwargs):
            return {
                "problem": "Business performance is currently constrained by SKU concentration risk.",
                "cause": "SKU Dependency Risk is the strongest structural pressure in the current business.",
                "impact": {"top1_sku_share_percent": 29.97},
                "recommended_decision": "Reduce Hero SKU dependency via cross-sell bundles and portfolio mix expansion.",
                "expected_outcome": {"top_driver": "SKU Dependency Risk"},
                "confidence_level": "high",
                "supporting_metrics": {"dominant_risk_driver": "sku_dependency_risk"},
                "intent": {"name": "strategy_recommendation"},
                "tool_trace": [],
                "llm_used": False,
            }

        @staticmethod
        def version_signature():
            return {"agent": "hybrid_agent_v2"}

    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.TenantDataStateService",
        lambda db: StubStateService(),
    )
    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.HybridAgentService",
        lambda db: StubHybrid(),
    )

    response = AskResilyticsService(db=None).ask(
        company_id=1,
        user_id=2,
        user_role="executive",
        question="What should we do now?",
        assumptions={},
    )

    assert response["llm_used"] is True
    assert response["narrative"] == "Premium wrapper executive narrative."
    assert response["llm"]["used"] is True
    assert response["llm"]["stage"] == "ask_resilytics_final_contract"


def test_ask_resilytics_graph_request_returns_deterministic_artifact(monkeypatch):
    class StubStateService:
        def evaluate(self, *, company_id: int, module_key: str):
            _ = company_id, module_key
            return {
                "data_state": "live_data",
                "data_state_reason": "Live data available.",
                "data_state_next_action": "Review executive output.",
                "dataset_version_count": 1,
                "sales_row_count": 5100,
                "daily_revenue_points": 1461,
                "minimum_required_daily_points": 30,
            }

    class StubHybrid:
        def __init__(self, *_args, **_kwargs):
            self.llm_adapter = StubLLMAdapter(used=True, text="Should not be used for artifact generation.")

        def respond(self, **_kwargs):
            return {
                "problem": "Business performance is currently constrained by SKU concentration risk.",
                "cause": "SKU Dependency Risk is the strongest structural pressure in the current business.",
                "impact": {
                    "top1_sku_share_percent": 29.97,
                    "top3_sku_share_percent": 76.83,
                },
                "recommended_decision": "Reduce Hero SKU dependency via cross-sell bundles and portfolio mix expansion.",
                "expected_outcome": {
                    "top_driver": "SKU Dependency Risk",
                    "confidence": 1.0,
                },
                "confidence_level": "high",
                "supporting_metrics": {
                    "dominant_risk_driver": "sku_dependency_risk",
                    "revenue_fragility_index": 41.8496,
                    "business_health_score": 54.3835,
                    "top1_sku_share_percent": 29.97,
                    "top3_sku_share_percent": 76.83,
                },
                "intent": {"name": "risk_driver_analysis", "entities": {"follow_up_mode": "artifact_creation"}},
                "assumptions": {"follow_up_mode": "artifact_creation"},
                "tool_trace": [],
                "llm_used": False,
            }

        @staticmethod
        def version_signature():
            return {"agent": "hybrid_agent_v2"}

    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.TenantDataStateService",
        lambda db: StubStateService(),
    )
    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.HybridAgentService",
        lambda db: StubHybrid(),
    )

    response = AskResilyticsService(db=None).ask(
        company_id=1,
        user_id=2,
        user_role="executive",
        question="Can you create a graph to explain this?",
        assumptions={"follow_up_mode": "artifact_creation"},
    )

    assert response["expected_outcome"]["answer_contract"] == "artifact_chart"
    assert "```mermaid" in response["narrative"]
    assert "Revenue Concentration" in response["narrative"]
    assert response["expected_outcome"]["confidence"] == "High"


def test_ask_resilytics_manager_report_uses_deterministic_brief(monkeypatch):
    class StubStateService:
        def evaluate(self, *, company_id: int, module_key: str):
            _ = company_id, module_key
            return {
                "data_state": "live_data",
                "data_state_reason": "Live data available.",
                "data_state_next_action": "Review executive output.",
                "dataset_version_count": 1,
                "sales_row_count": 5100,
                "daily_revenue_points": 1461,
                "minimum_required_daily_points": 30,
            }

    class StubHybrid:
        def __init__(self, *_args, **_kwargs):
            self.llm_adapter = StubLLMAdapter(used=True, text="Should not be used for manager report artifact generation.")

        def respond(self, **_kwargs):
            return {
                "problem": "Business performance is currently constrained by SKU concentration risk.",
                "cause": "The leading structural pressure is SKU Dependency Risk.",
                "impact": {"top1_sku_share_percent": 29.97},
                "recommended_decision": "Reduce Hero SKU dependency via cross-sell bundles and portfolio mix expansion.",
                "expected_outcome": {"projected_downside_reduction_pct": 16.23},
                "confidence_level": "high",
                "supporting_metrics": {"dominant_risk_driver": "sku_dependency_risk"},
                "intent": {"name": "strategy_recommendation", "entities": {"follow_up_mode": "artifact_creation"}},
                "assumptions": {"follow_up_mode": "artifact_creation"},
                "tool_trace": [],
                "llm_used": False,
            }

        @staticmethod
        def version_signature():
            return {"agent": "hybrid_agent_v2"}

    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.TenantDataStateService",
        lambda db: StubStateService(),
    )
    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.HybridAgentService",
        lambda db: StubHybrid(),
    )

    response = AskResilyticsService(db=None).ask(
        company_id=1,
        user_id=2,
        user_role="executive",
        question="Can you create a report for my manager?",
        assumptions={"follow_up_mode": "artifact_creation"},
    )

    assert response["expected_outcome"]["answer_contract"] == "artifact_report"
    assert "**Manager Brief**" in response["narrative"]
    assert "Recommended action" in response["narrative"]
    assert "Forecast outputs are directional only right now" not in response["narrative"]
    assert "modeled" in response["narrative"].lower()


def test_ask_resilytics_generic_graph_with_ranked_strategies_prefers_business_state_artifact(monkeypatch):
    class StubStateService:
        def evaluate(self, *, company_id: int, module_key: str):
            _ = company_id, module_key
            return {
                "data_state": "live_data",
                "data_state_reason": "Live data available.",
                "data_state_next_action": "Review executive output.",
                "dataset_version_count": 1,
                "sales_row_count": 5100,
                "daily_revenue_points": 1461,
                "minimum_required_daily_points": 30,
            }

    class StubHybrid:
        def __init__(self, *_args, **_kwargs):
            self.llm_adapter = StubLLMAdapter(used=False, text="", error="disabled")

        def respond(self, **_kwargs):
            return {
                "problem": "The best current strategy is Concentration Risk Reduction Program.",
                "cause": "SKU Dependency Risk is the strongest structural pressure in the current business.",
                "impact": {
                    "top1_sku_share_percent": 78.07,
                    "top3_sku_share_percent": 94.81,
                },
                "recommended_decision": "Concentration Risk Reduction Program",
                "expected_outcome": {
                    "expected_revenue_impact_pct": 2.5,
                    "risk_reduction_score": 3.9,
                },
                "supporting_metrics": {
                    "dominant_risk_driver": "sku_dependency_risk",
                    "ranked_strategies": [
                        {"strategy_name": "Concentration Risk Reduction Program", "expected_revenue_impact_pct": 2.5, "risk_reduction_score": 3.9, "probability_of_success": 0.861},
                        {"strategy_name": "Operational Volatility Compression", "expected_revenue_impact_pct": 2.0, "risk_reduction_score": 2.1, "probability_of_success": 0.851},
                    ],
                },
                "intent": {"name": "strategy_recommendation", "entities": {"follow_up_mode": "artifact_creation"}},
                "assumptions": {"follow_up_mode": "artifact_creation"},
                "tool_trace": [],
                "llm_used": False,
            }

        @staticmethod
        def version_signature():
            return {"agent": "hybrid_agent_v2"}

    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.TenantDataStateService",
        lambda db: StubStateService(),
    )
    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.HybridAgentService",
        lambda db: StubHybrid(),
    )

    response = AskResilyticsService(db=None).ask(
        company_id=1,
        user_id=2,
        user_role="executive",
        question="Create a graph",
        assumptions={"follow_up_mode": "artifact_creation"},
    )

    assert response["expected_outcome"]["answer_contract"] == "artifact_chart"
    assert "Revenue Concentration" in response["narrative"]
    assert "Top Strategy Tradeoffs" not in response["narrative"]


def test_ask_resilytics_next_step_followup_uses_active_result_snapshot(monkeypatch):
    class StubStateService:
        def evaluate(self, *, company_id: int, module_key: str):
            _ = company_id, module_key
            return {
                "data_state": "live_data",
                "data_state_reason": "Live data available.",
                "data_state_next_action": "Review executive output.",
                "dataset_version_count": 1,
                "sales_row_count": 5100,
                "daily_revenue_points": 1461,
                "minimum_required_daily_points": 30,
            }

    class StubHybrid:
        def __init__(self, *_args, **_kwargs):
            self.llm_adapter = StubLLMAdapter(used=False, text="", error="disabled")

        def respond(self, **_kwargs):
            return {
                "problem": "Business performance is currently constrained by SKU concentration risk.",
                "cause": "SKU Dependency Risk is the strongest structural pressure in the current business.",
                "impact": {"top1_sku_share_percent": 29.97},
                "recommended_decision": "Mitigation: SKU Diversification Program",
                "expected_outcome": {"top_driver": "SKU Dependency Risk"},
                "confidence_level": "high",
                "supporting_metrics": {"dominant_risk_driver": "sku_dependency_risk"},
                "intent": {"name": "strategy_recommendation", "entities": {"follow_up_mode": "next_step_recommendation"}},
                "assumptions": {
                    "follow_up_mode": "next_step_recommendation",
                    "active_recommendation": "Mitigation: Portfolio Diversification",
                    "active_result_snapshot": {
                        "key_finding": "A 10% customer churn shock creates material downside exposure.",
                        "main_drivers": ["SKU Dependency Risk", "Mitigation: Portfolio Diversification offers the strongest deterministic improvement path"],
                        "potential_impact": "Customer churn leaves downside elevated at 47.0%, while Mitigation: Portfolio Diversification is projected to recover about 4.25% of revenue.",
                        "strategic_insight": "Even though the trigger is customer churn, the deterministic model shows that SKU Dependency Risk is the main structural amplifier of downside, so Mitigation: Portfolio Diversification is the strongest mitigation.",
                        "recommended_next_step": {
                            "label": "Open Decision Scenarios",
                            "path": "/dashboard/decision-scenarios",
                            "reason": "Open Decision Scenarios to compare Mitigation: Portfolio Diversification against the next best deterministic options before committing execution.",
                        },
                        "cause": "Customer churn ultimately concentrates downside through SKU Dependency Risk, so the risk does not stay isolated to the original trigger alone.",
                        "recommended_decision": "Mitigation: Portfolio Diversification",
                        "expected_outcome": {
                            "probability_of_success": 0.674,
                            "expected_revenue_recovery_pct": 4.25,
                        },
                    },
                },
                "tool_trace": [],
                "llm_used": False,
            }

        @staticmethod
        def version_signature():
            return {"agent": "hybrid_agent_v2"}

    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.TenantDataStateService",
        lambda db: StubStateService(),
    )
    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.HybridAgentService",
        lambda db: StubHybrid(),
    )

    response = AskResilyticsService(db=None).ask(
        company_id=1,
        user_id=2,
        user_role="executive",
        question="What is my next step?",
        assumptions={
            "follow_up_mode": "next_step_recommendation",
            "active_recommendation": "Mitigation: Portfolio Diversification",
        },
    )

    assert response["recommended_decision"] == "Mitigation: Portfolio Diversification"
    assert "Portfolio Diversification" in response["key_finding"]
    assert response["recommended_next_step"]["label"] == "Compare deterministic options"
    assert "SKU Diversification Program" not in response["narrative"]


def test_ask_resilytics_graph_uses_active_snapshot_for_context(monkeypatch):
    class StubStateService:
        def evaluate(self, *, company_id: int, module_key: str):
            _ = company_id, module_key
            return {
                "data_state": "live_data",
                "data_state_reason": "Live data available.",
                "data_state_next_action": "Review executive output.",
                "dataset_version_count": 1,
                "sales_row_count": 5100,
                "daily_revenue_points": 1461,
                "minimum_required_daily_points": 30,
            }

    class StubHybrid:
        def __init__(self, *_args, **_kwargs):
            self.llm_adapter = StubLLMAdapter(used=False, text="", error="disabled")

        def respond(self, **_kwargs):
            return {
                "problem": "Business performance is currently constrained by SKU concentration risk.",
                "cause": "SKU Dependency Risk is the strongest structural pressure in the current business.",
                "impact": {"top1_sku_share_percent": 29.97},
                "recommended_decision": "Mitigation: SKU Diversification Program",
                "expected_outcome": {"top_driver": "SKU Dependency Risk"},
                "confidence_level": "high",
                "supporting_metrics": {"dominant_risk_driver": "sku_dependency_risk"},
                "intent": {"name": "strategy_recommendation", "entities": {"follow_up_mode": "artifact_creation"}},
                "assumptions": {
                    "follow_up_mode": "artifact_creation",
                    "active_result_snapshot": {
                        "key_finding": "A 10% customer churn shock creates material downside exposure.",
                        "main_drivers": ["SKU Dependency Risk"],
                        "recommended_decision": "Mitigation: Portfolio Diversification",
                        "recommended_next_step": {
                            "label": "Open Decision Scenarios",
                            "path": "/dashboard/decision-scenarios",
                            "reason": "Open Decision Scenarios to compare Mitigation: Portfolio Diversification against the next best deterministic options before committing execution.",
                        },
                        "supporting_metrics": {
                            "top1_sku_share_percent": 29.97,
                        },
                        "impact": {
                            "top1_sku_share_percent": 29.97,
                        },
                    },
                },
                "tool_trace": [],
                "llm_used": False,
            }

        @staticmethod
        def version_signature():
            return {"agent": "hybrid_agent_v2"}

    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.TenantDataStateService",
        lambda db: StubStateService(),
    )
    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.HybridAgentService",
        lambda db: StubHybrid(),
    )

    response = AskResilyticsService(db=None).ask(
        company_id=1,
        user_id=2,
        user_role="executive",
        question="Create a graph",
        assumptions={"follow_up_mode": "artifact_creation"},
    )

    assert "\"Remaining SKU Mix\"" in response["narrative"]


def test_ask_resilytics_manager_report_uses_active_snapshot_for_context(monkeypatch):
    class StubStateService:
        def evaluate(self, *, company_id: int, module_key: str):
            _ = company_id, module_key
            return {
                "data_state": "live_data",
                "data_state_reason": "Live data available.",
                "data_state_next_action": "Review executive output.",
                "dataset_version_count": 1,
                "sales_row_count": 5100,
                "daily_revenue_points": 1461,
                "minimum_required_daily_points": 30,
            }

    class StubHybrid:
        def __init__(self, *_args, **_kwargs):
            self.llm_adapter = StubLLMAdapter(used=False, text="", error="disabled")

        def respond(self, **_kwargs):
            return {
                "problem": "Business performance is currently constrained by SKU concentration risk.",
                "cause": "The leading structural pressure is SKU Dependency Risk.",
                "impact": {"top1_sku_share_percent": 29.97},
                "recommended_decision": "Reduce Hero SKU dependency via cross-sell bundles and portfolio mix expansion.",
                "expected_outcome": {"top_driver": "SKU Dependency Risk"},
                "confidence_level": "high",
                "supporting_metrics": {
                    "dominant_risk_driver": "sku_dependency_risk",
                    "ranked_strategies": [
                        {
                            "strategy_name": "Mitigation: SKU Diversification Program",
                            "expected_revenue_impact_pct": 2.8,
                            "risk_reduction_score": 4.1,
                            "probability_of_success": 0.805,
                        }
                    ],
                },
                "intent": {"name": "strategy_recommendation", "entities": {"follow_up_mode": "artifact_creation"}},
                "assumptions": {
                    "follow_up_mode": "artifact_creation",
                    "active_result_snapshot": {
                        "key_finding": "A 10% customer churn shock creates material downside exposure.",
                        "cause": "Customer churn ultimately concentrates downside through SKU Dependency Risk, so the risk does not stay isolated to the original trigger alone.",
                        "recommended_decision": "Mitigation: Portfolio Diversification",
                        "potential_impact": "Customer churn leaves downside elevated at 46.0%, while Mitigation: Portfolio Diversification is projected to recover about 4.29% of revenue and roughly 176 BPS of margin.",
                        "recommended_next_step": {
                            "label": "Open Decision Scenarios",
                            "path": "/dashboard/decision-scenarios",
                            "reason": "Open Decision Scenarios to compare Mitigation: Portfolio Diversification against the next best deterministic options before committing execution.",
                        },
                    },
                },
                "tool_trace": [],
                "llm_used": False,
            }

        @staticmethod
        def version_signature():
            return {"agent": "hybrid_agent_v2"}

    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.TenantDataStateService",
        lambda db: StubStateService(),
    )
    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.HybridAgentService",
        lambda db: StubHybrid(),
    )

    response = AskResilyticsService(db=None).ask(
        company_id=1,
        user_id=2,
        user_role="executive",
        question="Create report for my manager",
        assumptions={"follow_up_mode": "artifact_creation"},
    )

    assert "**Manager Brief**" in response["narrative"]
    assert "A 10% customer churn shock creates material downside exposure." in response["narrative"]
    assert "Mitigation: Portfolio Diversification" in response["narrative"]
    assert "| Strategy |" not in response["narrative"]


def test_ask_resilytics_graph_splits_units_for_scenario_snapshot(monkeypatch):
    class StubStateService:
        def evaluate(self, *, company_id: int, module_key: str):
            _ = company_id, module_key
            return {
                "data_state": "live_data",
                "data_state_reason": "Live data available.",
                "data_state_next_action": "Review executive output.",
                "dataset_version_count": 1,
                "sales_row_count": 5100,
                "daily_revenue_points": 1461,
                "minimum_required_daily_points": 30,
            }

    class StubHybrid:
        def __init__(self, *_args, **_kwargs):
            self.llm_adapter = StubLLMAdapter(used=False, text="", error="disabled")

        def respond(self, **_kwargs):
            return {
                "problem": "Business performance is currently constrained by SKU concentration risk.",
                "cause": "The leading structural pressure is SKU Dependency Risk.",
                "impact": {"top1_sku_share_percent": 29.97},
                "recommended_decision": "Mitigation: SKU Diversification Program",
                "expected_outcome": {"top_driver": "SKU Dependency Risk"},
                "confidence_level": "high",
                "supporting_metrics": {"dominant_risk_driver": "sku_dependency_risk"},
                "intent": {"name": "strategy_recommendation", "entities": {"follow_up_mode": "artifact_creation"}},
                "assumptions": {
                    "follow_up_mode": "artifact_creation",
                    "active_result_snapshot": {
                        "question": "What happens if customer churn rises 10%?",
                        "key_finding": "A 10% customer churn shock creates material downside exposure.",
                        "strategic_insight": "Even though the trigger is customer churn, the deterministic model shows that SKU Dependency Risk is the main structural amplifier of downside, so Mitigation: Portfolio Diversification is the strongest mitigation.",
                        "recommended_decision": "Mitigation: Portfolio Diversification",
                        "recommended_next_step": {
                            "label": "Open Decision Scenarios",
                            "path": "/dashboard/decision-scenarios",
                            "reason": "Open Decision Scenarios to compare Mitigation: Portfolio Diversification against the next best deterministic options before committing execution.",
                        },
                        "expected_outcome": {
                            "expected_revenue_recovery_pct": 4.29,
                            "expected_margin_recovery_bps": 176,
                        },
                        "impact": {
                            "downside_probability": "46.0%",
                            "top1_sku_share_percent": "29.97%",
                            "top3_sku_share_percent": "76.83%",
                        },
                    },
                },
                "tool_trace": [],
                "llm_used": False,
            }

        @staticmethod
        def version_signature():
            return {"agent": "hybrid_agent_v2"}

    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.TenantDataStateService",
        lambda db: StubStateService(),
    )
    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.HybridAgentService",
        lambda db: StubHybrid(),
    )

    response = AskResilyticsService(db=None).ask(
        company_id=1,
        user_id=2,
        user_role="executive",
        question="Create a graph",
        assumptions={"follow_up_mode": "artifact_creation"},
    )

    assert "xychart-beta" in response["narrative"]
    assert "pie title Revenue Concentration" in response["narrative"]
    assert "| Margin Recovery | 176 BPS |" in response["narrative"]
    assert "Margin Recovery (BPS)" not in response["narrative"]


def test_ask_resilytics_monthly_revenue_trend_graph_uses_monthly_data(monkeypatch):
    class StubStateService:
        def evaluate(self, *, company_id: int, module_key: str):
            _ = company_id, module_key
            return {
                "data_state": "live_data",
                "data_state_reason": "Live data available.",
                "data_state_next_action": "Review executive output.",
                "dataset_version_count": 1,
                "sales_row_count": 5100,
                "daily_revenue_points": 1461,
                "minimum_required_daily_points": 30,
            }

    class StubHybrid:
        def __init__(self, *_args, **_kwargs):
            self.llm_adapter = StubLLMAdapter(used=False, text="", error="disabled")

        def respond(self, **_kwargs):
            return {
                "problem": "Forward revenue outlook has been generated for the next 90 days.",
                "cause": "Calibrated forecasting used recent revenue history and distribution diagnostics.",
                "impact": {"expected_total_revenue_3m": 1_880_000.0, "downside_probability_3m": 0.0},
                "recommended_decision": "Use the downside probability and confidence interval to pressure-test near-term execution plans.",
                "expected_outcome": {"distribution_family": "Student T"},
                "confidence_level": "medium",
                "supporting_metrics": {"forecast_mean": 1_880_000.0},
                "intent": {"name": "forecast_request", "entities": {"follow_up_mode": "artifact_creation"}},
                "assumptions": {"follow_up_mode": "artifact_creation", "active_intent": "forecast_request"},
                "tool_trace": [],
                "llm_used": False,
                "meta": {"company_id": 1},
            }

        @staticmethod
        def version_signature():
            return {"agent": "hybrid_agent_v2"}

    class StubKPIEngine:
        def __init__(self, _db):
            pass

        def monthly_trend(self, *, company_id: int, year=None, as_of_date=None):
            _ = company_id, year, as_of_date
            return [
                {"year": 2025, "month": 10, "revenue": 145000.0, "orders": 120},
                {"year": 2025, "month": 11, "revenue": 151500.0, "orders": 126},
                {"year": 2025, "month": 12, "revenue": 148200.0, "orders": 124},
            ]

    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.TenantDataStateService",
        lambda db: StubStateService(),
    )
    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.HybridAgentService",
        lambda db: StubHybrid(),
    )
    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.KPIEngine",
        StubKPIEngine,
    )

    response = AskResilyticsService(db=None).ask(
        company_id=1,
        user_id=2,
        user_role="executive",
        question="Show monthly revenue trend as a bar chart",
        assumptions={"follow_up_mode": "artifact_creation", "active_intent": "forecast_request"},
    )

    assert "Monthly Revenue Trend" in response["narrative"]
    assert "2025-10" in response["narrative"]
    assert "Top Strategy Tradeoffs" not in response["narrative"]
    assert "Revenue Concentration" not in response["narrative"]
    assert "latest month is" in response["narrative"].lower()


def test_ask_resilytics_wrapper_llm_does_not_override_next_step_followup(monkeypatch):
    class StubStateService:
        def evaluate(self, *, company_id: int, module_key: str):
            _ = company_id, module_key
            return {
                "data_state": "live_data",
                "data_state_reason": "Live data available.",
                "data_state_next_action": "Review executive output.",
                "dataset_version_count": 1,
                "sales_row_count": 5100,
                "daily_revenue_points": 1461,
                "minimum_required_daily_points": 30,
            }

    class StubHybrid:
        def __init__(self, *_args, **_kwargs):
            self.llm_adapter = StubLLMAdapter(used=True, text="This LLM text should not replace the deterministic next-step summary.", error=None)

        def respond(self, **_kwargs):
            return {
                "problem": "Business performance is currently constrained by SKU concentration risk.",
                "cause": "SKU Dependency Risk is the strongest structural pressure in the current business.",
                "impact": {"top1_sku_share_percent": 29.97},
                "recommended_decision": "Mitigation: SKU Diversification Program",
                "expected_outcome": {"top_driver": "SKU Dependency Risk"},
                "confidence_level": "high",
                "supporting_metrics": {"dominant_risk_driver": "sku_dependency_risk"},
                "intent": {"name": "strategy_recommendation", "entities": {"follow_up_mode": "next_step_recommendation"}},
                "assumptions": {
                    "follow_up_mode": "next_step_recommendation",
                    "active_result_snapshot": {
                        "key_finding": "A 10% customer churn shock creates material downside exposure.",
                        "cause": "Customer churn ultimately concentrates downside through SKU Dependency Risk, so the risk does not stay isolated to the original trigger alone.",
                        "recommended_decision": "Mitigation: Portfolio Diversification",
                        "potential_impact": "Customer churn leaves downside elevated at 46.2%, while Mitigation: Portfolio Diversification is projected to recover about 3.52% of revenue and roughly 184 BPS of margin.",
                        "recommended_next_step": {
                            "label": "Open Decision Scenarios",
                            "path": "/dashboard/decision-scenarios",
                            "reason": "Open Decision Scenarios to compare Mitigation: Portfolio Diversification against the next best deterministic options before committing execution.",
                        },
                    },
                },
                "tool_trace": [],
                "llm_used": False,
            }

        @staticmethod
        def version_signature():
            return {"agent": "hybrid_agent_v2"}

    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.TenantDataStateService",
        lambda db: StubStateService(),
    )
    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.HybridAgentService",
        lambda db: StubHybrid(),
    )

    response = AskResilyticsService(db=None).ask(
        company_id=1,
        user_id=2,
        user_role="executive",
        question="What is my next step?",
        assumptions={"follow_up_mode": "next_step_recommendation"},
    )

    assert "This LLM text should not replace" not in response["narrative"]
    assert "Mitigation: Portfolio Diversification" in response["narrative"]


def test_ask_resilytics_wrapper_llm_payload_strips_route_paths(monkeypatch):
    captured_payload = {}

    class CapturingLLMAdapter(StubLLMAdapter):
        def __init__(self):
            super().__init__(used=True, text="Queued answer.")

        def narrate_response(self, *, question: str, response_style: str, structured_payload, history=None):  # noqa: ANN001
            _ = question, response_style, history
            captured_payload.update(structured_payload)
            return super().narrate_response(
                question=question,
                response_style=response_style,
                structured_payload=structured_payload,
                history=history,
            )

        def circuit_state(self):
            return {"state": "closed"}

    class StubStateService:
        def evaluate(self, *, company_id: int, module_key: str):
            _ = company_id, module_key
            return {
                "data_state": "live_data",
                "data_state_reason": "Live data available.",
                "data_state_next_action": "Review executive output.",
                "dataset_version_count": 1,
                "sales_row_count": 5100,
                "daily_revenue_points": 1461,
                "minimum_required_daily_points": 30,
            }

    class StubHybrid:
        def __init__(self, *_args, **_kwargs):
            self.llm_adapter = CapturingLLMAdapter()

        def respond(self, **_kwargs):
            return {
                "problem": "Requested strategic shock and mitigation simulation for executive decision support.",
                "cause": "Scenario perturbation applied to baseline structural risk and resilience profile.",
                "impact": {"job_status": "queued", "top1_sku_share_percent": 29.97},
                "recommended_decision": "Wait for the queued simulation result before finalizing the mitigation decision.",
                "expected_outcome": {"status_url": "/api/v2/jobs/123"},
                "confidence_level": "queued",
                "supporting_metrics": {"dominant_risk_driver": "sku_dependency_risk"},
                "intent": {"name": "shock_simulation"},
                "tool_trace": [],
                "llm_used": False,
            }

        @staticmethod
        def version_signature():
            return {"agent": "hybrid_agent_v2"}

    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.TenantDataStateService",
        lambda db: StubStateService(),
    )
    monkeypatch.setattr(
        "app.services.assistant.ask_resilytics_service.HybridAgentService",
        lambda db: StubHybrid(),
    )

    AskResilyticsService(db=None).ask(
        company_id=1,
        user_id=2,
        user_role="executive",
        question="What happens if customer churn rises 10%?",
    )

    assert captured_payload["recommended_next_step"]["label"]
    assert "path" not in captured_payload["recommended_next_step"]
    assert all("path" not in item for item in captured_payload["navigation_actions"])


class TestSupportingMetrics:
    """_supporting_metrics is a @staticmethod — must not reference self."""

    def test_with_forecast_payload_does_not_raise(self) -> None:
        # Before fix: raises NameError — self._forecast_headline_ready() inside a @staticmethod.
        # After fix: HybridAgentService._forecast_headline_ready() resolves correctly.
        tool_map = {
            "run_forecast": {
                "forecast_mean": 950_000.0,
                "reliability_score": 0.82,
                "sample_size": 180,
                "downside_probability_3m": 0.471,
                "directional_downside_probability_3m": 0.38,
                "expected_total_revenue_3m": 2_850_000.0,
                "output_confidence_label": "medium",
                "calibration_warning": None,
                "confidence_gate": {"passed": True},
            }
        }
        result = HybridAgentService._supporting_metrics(tool_map)
        assert isinstance(result, dict)
        assert "headline_metrics_ready" in result
        assert result["headline_metrics_ready"] is True
        assert result["downside_probability_3m"] == 0.471

    def test_with_empty_tool_map_returns_empty_dict(self) -> None:
        result = HybridAgentService._supporting_metrics({})
        assert result == {}

    def test_with_business_health_payload(self) -> None:
        tool_map = {
            "get_business_health": {
                "metrics": {"confidence_score": 0.75},
                "impact": {
                    "top1_sku_share_percent": 38.2,
                    "top_customer_share_percent": 22.5,
                    "top_city_share_percent": 17.1,
                },
            }
        }
        result = HybridAgentService._supporting_metrics(tool_map)
        assert result["top1_sku_share_percent"] == 38.2
        assert result["confidence_score"] == 0.75

    def test_headline_metrics_ready_false_when_gate_not_passed(self) -> None:
        tool_map = {
            "run_forecast": {
                "confidence_gate": {"passed": False},
            }
        }
        result = HybridAgentService._supporting_metrics(tool_map)
        assert result["headline_metrics_ready"] is False
