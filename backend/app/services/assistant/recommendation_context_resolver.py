from __future__ import annotations

import re
from typing import Any, Dict, List

from app.services.intelligence.strategy_playbook_service import StrategyPlaybookService


class RecommendationContextResolver:
    VERSION = "recommendation_context_resolver_v2"

    @staticmethod
    def _normalized(question: str) -> str:
        return re.sub(r"\s+", " ", str(question or "").strip().lower())

    @staticmethod
    def _last_assistant_message(history: List[Dict[str, str]]) -> str:
        for turn in reversed(history or []):
            if str(turn.get("role") or "").strip().lower() != "assistant":
                continue
            content = str(turn.get("content") or "").strip()
            if content:
                return content
        return ""

    @staticmethod
    def _extract_recommendation_from_message(message: str) -> str:
        text = str(message or "")
        match = re.search(r"Recommended Decision\s*\n([^\n]+)", text, flags=re.IGNORECASE)
        if match:
            return match.group(1).strip()
        match = re.search(r"Key Finding\s*\n(?:The best current strategy is|The best current recovery option is)\s+([^\n.]+)", text, flags=re.IGNORECASE)
        if match:
            return match.group(1).strip()
        return ""

    @staticmethod
    def _extract_driver_from_message(message: str) -> str:
        text = str(message or "")
        match = re.search(r"Main Drivers\s*\n-\s*([^\n]+)", text, flags=re.IGNORECASE)
        if match:
            return match.group(1).strip()
        match = re.search(r"Cause\s*\n([^\n]+)", text, flags=re.IGNORECASE)
        if match:
            return match.group(1).strip()
        return ""

    @staticmethod
    def _strategy_candidates(context: Dict[str, Any], active_snapshot: Dict[str, Any], last_recommendation: str) -> List[str]:
        candidates: List[str] = []
        if last_recommendation:
            candidates.append(last_recommendation)
        snapshot_recommendation = str(active_snapshot.get("recommended_decision") or "").strip()
        if snapshot_recommendation:
            candidates.append(snapshot_recommendation)
        supporting_metrics = active_snapshot.get("supporting_metrics") if isinstance(active_snapshot.get("supporting_metrics"), dict) else {}
        ranked = supporting_metrics.get("ranked_strategies") if isinstance(supporting_metrics, dict) else []
        if isinstance(ranked, list):
            for item in ranked:
                if not isinstance(item, dict):
                    continue
                name = str(item.get("strategy_name") or item.get("name") or "").strip()
                if name:
                    candidates.append(name)
        active_recommendation = str(context.get("active_recommendation") or "").strip()
        if active_recommendation:
            candidates.append(active_recommendation)
        return candidates

    @staticmethod
    def _is_named_strategy_explainer(normalized: str) -> bool:
        if not normalized:
            return False
        question_starters = (
            "how",
            "what",
            "why",
            "when",
            "should",
            "can",
            "help",
            "solve",
            "explain",
            "tell me",
        )
        return any(token in normalized for token in question_starters)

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

    def resolve(self, *, question: str, context: Dict[str, Any]) -> Dict[str, Any]:
        normalized = self._normalized(question)
        history = list(context.get("history") or [])
        active_snapshot = dict(context.get("active_result_snapshot") or {})
        last_assistant = self._last_assistant_message(history)
        last_recommendation = (
            str(context.get("last_recommendation") or "").strip()
            or str(active_snapshot.get("recommended_decision") or "").strip()
            or self._extract_recommendation_from_message(last_assistant)
        )
        active_driver = (
            str(context.get("active_driver_hint") or "").strip()
            or (
                str((active_snapshot.get("main_drivers") or [None])[0] or "").strip()
                if isinstance(active_snapshot.get("main_drivers"), list)
                else ""
            )
            or self._extract_driver_from_message(last_assistant)
        )
        previous_topics = [str(item).strip().lower() for item in list(context.get("previous_topics") or []) if str(item).strip()]
        strategy_match = StrategyPlaybookService.match_strategy_name(
            question,
            candidates=self._strategy_candidates(context=context, active_snapshot=active_snapshot, last_recommendation=last_recommendation),
        )

        explicit_override = self._has_explicit_question_override(normalized)
        follow_up_mode = ""
        if any(token in normalized for token in ("compare the top strategies", "compare top strategies", "compare strategies", "side by side", "which is safer", "safest option", "highest upside", "second best", "alternative option")):
            follow_up_mode = "compare_strategies"
        elif any(
            token in normalized
            for token in ("graph", "chart", "plot", "visualize", "visualise", "table", "matrix", "slide", "deck", "report", "summary", "brief", "memo", "manager")
        ):
            follow_up_mode = "artifact_creation"
        elif any(token in normalized for token in ("prioritize growth or risk reduction", "growth or risk reduction", "growth first", "risk reduction first", "stabilize first", "safer growth")):
            follow_up_mode = "prioritize_objective"
        elif any(token in normalized for token in ("test the recommendation", "test this recommendation", "simulate the recommendation", "stress test this strategy", "test it in a scenario", "run that scenario", "test that strategy")):
            follow_up_mode = "simulate_recommendation"
        elif any(token in normalized for token in ("why that strategy", "why this strategy", "why that recommendation", "explain the recommendation")):
            follow_up_mode = "explain_recommendation"
        elif any(token in normalized for token in ("alternative", "second best", "another option")):
            follow_up_mode = "ask_for_alternative"
        elif any(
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
            follow_up_mode = "next_step_recommendation"
        elif len(normalized.split()) <= 8 and last_recommendation and not explicit_override:
            if any(token in normalized for token in ("compare", "them", "side by side", "safer")):
                follow_up_mode = "compare_strategies"
            elif any(token in normalized for token in ("graph", "chart", "plot", "table", "slide", "report", "summary", "brief", "memo")):
                follow_up_mode = "artifact_creation"
            elif any(token in normalized for token in ("prioritize", "growth", "risk reduction")):
                follow_up_mode = "prioritize_objective"
            elif any(token in normalized for token in ("next", "what now", "what next", "do now")):
                follow_up_mode = "next_step_recommendation"
            elif any(token in normalized for token in ("test", "run it", "simulate", "scenario", "stress")):
                follow_up_mode = "simulate_recommendation"

        if strategy_match:
            last_recommendation = strategy_match
            if self._is_named_strategy_explainer(normalized):
                follow_up_mode = "explain_strategy_option"
        elif explicit_override:
            follow_up_mode = ""

        active_intent = (
            str(context.get("active_intent") or "").strip()
            or str(active_snapshot.get("intent_name") or "").strip()
            or (previous_topics[0] if previous_topics else "")
        )
        confidence = 0.0
        if follow_up_mode and last_recommendation:
            confidence = 0.9 if follow_up_mode == "explain_strategy_option" else 0.88
        elif follow_up_mode:
            confidence = 0.72
        elif last_recommendation:
            confidence = 0.55

        return {
            "active_recommendation": last_recommendation or None,
            "active_driver": active_driver or None,
            "active_intent": active_intent or None,
            "active_follow_up_mode": follow_up_mode or None,
            "last_assistant_message": last_assistant or None,
            "active_result_snapshot": active_snapshot or None,
            "confidence": confidence,
        }
