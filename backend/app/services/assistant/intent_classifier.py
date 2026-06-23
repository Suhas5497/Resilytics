from __future__ import annotations

import re
from typing import Dict, Iterable, Optional

from app.services.assistant.business_interpreter import BusinessInterpreter
from app.services.assistant.contracts import IntentResult
from app.services.assistant.llm_adapter import LLMAdapter
from app.services.intelligence.strategy_playbook_service import StrategyPlaybookService


class IntentClassifier:
    VERSION = "intent_classifier_v4"

    ALLOWED_INTENTS = (
        "business_health_diagnosis",
        "risk_driver_analysis",
        "forecast_request",
        "scenario_simulation",
        "shock_simulation",
        "strategy_recommendation",
        "executive_report_request",
        "decision_followup",
        "granular_product_analysis",
        "granular_region_analysis",
        "granular_customer_analysis",
        "monthly_trend_analysis",
        "unknown",
    )

    BUSINESS_HINTS = (
        "business",
        "company",
        "revenue",
        "sales",
        "growth",
        "risk",
        "profit",
        "margin",
        "customers",
        "customer",
        "sku",
        "operations",
        "performance",
        "cash flow",
        "forecast",
        "strategy",
        "decision",
    )

    def __init__(self, llm_adapter: Optional[LLMAdapter] = None, business_interpreter: Optional[BusinessInterpreter] = None) -> None:
        self.llm_adapter = llm_adapter or LLMAdapter()
        self.business_interpreter = business_interpreter or BusinessInterpreter(self.llm_adapter)

    @staticmethod
    def _normalized(question: str) -> str:
        return re.sub(r"\s+", " ", str(question or "").strip().lower())

    @staticmethod
    def _entities(normalized: str) -> Dict[str, object]:
        entities: Dict[str, object] = {}
        match = re.search(r"(-?\d{1,3}(?:\.\d+)?)\s*%", normalized)
        if match:
            entities["percentage"] = float(match.group(1))
        if "top customer" in normalized or "largest customer" in normalized:
            entities["target"] = "customer"
        if "top product" in normalized or "hero sku" in normalized:
            entities["target"] = "product"
        exclude_match = re.search(
            r"(?:outside|except)\s+([a-z][a-z\s]{1,30}?)(?:\s+(?:market|region|city)|[^a-z]*$)",
            normalized,
        )
        if exclude_match:
            entities["exclude_region"] = exclude_match.group(1).strip().title()
        return entities

    @staticmethod
    def _merge_entities(base: Dict[str, object], extra: Optional[Dict[str, object]] = None) -> Dict[str, object]:
        merged = dict(base)
        for key, value in dict(extra or {}).items():
            if value in (None, "", [], {}):
                continue
            merged[key] = value
        return merged

    @staticmethod
    def _has_explicit_question_override(normalized: str) -> bool:
        if not normalized:
            return False
        strong_patterns = (
            "how do we execute",
            "how do we implement",
            "how do we solve",
            "how to execute",
            "how to solve",
            "should we trust this forecast",
            "trust this forecast enough to act",
            "single most important decision",
            "only do one thing this quarter",
            "biggest risk to next-quarter revenue",
            "biggest risk to next quarter revenue",
            "biggest risk to revenue next quarter",
            "monitor every week",
            "monitor weekly",
            "what should i monitor every week",
            "what would you tell the ceo",
            "ceo in one paragraph",
            "one paragraph",
            "board-ready summary",
            "board ready summary",
            "five lines",
            "5 lines",
            "plain executive language",
        )
        return any(pattern in normalized for pattern in strong_patterns)

    def _follow_up_mode(self, *, normalized: str, context: Dict[str, object]) -> str:
        if self._has_explicit_question_override(normalized):
            return ""
        recommendation_context = dict((context or {}).get("recommendation_context") or {})
        context_mode = str(recommendation_context.get("active_follow_up_mode") or "").strip()
        if context_mode and not self._has_explicit_question_override(normalized):
            return context_mode

        if any(
            token in normalized
            for token in (
                "compare the top strategies",
                "compare top strategies",
                "compare strategies",
                "side by side",
                "which is safer",
                "safest option",
                "highest upside",
                "best tradeoff",
                "tradeoff",
                "compare them",
            )
        ):
            return "compare_strategies"
        if any(
            token in normalized
            for token in (
                "graph",
                "chart",
                "plot",
                "visualize",
                "visualise",
                "table",
                "matrix",
                "slide",
                "deck",
                "report",
                "summary",
                "brief",
                "memo",
                "manager",
            )
        ):
            return "artifact_creation"
        if any(
            token in normalized
            for token in (
                "prioritize growth or risk reduction",
                "growth or risk reduction",
                "growth first",
                "risk reduction first",
                "stabilize first",
                "safer growth",
            )
        ):
            return "prioritize_objective"
        if any(
            token in normalized
            for token in (
                "test the recommendation",
                "test this recommendation",
                "simulate the recommendation",
                "test the strategy",
                "stress test this strategy",
                "stress-test this strategy",
                "test it in a scenario",
                "run that scenario",
                "test that strategy",
                "simulate that strategy",
            )
        ):
            return "simulate_recommendation"
        if any(
            token in normalized
            for token in (
                "why that strategy",
                "why this strategy",
                "why that recommendation",
                "why this recommendation",
                "explain the recommendation",
            )
        ):
            return "explain_recommendation"
        if any(token in normalized for token in ("alternative", "second best", "another option", "what would be second best")):
            return "ask_for_alternative"
        if any(
            token in normalized
            for token in (
                "what is my next step",
                "what should i do next",
                "what do i do next",
                "what should i do now",
                "what is the next step",
                "what next",
                "next step",
            )
        ):
            return "next_step_recommendation"
        return ""

    def classify(self, question: str, context: Optional[Dict[str, object]] = None) -> IntentResult:
        normalized = self._normalized(question)
        entities = self._entities(normalized)
        active_context = context or {}
        interpretation = self.business_interpreter.interpret(question=question, context=active_context)
        requested_strategy = StrategyPlaybookService.match_strategy_name(question)

        def build(
            *,
            name: str,
            confidence: float,
            rationale: str,
            secondary: Optional[list[str]] = None,
            llm_used: bool = False,
            extra_entities: Optional[Dict[str, object]] = None,
        ) -> IntentResult:
            return IntentResult(
                name=name,
                primary_intent=name,
                secondary_intents=list(secondary or []),
                confidence=confidence,
                entities=self._merge_entities(entities, extra_entities),
                rationale=rationale,
                business_goal=interpretation.business_goal,
                decision_type=interpretation.decision_type,
                time_horizon=interpretation.time_horizon,
                urgency=interpretation.urgency,
                llm_used=llm_used or interpretation.llm_used,
            )

        follow_up_mode = self._follow_up_mode(normalized=normalized, context=active_context)
        recommendation_context = dict(active_context.get("recommendation_context") or {})
        active_recommendation = str(
            active_context.get("active_recommendation")
            or recommendation_context.get("active_recommendation")
            or ""
        ).strip()
        active_driver = str(
            active_context.get("active_driver")
            or recommendation_context.get("active_driver")
            or ""
        ).strip()
        if requested_strategy and any(
            token in normalized
            for token in ("how do we execute", "how do we implement", "how do we solve", "how to execute", "how to solve")
        ):
            return build(
                name="strategy_recommendation",
                confidence=0.97,
                rationale="Matched a direct named-strategy execution question.",
                secondary=["risk_driver_analysis"],
                extra_entities={
                    "follow_up_mode": "explain_strategy_option",
                    "active_recommendation": requested_strategy,
                    "requested_strategy": requested_strategy,
                },
            )

        if any(
            token in normalized
            for token in ("should we trust this forecast", "trust this forecast enough to act", "can we trust this forecast")
        ):
            return build(
                name="forecast_request",
                confidence=0.96,
                rationale="Matched a direct forecast trust question.",
                secondary=["risk_driver_analysis"],
                extra_entities={"forecast_judgment": "trust_to_act"},
            )

        if any(token in normalized for token in ("single most important decision", "only do one thing this quarter")):
            return build(
                name="strategy_recommendation",
                confidence=0.95,
                rationale="Matched a direct single-decision prioritization question.",
                secondary=["risk_driver_analysis", "forecast_request"],
                extra_entities={"decision_scope": "single_move"},
            )

        if follow_up_mode:
            if follow_up_mode == "simulate_recommendation":
                primary_name = "scenario_simulation"
            elif follow_up_mode == "artifact_creation":
                if any(token in normalized for token in ("monthly", "month by month", "by month", "trend")) and any(
                    token in normalized for token in ("revenue", "sales", "orders", "growth")
                ):
                    primary_name = "forecast_request"
                else:
                    primary_name = (
                        str(active_context.get("active_intent") or "").strip()
                        or str(recommendation_context.get("active_intent") or "").strip()
                        or "strategy_recommendation"
                    )
            else:
                primary_name = "strategy_recommendation"
            secondary = ["risk_driver_analysis"]
            if primary_name == "strategy_recommendation" and interpretation.business_goal in {"growth", "stability"}:
                secondary.append("forecast_request")
            if primary_name == "scenario_simulation":
                secondary.append("strategy_recommendation")
            return build(
                name=primary_name,
                confidence=0.89 if active_recommendation else 0.78,
                rationale="Resolved the request as a contextual executive follow-up using the active recommendation state.",
                secondary=secondary,
                extra_entities={
                    "follow_up_mode": follow_up_mode,
                    "active_recommendation": active_recommendation or None,
                    "active_driver": active_driver or None,
                },
            )

        if any(token in normalized for token in ("business health", "health score", "overall health")):
            return build(
                name="business_health_diagnosis",
                confidence=0.96,
                rationale="Matched business health keywords.",
                secondary=["risk_driver_analysis"],
            )

        if any(
            token in normalized
            for token in (
                "risk driver",
                "risk drivers",
                "why is risk",
                "root cause",
                "fragility",
                "concentration risk",
                "operational risk",
                "structural driver",
                "structural drivers",
            )
        ) or ("driver" in normalized and "risk" in normalized):
            return build(
                name="risk_driver_analysis",
                confidence=0.94,
                rationale="Matched structural risk analysis keywords.",
                secondary=["business_health_diagnosis"],
            )

        if (
            "revenue" in normalized
            and any(token in normalized for token in ("biggest risk", "largest risk", "main risk", "risk to"))
            and any(token in normalized for token in ("next quarter", "next 90 days", "near term", "near-term", "next month"))
        ):
            return build(
                name="business_health_diagnosis",
                confidence=0.95,
                rationale="Matched a near-term revenue risk question that needs structural risk context plus forecast support.",
                secondary=["risk_driver_analysis", "forecast_request"],
            )

        if (
            any(
                token in normalized
                for token in (
                    "which product",
                    "top product",
                    "best product",
                    "sells best",
                    "product outside",
                    "products outside",
                    "best selling",
                    "bestselling",
                    "highest revenue product",
                    "product revenue",
                    "product breakdown",
                    "what product",
                    "which sku",
                    "hero sku",
                )
            )
            or re.search(r"top\s+\d+\s+product", normalized)
        ):
            return build(
                name="granular_product_analysis",
                confidence=0.93,
                rationale="Matched granular product analysis keywords.",
                secondary=["business_health_diagnosis"],
            )

        if any(
            token in normalized
            for token in (
                "which region",
                "which city",
                "what region",
                "what city",
                "region revenue",
                "city revenue",
                "by region",
                "by city",
                "region should",
                "city should",
                "geographic breakdown",
                "top region",
                "top city",
                "where is revenue",
                "where does revenue",
                "revenue from region",
                "revenue from city",
            )
        ) or (
            any(token in normalized for token in ("expand into",))
            and any(token in normalized for token in ("city", "region", "market", "area"))
        ) or (
            any(token in normalized for token in ("dependent on", "depend on", "reliant on", "how dependent", "too dependent", "overly dependent"))
            and any(token in normalized for token in ("region", "city", "geography", "geographic", "location", "market"))
        ):
            return build(
                name="granular_region_analysis",
                confidence=0.93,
                rationale="Matched granular region analysis keywords.",
                secondary=["business_health_diagnosis"],
            )

        if any(
            token in normalized
            for token in (
                "top customer",
                "largest customer",
                "most important customer",
                "biggest customer",
                "who buys",
                "customer dependency",
                "best customer",
                "key customer",
                "customer breakdown",
                "largest buyer",
                "top buyer",
                "which customer",
                "what customer",
            )
        ):
            return build(
                name="granular_customer_analysis",
                confidence=0.93,
                rationale="Matched granular customer analysis keywords.",
                secondary=["risk_driver_analysis"],
            )

        if any(
            token in normalized
            for token in (
                "which month",
                "best month",
                "worst month",
                "monthly revenue",
                "monthly trend",
                "revenue trend",
                "revenue growing",
                "revenue declining",
                "month by month",
                "revenue by month",
                "trend over",
                "sales trend",
                "seasonal pattern",
                "peak month",
                "slow month",
                "what caused the crash",
                "what caused the drop",
                "what caused the decline",
                "what caused the collapse",
                "why did revenue drop",
                "why did revenue crash",
                "why did revenue fall",
                "why did revenue collapse",
            )
        ):
            return build(
                name="monthly_trend_analysis",
                confidence=0.92,
                rationale="Matched monthly trend analysis keywords.",
                secondary=["business_health_diagnosis"],
            )

        if any(token in normalized for token in ("forecast", "next quarter", "next 90 days", "project revenue")):
            secondary = ["risk_driver_analysis"] if interpretation.business_goal in {"risk_reduction", "stability"} else []
            return build(
                name="forecast_request",
                confidence=0.92,
                rationale="Matched forecast request keywords.",
                secondary=secondary,
            )

        if any(
            token in normalized
            for token in (
                "what happens if",
                "revenue drops",
                "revenue declines",
                "customer churn",
                "demand collapse",
                "cost increase",
                "marketing budget",
                "price increase",
                "price decrease",
            )
        ):
            return build(
                name="shock_simulation",
                confidence=0.93,
                rationale="Matched shock simulation language.",
                secondary=["risk_driver_analysis"],
            )

        if any(token in normalized for token in ("scenario", "simulate", "what if we", "decision scenario")):
            return build(
                name="scenario_simulation",
                confidence=0.88,
                rationale="Matched scenario simulation language.",
                secondary=["business_health_diagnosis"],
            )

        if any(
            token in normalized
            for token in (
                "safest strategy",
                "best strategy",
                "recommend strategy",
                "which strategy",
                "strategic decision",
                "growth outlook",
                "improve our growth",
                "improve growth",
                "growth strategy",
                "top 3 things",
                "top three things",
                "things i should do",
                "what should i prioritize",
                "priorities this month",
                "priorities this quarter",
            )
        ):
            secondary = ["risk_driver_analysis"]
            if interpretation.business_goal in {"growth", "stability"}:
                secondary.append("forecast_request")
            return build(
                name="strategy_recommendation",
                confidence=0.9,
                rationale="Matched strategy recommendation language.",
                secondary=secondary,
            )

        if any(token in normalized for token in ("board report", "executive report", "board deck", "summary for ceo")):
            return build(
                name="executive_report_request",
                confidence=0.9,
                rationale="Matched executive reporting language.",
                secondary=["business_health_diagnosis", "forecast_request"],
            )

        if any(token in normalized for token in ("why", "explain", "follow up", "what changed", "what should we do next")):
            llm_intent = self._llm_fallback(question, context=active_context)
            fallback_name = llm_intent or self._intent_from_business_context(normalized=normalized, interpretation=interpretation)
            return build(
                name=fallback_name or "decision_followup",
                confidence=0.62 if llm_intent is None else 0.74,
                rationale="General follow-up request; used deterministic fallback or LLM intent disambiguation.",
                secondary=self._secondary_for_broad_intent(fallback_name or "decision_followup", interpretation),
                llm_used=llm_intent is not None,
            )

        if self._looks_contextual_followup(normalized=normalized, context=active_context):
            llm_intent = self._llm_fallback(question, context=active_context)
            if llm_intent:
                return build(
                    name=llm_intent,
                    confidence=0.78,
                    rationale="Used context-aware LLM follow-up disambiguation.",
                    secondary=self._secondary_for_broad_intent(llm_intent, interpretation),
                    llm_used=True,
                )

            inferred_name = self._intent_from_followup_context(normalized=normalized, interpretation=interpretation, context=active_context)
            return build(
                name=inferred_name,
                confidence=max(0.68, interpretation.confidence),
                rationale="Short conversational follow-up mapped using prior recommendation context.",
                secondary=self._secondary_for_broad_intent(inferred_name, interpretation),
            )

        llm_intent = self._llm_fallback(question, context=active_context)
        if llm_intent:
            return build(
                name=llm_intent,
                confidence=0.68,
                rationale="Used LLM fallback intent disambiguation.",
                secondary=self._secondary_for_broad_intent(llm_intent, interpretation),
                llm_used=True,
            )

        if self._looks_like_business_question(normalized) or interpretation.confidence >= 0.55:
            inferred_name = self._intent_from_business_context(normalized=normalized, interpretation=interpretation)
            return build(
                name=inferred_name,
                confidence=max(0.64, interpretation.confidence),
                rationale="Broad business question mapped to the closest deterministic business workflow.",
                secondary=self._secondary_for_broad_intent(inferred_name, interpretation),
            )

        return build(
            name="unknown",
            confidence=0.35,
            rationale="Question did not match deterministic routing rules or supported business workflows.",
        )

    def _llm_fallback(self, question: str, context: Optional[Dict[str, object]] = None) -> str | None:
        intent = self.llm_adapter.classify_intent(question=question, allowed_intents=self.ALLOWED_INTENTS, context=context)
        if intent in self.ALLOWED_INTENTS:
            return intent
        return None

    @staticmethod
    def _looks_contextual_followup(*, normalized: str, context: Dict[str, object]) -> bool:
        if not str((context or {}).get("last_recommendation") or "").strip() and not list((context or {}).get("previous_topics") or []):
            return False
        if len(normalized.split()) <= 8:
            return True
        return any(
            token in normalized
            for token in (
                "yes",
                "yeah",
                "ok",
                "okay",
                "do it",
                "go ahead",
                "let's",
                "lets",
                "i like",
                "that works",
                "run it",
                "test it",
                "compare it",
                "show me",
                "do that",
                "recovery plan",
                "simulation",
                "scenario",
            )
        )

    def _intent_from_followup_context(self, *, normalized: str, interpretation, context: Dict[str, object]) -> str:  # noqa: ANN001
        previous_topics = [str(item).strip().lower() for item in list((context or {}).get("previous_topics") or []) if str(item).strip()]
        if any(token in normalized for token in ("shock", "churn", "revenue drop", "revenue decline", "cost increase")):
            return "shock_simulation"
        if any(token in normalized for token in ("simulation", "simulate", "scenario", "recovery plan", "test")):
            return "scenario_simulation"
        if any(token in normalized for token in ("compare", "rank", "best option", "best strategy")):
            return "strategy_recommendation"
        if any(topic in {"shock_simulation", "scenario_simulation"} for topic in previous_topics):
            return "scenario_simulation"
        return self._intent_from_business_context(normalized=normalized, interpretation=interpretation)

    def _intent_from_business_context(self, *, normalized: str, interpretation) -> str:  # noqa: ANN001
        if any(
            token in normalized
            for token in (
                "what should we do",
                "what decision",
                "best move",
                "best action",
                "what now",
                "what can i do next",
                "what can i do for next",
                "what do i do next",
                "what do we do next",
            )
        ):
            return "strategy_recommendation"
        if interpretation.decision_type == "forecast":
            return "forecast_request"
        if interpretation.decision_type == "strategy":
            return "strategy_recommendation"
        if interpretation.decision_type == "recovery":
            return "business_health_diagnosis"
        if interpretation.business_goal == "risk_reduction":
            return "risk_driver_analysis"
        if interpretation.business_goal == "growth":
            return "strategy_recommendation"
        return "business_health_diagnosis"

    def _secondary_for_broad_intent(self, primary: str, interpretation) -> list[str]:  # noqa: ANN001
        mapping = {
            "business_health_diagnosis": ["risk_driver_analysis"],
            "risk_driver_analysis": ["business_health_diagnosis"],
            "forecast_request": ["risk_driver_analysis"],
            "strategy_recommendation": ["business_health_diagnosis", "risk_driver_analysis"],
        }
        secondary = list(mapping.get(primary, []))
        if primary == "strategy_recommendation" and (
            interpretation.business_goal in {"growth", "stability"} or interpretation.time_horizon in {"short_term", "medium_term"}
        ):
            secondary.append("forecast_request")
        deduped: list[str] = []
        seen: set[str] = set()
        for item in secondary:
            if item == primary or item in seen:
                continue
            seen.add(item)
            deduped.append(item)
        return deduped

    def _looks_like_business_question(self, normalized: str) -> bool:
        return any(token in normalized for token in self.BUSINESS_HINTS) or any(
            phrase in normalized
            for phrase in (
                "what should we do now",
                "what decision should we make",
                "what can i do next",
                "what can i do for next",
                "what's going wrong",
                "what is going wrong",
                "how do we grow",
                "where is the biggest risk",
                "why is performance declining",
            )
        )
