from __future__ import annotations

from typing import Dict

from sqlalchemy.orm import Session

from app.models.company import Company


class SubscriptionModuleService:
    def __init__(self, db: Session, company_id: int):
        self.db = db
        self.company_id = company_id

    def get_subscription(self) -> Dict:
        company = self.db.query(Company).filter(Company.id == self.company_id).first()
        if company is None:
            return {"message": "Company not found."}

        plan = self._normalize_or_default(company.subscription_plan, default="starter", allowed=_ALLOWED_PLANS)
        status = self._normalize_or_default(company.subscription_status, default="active", allowed=_ALLOWED_STATUSES)

        return {
            "company_id": company.id,
            "company_name": company.name,
            "subscription_plan": plan,
            "subscription_status": status,
        }

    def update_subscription(self, plan: str, status: str = "active") -> Dict:
        company = self.db.query(Company).filter(Company.id == self.company_id).first()
        if company is None:
            return {"message": "Company not found."}

        normalized_plan = self._normalize_required(plan, allowed=_ALLOWED_PLANS, label="subscription_plan")
        normalized_status = self._normalize_required(status, allowed=_ALLOWED_STATUSES, label="subscription_status")
        company.subscription_plan = normalized_plan
        company.subscription_status = normalized_status
        self.db.commit()

        return self.get_subscription()

    @staticmethod
    def _normalize_required(value: str | None, *, allowed: set[str], label: str) -> str:
        normalized = str(value or "").strip().lower()
        if normalized not in allowed:
            allowed_values = ", ".join(sorted(allowed))
            raise ValueError(f"{label} must be one of: {allowed_values}.")
        return normalized

    @staticmethod
    def _normalize_or_default(value: str | None, *, default: str, allowed: set[str]) -> str:
        normalized = str(value or "").strip().lower()
        if normalized in allowed:
            return normalized
        return default


_ALLOWED_PLANS = {"starter", "professional", "advanced", "enterprise"}
_ALLOWED_STATUSES = {"active", "trial", "paused", "cancelled"}
