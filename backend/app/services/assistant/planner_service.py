from __future__ import annotations

from typing import Dict, List

from app.services.assistant.llm_adapter import LLMAdapter
from app.services.assistant.contracts import ExecutionPlan, IntentResult, PlanStep


class PlannerService:
    VERSION = "planner_v2"

    PLAN_TEMPLATES: Dict[str, List[PlanStep]] = {
        "business_health_diagnosis": [
            PlanStep(tool="get_business_health"),
            PlanStep(tool="get_risk_drivers"),
        ],
        "risk_driver_analysis": [
            PlanStep(tool="get_risk_drivers"),
        ],
        "forecast_request": [
            PlanStep(tool="run_forecast"),
        ],
        "scenario_simulation": [
            PlanStep(tool="get_business_health"),
            PlanStep(tool="run_scenario_simulation", async_allowed=True),
        ],
        "shock_simulation": [
            PlanStep(tool="get_risk_drivers"),
            PlanStep(tool="run_shock_simulation", async_allowed=True),
        ],
        "strategy_recommendation": [
            PlanStep(tool="get_risk_drivers"),
            PlanStep(tool="get_strategy_rankings"),
        ],
        "executive_report_request": [
            PlanStep(tool="get_business_health"),
            PlanStep(tool="get_risk_drivers"),
            PlanStep(tool="run_forecast"),
        ],
        "decision_followup": [
            PlanStep(tool="get_business_health"),
            PlanStep(tool="get_risk_drivers"),
        ],
        "granular_product_analysis": [
            PlanStep(tool="get_product_analysis"),
        ],
        "granular_region_analysis": [
            PlanStep(tool="get_region_analysis"),
        ],
        "granular_customer_analysis": [
            PlanStep(tool="get_customer_analysis"),
        ],
        "monthly_trend_analysis": [
            PlanStep(tool="get_monthly_trend"),
        ],
        "unknown": [
            PlanStep(tool="get_business_health"),
        ],
    }

    HEAVY_TOOLS = {"run_scenario_simulation", "run_shock_simulation"}

    def __init__(self, llm_adapter: LLMAdapter | None = None) -> None:
        self.llm_adapter = llm_adapter or LLMAdapter()

    def build_plan(self, *, intent: IntentResult, question: str = "", context: dict | None = None) -> ExecutionPlan:
        steps = self._dynamic_steps(intent=intent, question=question)
        planning_mode = "deterministic"
        if not steps:
            steps = self._llm_plan_fallback(intent=intent, question=question, context=context or {})
            planning_mode = "llm_fallback" if steps else "deterministic"
        if not steps:
            steps = list(self.PLAN_TEMPLATES.get(intent.name, self.PLAN_TEMPLATES["unknown"]))
            planning_mode = "template_fallback"
        requires_async = any(step.tool in self.HEAVY_TOOLS for step in steps)
        rationale = (
            f"Built {planning_mode} plan for primary intent '{intent.primary_intent}' "
            f"with business goal '{intent.business_goal}'."
        )
        return ExecutionPlan(
            intent_name=intent.name,
            steps=steps,
            rationale=rationale,
            requires_async=requires_async,
            planning_mode=planning_mode,
        )

    def _dynamic_steps(self, *, intent: IntentResult, question: str) -> List[PlanStep]:
        primary = intent.primary_intent or intent.name
        follow_up_mode = ""
        if isinstance(intent.entities, dict):
            follow_up_mode = str(intent.entities.get("follow_up_mode") or "").strip()
        if primary == "shock_simulation":
            return [PlanStep(tool="get_risk_drivers"), PlanStep(tool="run_shock_simulation", async_allowed=True)]
        if primary == "scenario_simulation":
            if follow_up_mode == "simulate_recommendation":
                return self._dedupe(
                    [
                        PlanStep(tool="get_business_health"),
                        PlanStep(tool="get_risk_drivers"),
                        PlanStep(tool="get_strategy_rankings"),
                        PlanStep(tool="run_scenario_simulation", async_allowed=True),
                    ]
                )
            return [PlanStep(tool="get_business_health"), PlanStep(tool="run_scenario_simulation", async_allowed=True)]
        if primary == "forecast_request":
            steps = [PlanStep(tool="run_forecast")]
            if "risk_driver_analysis" in intent.secondary_intents and intent.urgency != "high":
                steps.insert(0, PlanStep(tool="get_risk_drivers"))
            return self._dedupe(steps)
        if primary == "risk_driver_analysis":
            steps = [PlanStep(tool="get_risk_drivers")]
            if intent.business_goal in {"diagnosis", "stability"} or "business_health_diagnosis" in intent.secondary_intents:
                steps.insert(0, PlanStep(tool="get_business_health"))
            # get_risk_drivers only carries concentration percentages (no customer ID or
            # absolute revenue figures) -- without this, the narration can't name the
            # specific at-risk customer or quantify exposure in currency.
            steps.append(PlanStep(tool="get_customer_analysis"))
            if self._asks_about_score_trend(question):
                steps.append(PlanStep(tool="get_score_history"))
            if "forecast_request" in intent.secondary_intents and intent.time_horizon in {"short_term", "medium_term"}:
                steps.append(PlanStep(tool="run_forecast"))
            return self._dedupe(steps)
        if primary == "strategy_recommendation":
            if follow_up_mode in {"compare_strategies", "prioritize_objective", "explain_recommendation", "ask_for_alternative", "artifact_creation", "next_step_recommendation"}:
                return self._dedupe(self._broad_strategy_plan(intent=intent))
            return self._dedupe(self._broad_strategy_plan(intent=intent))
        if primary == "decision_followup":
            return self._dedupe(self._broad_follow_up_plan(intent=intent))
        if primary == "business_health_diagnosis":
            steps = [PlanStep(tool="get_business_health")]
            if "risk_driver_analysis" in intent.secondary_intents or intent.business_goal in {"diagnosis", "risk_reduction", "stability"}:
                steps.append(PlanStep(tool="get_risk_drivers"))
            if self._asks_about_score_trend(question):
                steps.append(PlanStep(tool="get_score_history"))
            if "forecast_request" in intent.secondary_intents and (
                intent.business_goal in {"growth", "stability"} or intent.time_horizon in {"short_term", "medium_term"}
            ):
                steps.append(PlanStep(tool="run_forecast"))
            return self._dedupe(steps)
        if primary == "executive_report_request":
            return [
                PlanStep(tool="get_business_health"),
                PlanStep(tool="get_risk_drivers"),
                PlanStep(tool="run_forecast"),
            ]
        if primary == "granular_product_analysis":
            return [PlanStep(tool="get_product_analysis")]
        if primary == "granular_region_analysis":
            return [PlanStep(tool="get_region_analysis")]
        if primary == "granular_customer_analysis":
            return [PlanStep(tool="get_customer_analysis")]
        if primary == "monthly_trend_analysis":
            return [PlanStep(tool="get_monthly_trend")]
        if primary == "unknown" and self._looks_broad_business(intent=intent, question=question):
            return self._dedupe(self._broad_follow_up_plan(intent=intent))
        return list(self.PLAN_TEMPLATES.get(primary, []))

    def _broad_strategy_plan(self, *, intent: IntentResult) -> List[PlanStep]:
        steps: List[PlanStep] = [PlanStep(tool="get_business_health"), PlanStep(tool="get_risk_drivers")]
        if intent.business_goal in {"growth", "stability"} or intent.time_horizon in {"short_term", "medium_term"}:
            steps.append(PlanStep(tool="run_forecast"))
        steps.append(PlanStep(tool="get_strategy_rankings"))
        return steps

    def _broad_follow_up_plan(self, *, intent: IntentResult) -> List[PlanStep]:
        if intent.business_goal == "growth":
            return self._broad_strategy_plan(intent=intent)
        if intent.business_goal == "risk_reduction":
            return [PlanStep(tool="get_business_health"), PlanStep(tool="get_risk_drivers"), PlanStep(tool="get_strategy_rankings")]
        if intent.business_goal == "stability":
            return [PlanStep(tool="get_business_health"), PlanStep(tool="get_risk_drivers"), PlanStep(tool="run_forecast")]
        return [PlanStep(tool="get_business_health"), PlanStep(tool="get_risk_drivers")]

    def _llm_plan_fallback(self, *, intent: IntentResult, question: str, context: dict) -> List[PlanStep]:
        _ = context
        if not self.llm_adapter.enabled or intent.primary_intent not in {"unknown", "decision_followup"}:
            return []
        # Keep the fallback bounded to existing tools and still rely on validator + policy enforcement.
        if intent.business_goal == "growth":
            return self._broad_strategy_plan(intent=intent)
        if intent.business_goal in {"risk_reduction", "diagnosis", "stability"}:
            return self._broad_follow_up_plan(intent=intent)
        _ = question
        return []

    @staticmethod
    def _asks_about_score_trend(question: str) -> bool:
        normalized = str(question or "").strip().lower()
        if not normalized:
            return False
        trend_tokens = (
            "improving", "improved", "getting better", "getting worse", "worse than",
            "better than", "compared to", "compare to", "trend over time", "since last",
            "history", "historical", "over time", "are my scores", "score history",
            "progress", "how far have", "still high", "still elevated",
        )
        return any(token in normalized for token in trend_tokens)

    @staticmethod
    def _looks_broad_business(*, intent: IntentResult, question: str) -> bool:
        normalized = str(question or "").strip().lower()
        return bool(normalized) and (
            intent.business_goal in {"growth", "risk_reduction", "stability", "diagnosis"}
            or any(token in normalized for token in ("business", "company", "revenue", "risk", "growth", "performance", "decision"))
        )

    @staticmethod
    def _dedupe(steps: List[PlanStep]) -> List[PlanStep]:
        deduped: List[PlanStep] = []
        seen: set[str] = set()
        for step in steps:
            if step.tool in seen:
                continue
            seen.add(step.tool)
            deduped.append(step)
        return deduped
