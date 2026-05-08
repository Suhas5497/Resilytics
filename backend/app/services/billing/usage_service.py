from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.company import Company
from app.models.fact_usage_event import FactUsageEvent
from app.services.billing.plan_limits import (
    RESOURCE_LIFETIME,
    RESOURCE_MONTHLY,
    PlanLimit,
    resolve_plan,
)

logger = logging.getLogger(__name__)


def _current_period() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m")


class UsageService:
    def __init__(self, db: Session) -> None:
        self._db = db

    # ------------------------------------------------------------------
    # Recording
    # ------------------------------------------------------------------

    def record(
        self,
        company_id: int,
        event_type: str,
        quantity: int = 1,
        metadata: Optional[dict[str, Any]] = None,
    ) -> None:
        event = FactUsageEvent(
            company_id=company_id,
            event_type=event_type,
            quantity=quantity,
            period_month=_current_period(),
            metadata_json=json.dumps(metadata) if metadata else None,
        )
        self._db.add(event)
        try:
            self._db.commit()
        except Exception:
            self._db.rollback()
            logger.exception("usage_record_failed company_id=%s event=%s", company_id, event_type)

    # ------------------------------------------------------------------
    # Querying
    # ------------------------------------------------------------------

    def monthly_usage(self, company_id: int, period: Optional[str] = None) -> dict[str, int]:
        period = period or _current_period()
        rows = (
            self._db.query(FactUsageEvent.event_type, func.sum(FactUsageEvent.quantity))
            .filter(
                FactUsageEvent.company_id == company_id,
                FactUsageEvent.period_month == period,
            )
            .group_by(FactUsageEvent.event_type)
            .all()
        )
        return {event_type: int(total or 0) for event_type, total in rows}

    def lifetime_usage(self, company_id: int) -> dict[str, int]:
        rows = (
            self._db.query(FactUsageEvent.event_type, func.sum(FactUsageEvent.quantity))
            .filter(FactUsageEvent.company_id == company_id)
            .group_by(FactUsageEvent.event_type)
            .all()
        )
        return {event_type: int(total or 0) for event_type, total in rows}

    def seat_count(self, company_id: int) -> int:
        from app.models.user import User
        return (
            self._db.query(func.count(User.id))
            .filter(User.company_id == company_id, User.role != "deleted")
            .scalar()
            or 0
        )

    # ------------------------------------------------------------------
    # Enforcement
    # ------------------------------------------------------------------

    def check_and_raise(self, company_id: int, resource: str) -> None:
        """
        Raise HTTP 402 if the tenant has exceeded their plan limit for `resource`.

        Monthly resources: ai_queries, shock_simulations, scenario_simulations
        Lifetime resources: rows_ingested
        """
        company = self._db.query(Company).filter(Company.id == company_id).first()
        if not company:
            return

        plan: PlanLimit = resolve_plan(company.subscription_plan or "free")

        if resource in RESOURCE_MONTHLY:
            limit_attr = RESOURCE_MONTHLY[resource]
            limit: Optional[int] = plan.limit_for(limit_attr)
            if limit is None:
                return  # unlimited
            if limit == 0:
                raise HTTPException(
                    status_code=402,
                    detail={
                        "error": "plan_limit_exceeded",
                        "resource": resource,
                        "limit": 0,
                        "used": 0,
                        "plan": company.subscription_plan,
                        "message": (
                            f"{resource.replace('_', ' ').title()} is not available on the "
                            f"{plan.display_name} plan. Upgrade to Pro to unlock this feature."
                        ),
                    },
                )
            current = self.monthly_usage(company_id).get(resource, 0)
            if current >= limit:
                raise HTTPException(
                    status_code=402,
                    detail={
                        "error": "plan_limit_exceeded",
                        "resource": resource,
                        "limit": limit,
                        "used": current,
                        "plan": company.subscription_plan,
                        "message": (
                            f"Monthly {resource.replace('_', ' ')} limit of {limit} reached. "
                            f"Upgrade your plan to continue."
                        ),
                    },
                )

        elif resource in RESOURCE_LIFETIME:
            limit_attr = RESOURCE_LIFETIME[resource]
            limit = plan.limit_for(limit_attr)
            if limit is None:
                return
            current = self.lifetime_usage(company_id).get(resource, 0)
            if current >= limit:
                raise HTTPException(
                    status_code=402,
                    detail={
                        "error": "plan_limit_exceeded",
                        "resource": resource,
                        "limit": limit,
                        "used": current,
                        "plan": company.subscription_plan,
                        "message": (
                            f"Row ingestion limit of {limit:,} reached on the {plan.display_name} plan. "
                            f"Upgrade to Pro for unlimited data ingestion."
                        ),
                    },
                )

    def usage_summary(self, company_id: int) -> dict:
        """Full usage summary for the /usage/summary endpoint."""
        company = self._db.query(Company).filter(Company.id == company_id).first()
        plan = resolve_plan(company.subscription_plan if company else "free")
        monthly = self.monthly_usage(company_id)
        lifetime = self.lifetime_usage(company_id)
        seats = self.seat_count(company_id)
        period = _current_period()

        def _entry(used: int, limit: Optional[int]) -> dict:
            return {
                "used": used,
                "limit": limit,
                "unlimited": limit is None,
                "remaining": None if limit is None else max(0, limit - used),
                "pct_used": None if limit is None else round(used / limit * 100, 1) if limit > 0 else 100,
            }

        return {
            "plan": company.subscription_plan if company else "free",
            "plan_display": plan.display_name,
            "billing_period": period,
            "usage": {
                "seats": _entry(seats, plan.max_seats),
                "rows_ingested_total": _entry(
                    lifetime.get("rows_ingested", 0), plan.max_rows_total
                ),
                "ai_queries_this_month": _entry(
                    monthly.get("ai_queries", 0), plan.max_ai_queries_monthly
                ),
                "shock_simulations_this_month": _entry(
                    monthly.get("shock_simulations", 0), plan.max_shock_simulations_monthly
                ),
                "scenario_simulations_this_month": _entry(
                    monthly.get("scenario_simulations", 0), plan.max_scenario_simulations_monthly
                ),
            },
            "features": sorted(plan.features),
        }
