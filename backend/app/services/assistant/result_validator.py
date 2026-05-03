from __future__ import annotations

from typing import Any, Iterable

from app.services.assistant.contracts import ToolExecutionResult


class ResultValidator:
    REQUIRED_FIELDS = {
        "problem",
        "cause",
        "impact",
        "strategic_insight",
        "decision_priority",
        "recommended_decision",
        "expected_outcome",
        "confidence_level",
        "confidence_interpretation",
        "supporting_metrics",
        "assumptions",
        "tool_trace",
        "llm_used",
    }

    def validate_tool_results(self, tool_results: list[ToolExecutionResult]) -> None:
        if not tool_results:
            raise ValueError("No tool results were produced.")
        first_error = next((item.error for item in tool_results if item.status != "ok" and item.error), None)
        if first_error:
            raise ValueError(first_error)
        if all(item.status != "ok" for item in tool_results):
            raise ValueError("assistant_tools_failed")

    def validate_response(self, *, response: dict[str, Any], tool_results: list[ToolExecutionResult]) -> None:
        missing = [field for field in self.REQUIRED_FIELDS if field not in response]
        if missing:
            raise ValueError(f"Structured response missing fields: {', '.join(sorted(missing))}")

        numeric_facts = list(self._numeric_values([item.data for item in tool_results if item.data is not None]))
        for section_name in ("impact", "expected_outcome", "supporting_metrics"):
            for value in self._numeric_values(response.get(section_name)):
                if not self._matches_fact(value, numeric_facts):
                    raise ValueError(f"Numeric response value {value} in '{section_name}' is not backed by tool outputs.")

    def _numeric_values(self, value: Any) -> Iterable[float]:
        if isinstance(value, bool):
            return
        if isinstance(value, (int, float)):
            yield float(value)
            return
        if isinstance(value, dict):
            for item in value.values():
                yield from self._numeric_values(item)
            return
        if isinstance(value, list):
            for item in value:
                yield from self._numeric_values(item)

    @staticmethod
    def _matches_fact(value: float, numeric_facts: list[float]) -> bool:
        rounded = round(float(value), 4)
        for fact in numeric_facts:
            if abs(round(float(fact), 4) - rounded) <= 0.011:
                return True
        return False
