from __future__ import annotations

from app.services.assistant.contracts import ExecutionPlan


class PolicyEngine:
    RESTRICTED_TOOLS_BY_ROLE = {
        "viewer": {"run_forecast", "run_scenario_simulation", "run_shock_simulation", "get_strategy_rankings"},
    }

    def enforce(
        self,
        *,
        company_id: int,
        user_role: str,
        plan: ExecutionPlan,
    ) -> ExecutionPlan:
        if int(company_id) <= 0:
            raise PermissionError("Tenant context is required for assistant tool execution.")

        normalized_role = str(user_role or "admin").strip().lower()
        restricted = self.RESTRICTED_TOOLS_BY_ROLE.get(normalized_role, set())
        for step in plan.steps:
            if step.tool in restricted:
                raise PermissionError(f"Role '{normalized_role}' is not permitted to use tool '{step.tool}'.")
        return plan
