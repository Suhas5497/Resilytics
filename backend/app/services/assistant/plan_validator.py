from __future__ import annotations

from app.services.assistant.contracts import ExecutionPlan
from app.services.assistant.tool_registry import ToolRegistry


class PlanValidator:
    MAX_PLAN_LENGTH = 5

    def validate(
        self,
        *,
        plan: ExecutionPlan,
        known_tools: set[str],
        registry: ToolRegistry | None = None,
    ) -> ExecutionPlan:
        if not plan.steps:
            raise ValueError("Execution plan contains no tools.")
        if len(plan.steps) > self.MAX_PLAN_LENGTH:
            raise ValueError("Execution plan exceeds maximum supported length.")

        seen_tools: set[str] = set()
        previous_tool: str | None = None
        for step in plan.steps:
            if step.tool not in known_tools:
                raise ValueError(f"Unknown tool in execution plan: {step.tool}")
            if previous_tool == step.tool:
                raise ValueError(f"Execution plan repeats tool '{step.tool}' consecutively.")
            if step.tool in seen_tools and step.tool not in {"get_risk_drivers"}:
                raise ValueError(f"Execution plan contains repeated tool '{step.tool}'.")
            seen_tools.add(step.tool)
            previous_tool = step.tool

        async_tools = [step.tool for step in plan.steps if step.async_allowed]
        if len(async_tools) > 1:
            raise ValueError("Execution plan contains multiple async tools in one request.")

        if registry is not None:
            executed: set[str] = set()
            for step in plan.steps:
                spec = registry.get(step.tool)
                if spec.requires_async and not step.async_allowed:
                    raise ValueError(f"Execution plan marks async-only tool '{step.tool}' as synchronous.")
                missing_dependencies = [dep for dep in spec.tool_dependencies if dep not in executed]
                if missing_dependencies:
                    raise ValueError(
                        f"Execution plan uses tool '{step.tool}' before dependencies are satisfied: {', '.join(missing_dependencies)}."
                    )
                executed.add(step.tool)
        return plan
