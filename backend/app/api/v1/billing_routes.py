from __future__ import annotations

import os

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import get_current_user, require_admin
from app.database import get_db
from app.models.user import User
from app.services.billing.plan_limits import PLAN_LIMITS
from app.services.billing.razorpay_service import RazorpayService

router = APIRouter(prefix="/billing", tags=["Billing"])

_BILLING_COMING_SOON = {"message": "Billing coming soon"}


def _billing_enabled() -> bool:
    """Return True only when RAZORPAY_KEY_ID is set to a non-empty value."""
    return bool(os.getenv("RAZORPAY_KEY_ID", ""))


# ------------------------------------------------------------------
# Schemas
# ------------------------------------------------------------------

class SubscriptionRequest(BaseModel):
    plan: str = Field(pattern="^(pro|enterprise)$")


class CancelRequest(BaseModel):
    confirm: bool = Field(default=False)


# ------------------------------------------------------------------
# Plan catalogue — public, no auth required
# ------------------------------------------------------------------

@router.get("/plans")
def list_plans():
    """Return available pricing plans and their feature limits."""
    return {
        "plans": [
            {
                "plan": key,
                "display_name": p.display_name,
                "price_monthly_inr": p.price_monthly_inr,
                "limits": {
                    "seats": p.max_seats,
                    "rows_total": p.max_rows_total,
                    "ai_queries_monthly": p.max_ai_queries_monthly,
                    "shock_simulations_monthly": p.max_shock_simulations_monthly,
                    "scenario_simulations_monthly": p.max_scenario_simulations_monthly,
                },
                "features": sorted(p.features),
            }
            for key, p in PLAN_LIMITS.items()
        ]
    }


# ------------------------------------------------------------------
# Subscription info
# ------------------------------------------------------------------

@router.get("/subscription")
def get_subscription(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Return current plan, status, and Razorpay subscription details."""
    return RazorpayService(db).get_subscription_info(int(current_user.company_id))


# ------------------------------------------------------------------
# Create subscription
# ------------------------------------------------------------------

@router.post("/create-subscription", status_code=200)
def create_subscription(
    payload: SubscriptionRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    """
    Create a Razorpay subscription for the chosen plan.
    Returns subscription_id and short_url — redirect the user to short_url
    to complete payment on Razorpay's hosted page.
    Returns {"message": "Billing coming soon"} when Razorpay is not configured.
    """
    if not _billing_enabled():
        return _BILLING_COMING_SOON
    return RazorpayService(db).create_subscription(
        company_id=int(current_user.company_id),
        user_email=str(current_user.email or ""),
        user_name=str(getattr(current_user, "full_name", None) or current_user.email or ""),
        plan=payload.plan,
    )


# ------------------------------------------------------------------
# Cancel subscription
# ------------------------------------------------------------------

@router.post("/cancel")
def cancel_subscription(
    payload: CancelRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    """
    Schedule subscription cancellation at end of current billing period.
    Requires confirm=true in the request body.
    Returns {"message": "Billing coming soon"} when Razorpay is not configured.
    """
    if not _billing_enabled():
        return _BILLING_COMING_SOON
    if not payload.confirm:
        raise HTTPException(
            status_code=400,
            detail="Set confirm=true to proceed with cancellation.",
        )
    return RazorpayService(db).cancel_subscription(int(current_user.company_id))


# ------------------------------------------------------------------
# Webhook — no JWT auth, Razorpay HMAC-SHA256 signature verification
# ------------------------------------------------------------------

@router.post("/webhook", include_in_schema=False)
async def razorpay_webhook(
    request: Request,
    db: Session = Depends(get_db),
    x_razorpay_signature: str | None = Header(default=None, alias="x-razorpay-signature"),
):
    if not _billing_enabled():
        return {"received": True, "event": "billing_disabled"}
    if not x_razorpay_signature:
        raise HTTPException(status_code=400, detail="Missing X-Razorpay-Signature header.")
    payload = await request.body()
    return RazorpayService(db).handle_webhook(payload=payload, signature=x_razorpay_signature)
