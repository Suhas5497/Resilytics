from __future__ import annotations

import re
from typing import Any, Dict, List, Tuple

from app.services.assistant.contracts import IntentResult


def _normalize_message(message: str) -> str:
    return re.sub(r"\s+", " ", (message or "").strip()).lower()


def _clamp_int(value: int, min_v: int, max_v: int) -> int:
    return max(min_v, min(max_v, int(value)))


class AssistantNLPRouter:
    """
    Rule-based NLP router:
    - Detect user intent
    - Extract execution parameters (horizon, simulations, thresholds)
    - Return deterministic tool plan
    """

    INTENT_SPECS: Dict[str, Dict[str, Any]] = {
        "greeting": {
            "keywords": [],
            "tools": [],
        },
        "visualization": {
            "keywords": [
                "graph",
                "chart",
                "plot",
                "visualize",
                "visualization",
                "heatmap",
                "bar chart",
                "line chart",
                "area chart",
                "pie chart",
                "donut chart",
                "scatter",
                "histogram",
            ],
            "tools": [
                "monthly_trend",
                "top_products",
                "geography_distribution",
                "hourly_distribution",
                "risk_hierarchical",
            ],
        },
        "overview": {
            "keywords": [
                "overview",
                "summary",
                "snapshot",
                "status",
                "health",
                "performance",
            ],
            "tools": ["overview"],
        },
        "analytics_summary": {
            "keywords": [
                "analytics",
                "analysis",
                "trend",
                "monthly",
                "last month",
                "past month",
                "month wise",
            ],
            "tools": ["overview", "monthly_trend", "forecast_3m"],
        },
        "risk_analysis": {
            "keywords": [
                "risk",
                "exposure",
                "fragility",
                "concentration",
                "why risk",
                "structural risk",
            ],
            "tools": ["risk_hierarchical", "rdi_explain", "drift_detect"],
        },
        "forecast": {
            "keywords": [
                "forecast",
                "predict",
                "projection",
                "future",
                "next month",
                "next quarter",
            ],
            "tools": ["forecast_3m", "monthly_trend"],
        },
        "policy_recommendation": {
            "keywords": [
                "policy",
                "strategy",
                "recommend",
                "optimize",
                "what should",
                "decision",
            ],
            "tools": ["policy_preview", "recent_decisions"],
        },
        "drift_monitor": {
            "keywords": [
                "drift",
                "shift",
                "regime",
                "distribution change",
                "model drift",
            ],
            "tools": ["drift_detect", "risk_hierarchical"],
        },
        "operations": {
            "keywords": [
                "operations",
                "pipeline",
                "ingestion",
                "job",
                "worker",
                "queue",
            ],
            "tools": ["ingestion_runs", "async_jobs_overview"],
        },
        "rdi_explain": {
            "keywords": [
                "rdi",
                "explain score",
                "score driver",
                "why score",
                "weights",
            ],
            "tools": ["rdi_explain", "overview"],
        },
        "knowledge": {
            "keywords": [
                "architecture",
                "how it works",
                "design",
                "explain system",
                "engineering",
                "documentation",
                "docs",
            ],
            "tools": ["overview"],
        },
    }

    DEFAULT_INTENT = "overview"

    def classify(self, message: str) -> IntentResult:
        normalized = _normalize_message(message)
        entities = self._extract_entities(normalized)
        requested_actions = self._extract_requested_actions(normalized, entities)
        if requested_actions:
            entities["requested_actions"] = requested_actions

        if not normalized:
            return IntentResult(
                name=self.DEFAULT_INTENT,
                confidence=0.2,
                entities=entities,
                tool_plan=list(self.INTENT_SPECS[self.DEFAULT_INTENT]["tools"]),
                rationale="Empty message fallback.",
            )

        if self._is_greeting(normalized):
            return IntentResult(
                name="greeting",
                confidence=0.99,
                entities=entities,
                tool_plan=[],
                rationale="Greeting detected.",
            )

        scores: Dict[str, float] = {}
        for intent_name, spec in self.INTENT_SPECS.items():
            score = 0.0
            for phrase in spec["keywords"]:
                if self._contains_phrase(normalized, phrase):
                    score += 2.0 if " " in phrase else 1.0
            if (
                intent_name == "analytics_summary"
                and any(token in normalized for token in ("analytics", "analysis", "trend"))
                and "month" in normalized
            ):
                score += 2.5
            if (
                intent_name == "visualization"
                and any(
                    token in normalized
                    for token in (
                        "graph",
                        "chart",
                        "plot",
                        "heatmap",
                        "visualize",
                        "visualization",
                    )
                )
            ):
                score += 2.8
            if normalized.startswith("why ") and intent_name in {"risk_analysis", "rdi_explain"}:
                score += 1.5
            if normalized.endswith("?"):
                score += 0.25
            scores[intent_name] = score

        ranked: List[Tuple[str, float]] = sorted(
            scores.items(),
            key=lambda item: item[1],
            reverse=True,
        )
        top_intent, top_score = ranked[0]
        second_score = ranked[1][1] if len(ranked) > 1 else 0.0

        if top_score <= 0:
            top_intent = self.DEFAULT_INTENT
            top_score = 0.5
            second_score = 0.0

        confidence = 0.45 + min(0.45, (top_score * 0.08)) + min(0.1, max(0.0, (top_score - second_score) * 0.03))
        confidence = round(min(0.98, confidence), 3)

        return IntentResult(
            name=top_intent,
            confidence=confidence,
            entities=entities,
            tool_plan=list(self.INTENT_SPECS[top_intent]["tools"]),
            rationale=f"Intent score={round(top_score, 2)} margin={round(top_score - second_score, 2)}",
        )

    @staticmethod
    def _extract_entities(normalized: str) -> Dict[str, Any]:
        entities: Dict[str, Any] = {}
        if not normalized:
            return entities

        horizon_days = 90
        month_count = 6
        day_match = re.search(r"\b(\d{1,3})\s*(day|days)\b", normalized)
        month_match = re.search(r"\b(\d{1,2})\s*(month|months)\b", normalized)
        explicit_last_months = re.search(r"\b(last|past|previous)\s+(\d{1,2})\s*(month|months)\b", normalized)
        if explicit_last_months:
            month_match = explicit_last_months

        if day_match:
            day_value = _clamp_int(int(day_match.group(1)), 30, 365)
            horizon_days = _clamp_int(day_value, 30, 180)
            month_count = _clamp_int(max(1, round(day_value / 30)), 1, 24)
        elif month_match:
            month_count = _clamp_int(int(month_match.group(2) if explicit_last_months else month_match.group(1)), 1, 24)
            horizon_days = _clamp_int(month_count * 30, 30, 180)
        elif "quarter" in normalized:
            horizon_days = 90
            month_count = 3
        elif "year" in normalized:
            horizon_days = 180
            month_count = 12

        entities["horizon_days"] = horizon_days
        entities["month_count"] = month_count

        chart_type = "auto"
        if "heatmap" in normalized:
            chart_type = "heatmap"
        elif "pie" in normalized or "donut" in normalized:
            chart_type = "pie"
        elif "bar" in normalized or "histogram" in normalized:
            chart_type = "bar"
        elif "area" in normalized:
            chart_type = "area"
        elif "scatter" in normalized:
            chart_type = "scatter"
        elif "line" in normalized:
            chart_type = "line"
        entities["chart_type"] = chart_type
        entities["chart_scope"] = (
            "hourly"
            if any(token in normalized for token in ("hour", "hourly"))
            else "monthly"
        )

        sim_match = re.search(r"\b(\d{2,5})\s*(sim|simulation|simulations)\b", normalized)
        entities["simulations"] = (
            _clamp_int(int(sim_match.group(1)), 100, 5000)
            if sim_match
            else 400
        )

        top_k_match = re.search(r"\btop\s*(\d{1,2})\b", normalized)
        entities["top_k"] = _clamp_int(int(top_k_match.group(1)), 1, 10) if top_k_match else 3

        threshold_match = re.search(r"\b(alert|threshold)\s*(?:at|is|=)?\s*(\d{1,3})\b", normalized)
        entities["alert_threshold"] = (
            float(_clamp_int(int(threshold_match.group(2)), 1, 100))
            if threshold_match
            else 45.0
        )

        year_match = re.search(r"\b(20\d{2})\b", normalized)
        if year_match:
            year_value = int(year_match.group(1))
            if 2000 <= year_value <= 2100:
                entities["year"] = year_value

        dataset_match = re.search(r"\bdataset\s*[:=]?\s*([a-z0-9_-]+)\b", normalized)
        entities["dataset"] = dataset_match.group(1) if dataset_match else "sales_batches"
        entities["source_type"] = "csv"
        entities["include_ingestion"] = "without ingestion" not in normalized

        return entities

    @staticmethod
    def _is_greeting(normalized: str) -> bool:
        if not normalized:
            return False
        if len(normalized) > 40:
            return False
        return bool(
            re.fullmatch(
                r"(hi|hii+|hello+|hey+|namaste|good morning|good afternoon|good evening|yo+|hola|thanks?|thank you)",
                normalized,
            )
        )

    @staticmethod
    def _contains_phrase(normalized: str, phrase: str) -> bool:
        phrase = (phrase or "").strip().lower()
        if not phrase:
            return False
        if " " in phrase:
            return phrase in normalized
        return bool(re.search(rf"\b{re.escape(phrase)}\b", normalized))

    @staticmethod
    def _extract_requested_actions(normalized: str, entities: Dict[str, Any]) -> List[Dict[str, Any]]:
        actions: List[Dict[str, Any]] = []
        if not normalized:
            return actions

        wants_policy_run = bool(
            re.search(
                r"\b(run|execute|apply)\s+.*\b(policy|strategy)\b",
                normalized,
            )
        )
        if wants_policy_run:
            actions.append(
                {
                    "action": "policy_run",
                    "params": {
                        "top_k": int(entities.get("top_k", 3)),
                        "iterations": int(max(100, min(10000, entities.get("simulations", 10000)))),
                    },
                }
            )

        wants_pipeline = bool(
            re.search(
                r"\b(run|start|execute)\s+.*\b(full\s+pipeline|pipeline)\b",
                normalized,
            )
        ) or ("run pipeline" in normalized)
        if wants_pipeline:
            actions.append(
                {
                    "action": "warehouse_pipeline",
                    "params": {
                        "dataset": str(entities.get("dataset", "sales_batches")),
                        "source_type": str(entities.get("source_type", "csv")),
                        "include_ingestion": bool(entities.get("include_ingestion", True)),
                    },
                }
            )

        return actions
