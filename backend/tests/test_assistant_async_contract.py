"""Regression tests for the Ask Resilytics async response contract.

These tests cover the queued / completed / failed result-state behaviour
defined in ``docs/ASK_RESILYTICS_ASYNC_QUALITY_FINAL_PROMPT.md`` and shared
through ``app.services.assistant.contracts.async_response``.

The contract guarantees:

* Queued responses echo the user's business trigger (churn, revenue decline,
  etc.) instead of leading with baseline structural risk.
* Completed responses carry an explicit causal-bridge sentence whenever the
  dominant deterministic driver differs from the user's trigger.
* Low-risk language is gated behind ``downside_probability_3m <= 0.05``.
* Follow-up question sets are pairwise disjoint across queued / completed /
  failed so the chat surface visibly progresses with state.
* A failed simulation never fabricates a result and routes to a retry-style
  recommendation.
* Drivers shown to executives are structural, never summary metrics like
  "Business Health Score".
"""

from __future__ import annotations

from typing import Any, Dict, List

import pytest

from app.services.assistant.ask_resilytics_service import AskResilyticsService
from app.services.assistant.contracts import (
    ExecutionPlan,
    LLMGenerationResult,
    PlanStep,
    ToolExecutionResult,
)
from app.services.assistant.contracts.async_response import (
    LOW_RISK_DOWNSIDE_THRESHOLD,
    LanguageSafety,
    ResultState,
    ScenarioTrigger,
    causal_bridge_sentence,
    completed_key_finding,
    failed_key_finding,
    failed_recommended_decision,
    filter_structural_drivers,
    has_async_envelope,
    is_metric_like_label,
    queued_cause,
    queued_key_finding,
    queued_main_drivers,
    queued_strategic_insight,
    resolve_result_state,
    state_follow_ups,
)
from app.services.assistant.hybrid_agent_service import HybridAgentService
from app.services.assistant.intent_classifier import IntentClassifier
from app.services.assistant.llm_adapter import LLMAdapter
from app.services.assistant.plan_validator import PlanValidator
from app.services.assistant.planner_service import PlannerService
from app.services.assistant.result_validator import ResultValidator


# ---------------------------------------------------------------------------
# Stubs (mirrors style of tests/test_assistant_service.py)
# ---------------------------------------------------------------------------


class StubLLMAdapter(LLMAdapter):
    def __init__(self, *, used: bool = False, text: str = "") -> None:
        self._used = used
        self._text = text

    @property
    def enabled(self) -> bool:
        return self._used

    @property
    def provider(self) -> str:
        return "stub"

    @property
    def model(self) -> str | None:
        return "stub-model"

    def classify_intent(self, *, question, allowed_intents, context=None):  # noqa: ANN001
        return None

    def interpret_business_question(self, *, question, context=None):  # noqa: ANN001
        return None

    def narrate_response(self, *, question, response_style, structured_payload, history=None):  # noqa: ANN001
        return LLMGenerationResult(
            used=self._used,
            provider=self.provider,
            model=self.model,
            text=self._text,
            error=None if self._used else "disabled",
        )


class StubToolRouter:
    def __init__(self, results: List[ToolExecutionResult]) -> None:
        self.results = list(results)

    def execute(self, **kwargs):
        return list(self.results)


class StubDataStateService:
    def evaluate(self, *, company_id: int, module_key: str) -> Dict[str, Any]:  # noqa: ARG002
        return {
            "data_state": "ready",
            "data_origin": "live",
            "data_state_reason": "ready",
            "data_state_next_action": None,
            "dataset_version_count": 5,
            "sales_row_count": 5000,
            "daily_revenue_points": 365,
            "minimum_required_daily_points": 30,
        }


def _hybrid(tool_results: List[ToolExecutionResult]) -> HybridAgentService:
    llm = StubLLMAdapter(used=False, text="")
    return HybridAgentService(
        db=None,
        llm_adapter=llm,
        intent_classifier=IntentClassifier(llm),
        planner=PlannerService(),
        plan_validator=PlanValidator(),
        tool_router=StubToolRouter(tool_results),
        result_validator=ResultValidator(),
    )


def _ask_service(tool_results: List[ToolExecutionResult]) -> AskResilyticsService:
    service = AskResilyticsService.__new__(AskResilyticsService)
    service.db = None
    service.hybrid = _hybrid(tool_results)
    service.data_state_service = StubDataStateService()
    return service


# Common tool result fixtures -----------------------------------------------


def _churn_baseline_results(*, downside: float | None = None) -> List[ToolExecutionResult]:
    """Baseline tools that fire alongside the queued shock (business health
    + risk drivers). Used to seed structural risk context that the QUEUED
    response must NOT promote into the primary answer."""

    return [
        ToolExecutionResult(
            tool="get_business_health",
            status="ok",
            summary="Business health computed.",
            data={
                "impact": {
                    "top1_sku_share_percent": 28.4,
                    "top_city_share_percent": 22.1,
                },
                "metrics": {
                    "business_health_score": 58.0,
                    "composite_intelligence_score": 71.0,
                    "confidence_score": 0.78,
                },
            },
        ),
        ToolExecutionResult(
            tool="get_risk_drivers",
            status="ok",
            summary="Risk drivers loaded.",
            data={
                "dominant_risk_driver": "SKU Dependency Risk",
                "driver_contributions": [
                    {"driver_label": "SKU Dependency Risk", "contribution_score": 47.5},
                ],
            },
        ),
    ] + (
        [
            ToolExecutionResult(
                tool="run_forecast",
                status="ok",
                summary="Forecast generated.",
                data={
                    "forecast_mean": 950000.0,
                    "downside_probability_3m": downside,
                    "headline_metrics_ready": True,
                    "reliability_score": 0.81,
                    "sample_size": 90,
                    "coverage_90": 0.91,
                    "coverage_95": 0.94,
                },
            )
        ]
        if downside is not None
        else []
    )


def _async_shock_envelope(status: str = "queued", job_id: str = "job_churn_42") -> ToolExecutionResult:
    return ToolExecutionResult(
        tool="run_shock_simulation",
        status="ok",
        summary="Async shock job queued.",
        data={
            "async": True,
            "job_id": job_id,
            "status": status,
            "queue_name": "simulations",
            "urls": {
                "status": f"/api/v2/jobs/{job_id}",
                "result": f"/api/v2/jobs/{job_id}/result",
            },
            "result_ref": {"type": "shock_run", "shock_run_id": "shock_456"},
        },
    )


# ===========================================================================
# Pure-module tests (these cover the new contract surface itself)
# ===========================================================================


class TestScenarioTrigger:
    def test_churn_with_percentage(self) -> None:
        trigger = ScenarioTrigger.from_question("What happens if customer churn rises 10%?")
        assert trigger.label == "customer churn"
        assert trigger.subject == "customer churn"
        assert trigger.percentage_text == "10%"
        assert trigger.module_phrase == "shock"
        assert trigger.is_specific is True
        assert trigger.descriptor == "10% customer churn"

    def test_revenue_drop(self) -> None:
        trigger = ScenarioTrigger.from_question("What happens if revenue drops 20%?")
        assert trigger.label == "revenue decline"
        assert trigger.percentage_text == "20%"
        assert trigger.module_phrase == "shock"

    def test_recovery_plan(self) -> None:
        trigger = ScenarioTrigger.from_question("Run the recommended recovery plan simulation.")
        assert trigger.label == "recovery plan"
        assert trigger.subject == "the recommended recovery plan"

    def test_strategy_validation_uses_active_recommendation(self) -> None:
        trigger = ScenarioTrigger.from_question(
            "Test the recommendation in a scenario simulation.",
            active_recommendation="Mitigation: SKU Diversification Program",
            follow_up_mode="simulate_recommendation",
        )
        assert trigger.label == "strategy validation"
        assert trigger.subject == "Mitigation: SKU Diversification Program"

    def test_generic_fallback(self) -> None:
        trigger = ScenarioTrigger.from_question("What's going on?")
        assert trigger.is_specific is False
        assert trigger.label == "downside scenario"


class TestResolveResultState:
    def test_explicit_result_state_wins(self) -> None:
        assert resolve_result_state({"result_state": "failed"}) == "failed"

    def test_job_status_queued(self) -> None:
        assert resolve_result_state({"job_status": "queued"}) == "queued"

    def test_job_status_running(self) -> None:
        assert resolve_result_state({"job_status": "running"}) == "queued"

    def test_status_failed(self) -> None:
        assert resolve_result_state({"status": "failed"}) == "failed"

    def test_legacy_confidence_level_alias(self) -> None:
        # TODO(v2): drop this alias.
        assert resolve_result_state({"confidence_level": "queued"}) == "queued"

    def test_default_completed(self) -> None:
        assert resolve_result_state({"key_finding": "Done."}) == "completed"


class TestLanguageSafety:
    @pytest.mark.parametrize("downside", [0.0, 0.01, 0.05])
    def test_low_risk_threshold(self, downside: float) -> None:
        assert LanguageSafety.is_low_risk_downside(downside) is True

    @pytest.mark.parametrize("downside", [0.051, 0.2, 0.47, 0.99])
    def test_high_risk_above_threshold(self, downside: float) -> None:
        assert LanguageSafety.is_low_risk_downside(downside) is False
        rewritten = LanguageSafety.forbid_containment_language(
            "Even though immediate downside is contained, growth is solid.",
            downside,
        )
        assert "contained" not in rewritten.lower()
        assert "exposure remains elevated" in rewritten.lower()

    def test_low_risk_passes_through_unchanged(self) -> None:
        original = "Immediate downside is contained because deterministic signals align."
        kept = LanguageSafety.forbid_containment_language(original, 0.03)
        assert kept == original

    def test_threshold_constant(self) -> None:
        assert LOW_RISK_DOWNSIDE_THRESHOLD == 0.05


class TestCausalBridge:
    def test_returns_bridge_when_driver_differs(self) -> None:
        trigger = ScenarioTrigger.from_question("What happens if customer churn rises 10%?")
        bridge = causal_bridge_sentence(trigger, "SKU Dependency Risk")
        assert bridge is not None
        assert "customer churn" in bridge.lower()
        assert "sku dependency risk" in bridge.lower()
        assert "amplifier" in bridge.lower()

    def test_no_bridge_when_driver_matches_trigger(self) -> None:
        trigger = ScenarioTrigger.from_question("What happens if customer churn rises 10%?")
        assert causal_bridge_sentence(trigger, "Customer Churn") is None

    def test_no_bridge_when_trigger_is_generic(self) -> None:
        trigger = ScenarioTrigger.from_question("Something might be wrong.")
        assert causal_bridge_sentence(trigger, "SKU Dependency Risk") is None

    def test_no_bridge_when_driver_missing(self) -> None:
        trigger = ScenarioTrigger.from_question("What happens if customer churn rises 10%?")
        assert causal_bridge_sentence(trigger, None) is None
        assert causal_bridge_sentence(trigger, "") is None


class TestStateFollowUps:
    def test_pairwise_disjoint_for_churn(self) -> None:
        trigger = ScenarioTrigger.from_question("What happens if customer churn rises 10%?")
        queued = state_follow_ups("queued", trigger)
        completed = state_follow_ups("completed", trigger)
        failed = state_follow_ups("failed", trigger)
        assert len(queued) == 3 and len(completed) == 3 and len(failed) == 3
        for state_name, items in (("queued", queued), ("completed", completed), ("failed", failed)):
            assert all(isinstance(item, str) and item.strip() for item in items), state_name
        assert set(queued).isdisjoint(set(completed))
        assert set(completed).isdisjoint(set(failed))
        assert set(queued).isdisjoint(set(failed))

    def test_failed_followups_mention_retry(self) -> None:
        trigger = ScenarioTrigger.from_question("What happens if customer churn rises 10%?")
        failed = state_follow_ups("failed", trigger)
        joined = " ".join(failed).lower()
        assert "retry" in joined
        assert "review baseline" in joined or "baseline" in joined


class TestQueuedHelpers:
    def test_queued_key_finding_echoes_percentage(self) -> None:
        trigger = ScenarioTrigger.from_question("What happens if customer churn rises 10%?")
        assert queued_key_finding(trigger) == "The 10% customer churn simulation is queued."

    def test_queued_main_drivers_lead_with_trigger(self) -> None:
        trigger = ScenarioTrigger.from_question("What happens if customer churn rises 10%?")
        drivers = queued_main_drivers(
            trigger,
            dominant_driver="SKU Dependency Risk",
            concentration_drivers=["High product concentration"],
        )
        # First driver must echo the user's trigger, not the structural baseline.
        assert "churn" in drivers[0].lower()
        # The structural driver is preserved as supporting context.
        assert any("sku dependency risk" in entry.lower() for entry in drivers)

    def test_queued_cause_mentions_trigger(self) -> None:
        trigger = ScenarioTrigger.from_question("What happens if customer churn rises 10%?")
        cause = queued_cause(trigger)
        assert "churn" in cause.lower()
        assert "queued" not in cause.lower()  # cause explains the test, not the state

    def test_queued_strategic_insight_defers_verdict(self) -> None:
        trigger = ScenarioTrigger.from_question("What happens if customer churn rises 10%?")
        insight = queued_strategic_insight(trigger, dominant_driver="SKU Dependency Risk")
        assert "this queued run" in insight.lower()


class TestCompletedKeyFinding:
    def test_high_downside_uses_material_exposure(self) -> None:
        trigger = ScenarioTrigger.from_question("What happens if customer churn rises 10%?")
        finding = completed_key_finding(trigger, downside_probability=0.471)
        assert "material" in finding.lower()
        assert "10% customer churn" in finding.lower()
        assert "contained" not in finding.lower()
        assert "low" not in finding.lower()

    def test_low_downside_uses_low_risk_label(self) -> None:
        trigger = ScenarioTrigger.from_question("What happens if customer churn rises 10%?")
        finding = completed_key_finding(trigger, downside_probability=0.03)
        assert "low-risk" in finding.lower() or "low risk" in finding.lower()


class TestFailedHelpers:
    def test_failed_key_finding_states_no_completion(self) -> None:
        trigger = ScenarioTrigger.from_question("What happens if customer churn rises 10%?")
        finding = failed_key_finding(trigger)
        assert "did not complete" in finding.lower()

    def test_failed_recommendation_says_retry(self) -> None:
        trigger = ScenarioTrigger.from_question("What happens if customer churn rises 10%?")
        decision = failed_recommended_decision(trigger)
        assert "retry" in decision.lower()


class TestDriverFiltering:
    @pytest.mark.parametrize(
        "label",
        [
            "Business Health Score",
            "Composite Intelligence Score",
            "Revenue Fragility Index",
            "Downside Probability",
            "Risk Signal",
        ],
    )
    def test_metric_like_labels_rejected(self, label: str) -> None:
        assert is_metric_like_label(label) is True

    @pytest.mark.parametrize(
        "label",
        ["SKU Dependency Risk", "Customer Concentration Risk", "Market Concentration", "Churn Risk"],
    )
    def test_structural_labels_kept(self, label: str) -> None:
        assert is_metric_like_label(label) is False

    def test_filter_structural_drivers_drops_metrics(self) -> None:
        cleaned = filter_structural_drivers(
            [
                "Business Health Score",
                "SKU Dependency Risk",
                "Composite Intelligence Score",
                "Customer Concentration Risk",
                "",
                None,
                "SKU Dependency Risk",  # duplicate
            ]
        )
        assert cleaned == ["SKU Dependency Risk", "Customer Concentration Risk"]


class TestAsyncEnvelopeDetection:
    def test_envelope_with_async_flag(self) -> None:
        assert has_async_envelope({"async": True}) is True

    def test_envelope_with_job_id_only(self) -> None:
        assert has_async_envelope({"job_id": "job_42"}) is True

    def test_non_envelope(self) -> None:
        assert has_async_envelope({"forecast_mean": 1000.0}) is False
        assert has_async_envelope(None) is False


# ===========================================================================
# Integration regression tests against the live AskResilyticsService
# ===========================================================================


CHURN_QUESTION = "What happens if customer churn rises 10%?"


class TestQueuedResponseContract:
    """Spec section: QUEUED ANSWERS ARE TOO BASELINE-DRIVEN.

    Queued answers must echo the user's business trigger and must not promote
    the baseline structural risk into the primary answer slot.
    """

    def test_queued_response_state_field(self) -> None:
        service = _ask_service(_churn_baseline_results() + [_async_shock_envelope()])
        response = service.ask(company_id=1, user_id=2, question=CHURN_QUESTION)
        assert resolve_result_state(response) == "queued"
        assert response.get("result_state") == "queued"

    def test_queued_key_finding_echoes_user_trigger(self) -> None:
        service = _ask_service(_churn_baseline_results() + [_async_shock_envelope()])
        response = service.ask(company_id=1, user_id=2, question=CHURN_QUESTION)
        key_finding = str(response.get("key_finding") or response.get("problem") or "")
        assert "churn" in key_finding.lower()
        assert "10%" in key_finding

    def test_queued_main_drivers_lead_with_trigger_not_baseline_risk(self) -> None:
        service = _ask_service(_churn_baseline_results() + [_async_shock_envelope()])
        response = service.ask(company_id=1, user_id=2, question=CHURN_QUESTION)
        main_drivers = response.get("main_drivers") or []
        assert main_drivers, "queued response must expose main_drivers"
        first = str(main_drivers[0]).lower()
        # The first driver must reference the user's question, not jump
        # straight to the baseline structural diagnosis.
        assert "sku dependency risk" not in first
        assert "churn" in first or "scenario" in first or "pressure under test" in first

    def test_queued_recommended_decision_does_not_commit(self) -> None:
        service = _ask_service(_churn_baseline_results() + [_async_shock_envelope()])
        response = service.ask(company_id=1, user_id=2, question=CHURN_QUESTION)
        decision = str(response.get("recommended_decision") or "").lower()
        assert "wait" in decision

    def test_queued_followups_use_queued_set(self) -> None:
        service = _ask_service(_churn_baseline_results() + [_async_shock_envelope()])
        response = service.ask(company_id=1, user_id=2, question=CHURN_QUESTION)
        followups = response.get("follow_up_questions") or []
        joined = " ".join(followups).lower()
        # Queued set should talk about reviewing setup or preparing comparison,
        # never about retrying or comparing finished strategies.
        assert "compare the top strategies side by side" not in joined
        assert any("review" in item.lower() or "setup" in item.lower() for item in followups)


class TestCompletedResponseContract:
    """Spec sections: QUESTION-TO-ANSWER CAUSAL BRIDGE + LANGUAGE SAFETY +
    CONFIDENCE CONSISTENCY + EXECUTIVE LANGUAGE."""

    def _completed_results(self, *, downside: float, dominant_driver: str = "SKU Dependency Risk") -> List[ToolExecutionResult]:
        return [
            ToolExecutionResult(
                tool="get_business_health",
                status="ok",
                summary="Business health computed.",
                data={
                    "impact": {
                        "top1_sku_share_percent": 28.4,
                        "top_city_share_percent": 22.1,
                    },
                    "metrics": {
                        "business_health_score": 58.0,
                        "composite_intelligence_score": 71.0,
                        "confidence_score": 0.78,
                    },
                },
            ),
            ToolExecutionResult(
                tool="get_risk_drivers",
                status="ok",
                summary="Risk drivers loaded.",
                data={
                    "dominant_risk_driver": dominant_driver,
                    "driver_contributions": [
                        {"driver_label": dominant_driver, "contribution_score": 47.5},
                    ],
                },
            ),
            ToolExecutionResult(
                tool="run_forecast",
                status="ok",
                summary="Forecast generated.",
                data={
                    "forecast_mean": 950000.0,
                    "downside_probability_3m": downside,
                    "headline_metrics_ready": True,
                    "reliability_score": 0.81,
                    "sample_size": 90,
                    "coverage_90": 0.91,
                    "coverage_95": 0.94,
                },
            ),
            ToolExecutionResult(
                tool="get_strategy_rankings",
                status="ok",
                summary="Strategy rankings computed.",
                data={
                    "recommended_decision": "Mitigation: Portfolio Diversification",
                    "ranked_strategies": [
                        {
                            "strategy_name": "Mitigation: Portfolio Diversification",
                            "expected_revenue_impact_pct": 3.2,
                            "risk_reduction_score": 4.4,
                            "confidence_score": 0.82,
                            "probability_of_success": 0.81,
                        }
                    ],
                },
            ),
        ]

    def test_completed_response_state_is_completed(self) -> None:
        service = _ask_service(self._completed_results(downside=0.471))
        response = service.ask(company_id=1, user_id=2, question=CHURN_QUESTION)
        assert resolve_result_state(response) == "completed"

    def test_completed_response_carries_causal_bridge(self) -> None:
        service = _ask_service(self._completed_results(downside=0.471, dominant_driver="SKU Dependency Risk"))
        response = service.ask(company_id=1, user_id=2, question=CHURN_QUESTION)
        cause = str(response.get("cause") or "").lower()
        strategic_insight = str(response.get("strategic_insight") or "").lower()
        # Either cause or strategic insight must explicitly bridge churn → SKU.
        bridged = ("churn" in cause and "sku" in cause) or (
            "churn" in strategic_insight and "sku" in strategic_insight
        )
        assert bridged, (
            "completed answer must explain why the SKU driver answers a churn question"
        )

    def test_completed_high_downside_drops_low_risk_language(self) -> None:
        service = _ask_service(self._completed_results(downside=0.471))
        response = service.ask(company_id=1, user_id=2, question=CHURN_QUESTION)
        narrative = " ".join(
            str(response.get(field) or "")
            for field in (
                "narrative",
                "potential_impact",
                "strategic_insight",
                "key_finding",
                "cause",
                "confidence_interpretation",
            )
        ).lower()
        for forbidden in (
            "downside is contained",
            "immediate downside is contained",
            "manageable downside",
        ):
            assert forbidden not in narrative, (
                f"high-downside completed answer must not say '{forbidden}': {narrative}"
            )

    def test_completed_low_downside_allows_low_risk_language(self) -> None:
        # Inverse non-regression: when downside is genuinely <= 5% the
        # narrative may still use low-risk wording.
        service = _ask_service(self._completed_results(downside=0.03))
        response = service.ask(company_id=1, user_id=2, question=CHURN_QUESTION)
        # Should not raise and should not call the result "material".
        narrative = " ".join(
            str(response.get(field) or "")
            for field in ("narrative", "potential_impact", "strategic_insight", "key_finding")
        ).lower()
        assert "material downside exposure" not in narrative

    def test_completed_followups_are_post_result(self) -> None:
        service = _ask_service(self._completed_results(downside=0.471))
        response = service.ask(company_id=1, user_id=2, question=CHURN_QUESTION)
        followups = response.get("follow_up_questions") or []
        joined = " ".join(followups).lower()
        # Completed set should talk about comparing strategies / testing
        # another scenario / prioritizing — not about reviewing the queued
        # setup.
        assert "while the run completes" not in joined
        assert any("compare" in item.lower() or "another" in item.lower() or "prioritize" in item.lower() for item in followups)

    def test_completed_main_drivers_have_no_metric_labels(self) -> None:
        service = _ask_service(self._completed_results(downside=0.471))
        response = service.ask(company_id=1, user_id=2, question=CHURN_QUESTION)
        drivers = response.get("main_drivers") or []
        for entry in drivers:
            assert not is_metric_like_label(entry), (
                f"main_drivers must not contain metric labels: {entry}"
            )


class TestFailedResponseContract:
    """Spec section: failed responses must state the simulation did not
    complete, must not pretend a result exists, and must recommend a safe
    retry."""

    def _failed_envelope(self) -> ToolExecutionResult:
        return ToolExecutionResult(
            tool="run_shock_simulation",
            status="ok",
            summary="Async shock job failed downstream.",
            data={
                "async": True,
                "job_id": "job_churn_dead",
                "status": "failed",
                "error": "downstream worker timed out",
                "queue_name": "simulations",
                "urls": {
                    "status": "/api/v2/jobs/job_churn_dead",
                    "result": "/api/v2/jobs/job_churn_dead/result",
                },
                "result_ref": {"type": "shock_run", "shock_run_id": None},
            },
        )

    def test_failed_response_state(self) -> None:
        service = _ask_service(_churn_baseline_results() + [self._failed_envelope()])
        response = service.ask(company_id=1, user_id=2, question=CHURN_QUESTION)
        assert resolve_result_state(response) == "failed"
        assert response.get("result_state") == "failed"

    def test_failed_response_does_not_fabricate_result(self) -> None:
        service = _ask_service(_churn_baseline_results() + [self._failed_envelope()])
        response = service.ask(company_id=1, user_id=2, question=CHURN_QUESTION)
        impact = response.get("impact") or {}
        # No fabricated downside / revenue numbers.
        assert impact.get("downside_probability_3m") in (None, "", 0, 0.0)
        key_finding = str(response.get("key_finding") or response.get("problem") or "").lower()
        assert "did not complete" in key_finding or "failed" in key_finding

    def test_failed_recommendation_says_retry(self) -> None:
        service = _ask_service(_churn_baseline_results() + [self._failed_envelope()])
        response = service.ask(company_id=1, user_id=2, question=CHURN_QUESTION)
        decision = str(response.get("recommended_decision") or "").lower()
        assert "retry" in decision or "rerun" in decision or "review the" in decision

    def test_failed_followups_mention_retry(self) -> None:
        service = _ask_service(_churn_baseline_results() + [self._failed_envelope()])
        response = service.ask(company_id=1, user_id=2, question=CHURN_QUESTION)
        followups = response.get("follow_up_questions") or []
        joined = " ".join(followups).lower()
        assert "retry" in joined or "rerun" in joined


class TestFollowUpProgressionAcrossStates:
    """Spec section: queued / completed / failed follow-up sets must differ."""

    def test_queued_completed_failed_followups_are_disjoint(self) -> None:
        queued_service = _ask_service(_churn_baseline_results() + [_async_shock_envelope("queued")])
        queued_response = queued_service.ask(company_id=1, user_id=2, question=CHURN_QUESTION)

        completed_service = _ask_service(
            TestCompletedResponseContract()._completed_results(downside=0.471)
        )
        completed_response = completed_service.ask(company_id=1, user_id=2, question=CHURN_QUESTION)

        failed_service = _ask_service(
            _churn_baseline_results()
            + [TestFailedResponseContract()._failed_envelope()]
        )
        failed_response = failed_service.ask(company_id=1, user_id=2, question=CHURN_QUESTION)

        queued_followups = set(queued_response.get("follow_up_questions") or [])
        completed_followups = set(completed_response.get("follow_up_questions") or [])
        failed_followups = set(failed_response.get("follow_up_questions") or [])

        assert queued_followups, "queued followups missing"
        assert completed_followups, "completed followups missing"
        assert failed_followups, "failed followups missing"

        assert queued_followups.isdisjoint(completed_followups), (
            "queued and completed followups must differ"
        )
        assert completed_followups.isdisjoint(failed_followups), (
            "completed and failed followups must differ"
        )
        assert queued_followups.isdisjoint(failed_followups), (
            "queued and failed followups must differ"
        )


class TestConfidenceConsistency:
    """Spec section: do not display 'Confidence: high' while the data
    coverage block flags low confidence."""

    def test_confidence_label_does_not_contradict_provenance(self) -> None:
        service = _ask_service(
            TestCompletedResponseContract()._completed_results(downside=0.471)
        )
        # Force the provenance to flag low confidence — by forging a
        # data-state that returns a degraded snapshot.
        class LowConfidenceDataState:
            def evaluate(self, *, company_id: int, module_key: str) -> Dict[str, Any]:  # noqa: ARG002
                return {
                    "data_state": "limited",
                    "data_origin": "live",
                    "data_state_reason": "Limited data window.",
                    "data_state_next_action": "Onboard more data.",
                    "dataset_version_count": 1,
                    "sales_row_count": 100,
                    "daily_revenue_points": 14,
                    "minimum_required_daily_points": 30,
                }

        service.data_state_service = LowConfidenceDataState()
        response = service.ask(company_id=1, user_id=2, question=CHURN_QUESTION)
        provenance = response.get("provenance") or {}
        provenance_confidence = str(provenance.get("confidence_level") or "").lower()
        answer_confidence = str(
            (response.get("confidence") or {}).get("label")
            or response.get("confidence_level")
            or ""
        ).lower()
        if provenance_confidence in {"low", "guarded"}:
            assert answer_confidence not in {"high", "medium"}, (
                f"answer confidence {answer_confidence!r} contradicts provenance {provenance_confidence!r}"
            )


# ===========================================================================
# Non-regression for synchronous Ask Resilytics paths
# ===========================================================================


class TestSyncNonRegression:
    def test_business_health_diagnosis_still_returns_completed(self) -> None:
        service = _ask_service(
            [
                ToolExecutionResult(
                    tool="get_business_health",
                    status="ok",
                    summary="Business health computed.",
                    data={
                        "problem": "Composite intelligence score is below executive target.",
                        "impact": {
                            "top1_sku_share_percent": 28.4,
                            "top_city_share_percent": 22.1,
                        },
                        "metrics": {
                            "business_health_score": 58.0,
                            "composite_intelligence_score": 71.0,
                            "confidence_score": 0.78,
                        },
                    },
                ),
                ToolExecutionResult(
                    tool="get_risk_drivers",
                    status="ok",
                    summary="Risk drivers loaded.",
                    data={
                        "dominant_risk_driver": "SKU Dependency Risk",
                        "driver_contributions": [
                            {"driver_label": "SKU Dependency Risk", "contribution_score": 47.5},
                        ],
                    },
                ),
            ]
        )
        response = service.ask(
            company_id=1,
            user_id=2,
            question="How is the business doing right now?",
        )
        assert resolve_result_state(response) == "completed"
        # The sync path must still produce a useful key finding.
        assert response.get("key_finding") or response.get("problem")
