from __future__ import annotations

import re
from typing import Any, Dict, Optional

from app.services.assistant.contracts import BusinessInterpretation
from app.services.assistant.llm_adapter import LLMAdapter


class BusinessInterpreter:
    VERSION = "business_interpreter_v1"

    def __init__(self, llm_adapter: Optional[LLMAdapter] = None) -> None:
        self.llm_adapter = llm_adapter or LLMAdapter()

    @staticmethod
    def _normalized(question: str) -> str:
        return re.sub(r"\s+", " ", str(question or "").strip().lower())

    @staticmethod
    def _count_matches(normalized: str, keywords: tuple[str, ...]) -> int:
        return sum(1 for keyword in keywords if keyword in normalized)

    def interpret(self, *, question: str, context: Optional[Dict[str, Any]] = None) -> BusinessInterpretation:
        normalized = self._normalized(question)
        heuristic = self._heuristic_interpretation(normalized=normalized, context=context or {})
        if heuristic.confidence >= 0.7:
            return heuristic

        llm_result = self.llm_adapter.interpret_business_question(
            question=question,
            context={
                "previous_topics": list((context or {}).get("previous_topics") or []),
                "last_recommendation": (context or {}).get("last_recommendation"),
            },
        )
        if isinstance(llm_result, dict):
            return BusinessInterpretation(
                business_goal=self._allowed_value(llm_result.get("business_goal"), {"growth", "risk_reduction", "stability", "diagnosis"}, heuristic.business_goal),
                decision_type=self._allowed_value(llm_result.get("decision_type"), {"strategy", "analysis", "forecast", "recovery"}, heuristic.decision_type),
                time_horizon=self._allowed_value(
                    llm_result.get("time_horizon"),
                    {"short_term", "medium_term", "long_term"},
                    heuristic.time_horizon,
                ),
                urgency=self._allowed_value(llm_result.get("urgency"), {"low", "medium", "high"}, heuristic.urgency),
                confidence=max(heuristic.confidence, self._bounded_float(llm_result.get("confidence"), fallback=0.0)),
                rationale=str(llm_result.get("rationale") or heuristic.rationale or "LLM business interpretation fallback.").strip(),
                llm_used=True,
            )
        return heuristic

    def _heuristic_interpretation(self, *, normalized: str, context: Dict[str, Any]) -> BusinessInterpretation:
        growth_score = self._count_matches(
            normalized,
            (
                "grow",
                "growth",
                "expand",
                "increase revenue",
                "improve revenue",
                "outlook",
                "market share",
                "scale",
            ),
        )
        risk_score = self._count_matches(
            normalized,
            (
                "risk",
                "downside",
                "exposure",
                "fragility",
                "concentration",
                "dependency",
                "volatility",
                "safe",
                "safely",
            ),
        )
        stability_score = self._count_matches(
            normalized,
            (
                "stability",
                "stable",
                "stabilize",
                "resilience",
                "reliable",
                "consistency",
                "cash flow",
                "protect",
            ),
        )
        diagnosis_score = self._count_matches(
            normalized,
            (
                "why",
                "what's going wrong",
                "what is going wrong",
                "declining",
                "decline",
                "diagnose",
                "diagnosis",
                "performance",
                "root cause",
                "health",
                "drivers",
                "problem",
            ),
        )

        scores = {
            "growth": growth_score,
            "risk_reduction": risk_score,
            "stability": stability_score,
            "diagnosis": diagnosis_score,
        }
        business_goal = max(scores, key=scores.get)
        if scores[business_goal] == 0:
            previous_topics = [str(item).strip().lower() for item in list(context.get("previous_topics") or [])]
            if any("risk" in topic or "shock" in topic for topic in previous_topics):
                business_goal = "risk_reduction"
            elif any("strategy" in topic or "forecast" in topic for topic in previous_topics):
                business_goal = "growth"
            else:
                business_goal = "diagnosis"

        decision_type = "analysis"
        if any(token in normalized for token in ("forecast", "outlook", "next quarter", "next 90 days", "project")):
            decision_type = "forecast"
        elif any(token in normalized for token in ("recover", "recovery", "turn around", "fix", "stabilize")):
            decision_type = "recovery"
        elif any(token in normalized for token in ("strategy", "decision", "should we", "what should", "recommend")):
            decision_type = "strategy"

        time_horizon = "medium_term"
        if any(token in normalized for token in ("now", "immediately", "urgent", "this week", "this month", "next 30", "next 90", "quarter")):
            time_horizon = "short_term"
        elif any(token in normalized for token in ("long term", "next year", "12 months", "annual", "structural", "sustainable")):
            time_horizon = "long_term"

        urgency = "medium"
        if any(token in normalized for token in ("urgent", "now", "immediately", "critical", "declining", "falling", "drop", "going wrong")):
            urgency = "high"
        elif any(token in normalized for token in ("explore", "consider", "long term", "future")):
            urgency = "low"

        matched_dimensions = sum(1 for score in scores.values() if score > 0)
        confidence = 0.45 + min(0.35, matched_dimensions * 0.08)
        if decision_type != "analysis":
            confidence += 0.08
        if time_horizon != "medium_term":
            confidence += 0.04
        confidence = min(0.86, confidence)

        rationale = (
            f"Heuristic business interpretation resolved goal={business_goal}, "
            f"decision_type={decision_type}, horizon={time_horizon}, urgency={urgency}."
        )
        return BusinessInterpretation(
            business_goal=business_goal,
            decision_type=decision_type,
            time_horizon=time_horizon,
            urgency=urgency,
            confidence=round(confidence, 3),
            rationale=rationale,
            llm_used=False,
        )

    @staticmethod
    def _allowed_value(value: Any, allowed: set[str], fallback: str) -> str:
        normalized = str(value or "").strip().lower()
        return normalized if normalized in allowed else fallback

    @staticmethod
    def _bounded_float(value: Any, *, fallback: float) -> float:
        try:
            parsed = float(value)
        except (TypeError, ValueError):
            return fallback
        return max(0.0, min(1.0, parsed))
