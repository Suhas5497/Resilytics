"""
Billing plan definitions — single source of truth.

Plans:
  free        — 1 seat, 10k lifetime rows, 5 AI queries/mo, 3 shock sims/mo
  pro         — 5 seats, unlimited rows, 200 AI/mo, 25 sims/mo each
  enterprise  — unlimited everything

"starter", "professional", "advanced" are legacy aliases resolved at read time.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import FrozenSet, Optional


@dataclass(frozen=True)
class PlanLimit:
    display_name: str
    price_monthly_inr: Optional[int]           # INR, None = contact sales
    max_seats: Optional[int]                   # None = unlimited
    max_rows_total: Optional[int]              # None = unlimited
    max_ai_queries_monthly: Optional[int]      # None = unlimited
    max_shock_simulations_monthly: Optional[int]
    max_scenario_simulations_monthly: Optional[int]
    features: FrozenSet[str] = field(default_factory=frozenset)

    def is_unlimited(self, resource: str) -> bool:
        return getattr(self, resource) is None

    def limit_for(self, resource: str) -> Optional[int]:
        return getattr(self, resource, None)


PLAN_LIMITS: dict[str, PlanLimit] = {
    "free": PlanLimit(
        display_name="Free",
        price_monthly_inr=0,
        max_seats=1,
        max_rows_total=10_000,
        max_ai_queries_monthly=5,
        max_shock_simulations_monthly=3,
        max_scenario_simulations_monthly=0,
        features=frozenset({"kpi_dashboard", "risk_drivers", "shock_simulator"}),
    ),
    "pro": PlanLimit(
        display_name="Pro",
        price_monthly_inr=24900,  # ₹24,900/month
        max_seats=5,
        max_rows_total=None,
        max_ai_queries_monthly=200,
        max_shock_simulations_monthly=25,
        max_scenario_simulations_monthly=25,
        features=frozenset({
            "kpi_dashboard", "risk_drivers", "shock_simulator",
            "scenario_simulator", "ai_copilot", "decision_os",
        }),
    ),
    "enterprise": PlanLimit(
        display_name="Enterprise",
        price_monthly_inr=None,  # Contact sales
        max_seats=None,
        max_rows_total=None,
        max_ai_queries_monthly=None,
        max_shock_simulations_monthly=None,
        max_scenario_simulations_monthly=None,
        features=frozenset({
            "kpi_dashboard", "risk_drivers", "shock_simulator",
            "scenario_simulator", "ai_copilot", "decision_os",
            "priority_support", "sso",
        }),
    ),
}

# Legacy plan name aliases kept for backward compatibility with existing DB rows.
_ALIASES: dict[str, str] = {
    "starter": "free",
    "professional": "pro",
    "advanced": "pro",
}

VALID_RAZORPAY_PLANS = {"pro", "enterprise"}

# Maps plan name → what the monthly usage counter field is called
RESOURCE_MONTHLY = {
    "ai_queries": "max_ai_queries_monthly",
    "shock_simulations": "max_shock_simulations_monthly",
    "scenario_simulations": "max_scenario_simulations_monthly",
}

RESOURCE_LIFETIME = {
    "rows_ingested": "max_rows_total",
}


def resolve_plan(plan_name: str) -> PlanLimit:
    canonical = _ALIASES.get(plan_name, plan_name)
    return PLAN_LIMITS.get(canonical, PLAN_LIMITS["free"])


def canonical_plan_name(plan_name: str) -> str:
    return _ALIASES.get(plan_name, plan_name)
