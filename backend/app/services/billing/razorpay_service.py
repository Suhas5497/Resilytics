from __future__ import annotations

import json
import logging
import os
from typing import Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models.company import Company
from app.services.billing.plan_limits import VALID_RAZORPAY_PLANS, canonical_plan_name

logger = logging.getLogger(__name__)

# Razorpay subscriptions are created with this many billing cycles.
# 120 = 10 years monthly — effectively open-ended for a SaaS.
_SUBSCRIPTION_TOTAL_COUNT = 120


def _client():
    """Lazy-load Razorpay client; raises 503 if credentials are missing."""
    try:
        import razorpay
    except ImportError:
        raise HTTPException(status_code=503, detail="Razorpay SDK is not installed.")
    key_id = os.getenv("RAZORPAY_KEY_ID", "")
    key_secret = os.getenv("RAZORPAY_KEY_SECRET", "")
    if not key_id or not key_secret:
        raise HTTPException(status_code=503, detail="Razorpay credentials are not configured.")
    return razorpay.Client(auth=(key_id, key_secret))


def _plan_ids() -> dict[str, str]:
    return {
        "pro": os.getenv("RAZORPAY_PLAN_ID_PRO", ""),
        "enterprise": os.getenv("RAZORPAY_PLAN_ID_ENTERPRISE", ""),
    }


def _webhook_secret() -> str:
    secret = os.getenv("RAZORPAY_WEBHOOK_SECRET", "")
    if not secret:
        raise HTTPException(status_code=503, detail="RAZORPAY_WEBHOOK_SECRET is not configured.")
    return secret


class RazorpayService:
    def __init__(self, db: Session) -> None:
        self._db = db

    def _get_company(self, company_id: int) -> Company:
        company = self._db.query(Company).filter(Company.id == company_id).first()
        if not company:
            raise HTTPException(status_code=404, detail="Company not found.")
        return company

    # ------------------------------------------------------------------
    # Create subscription
    # ------------------------------------------------------------------

    def create_subscription(
        self,
        company_id: int,
        user_email: str,
        user_name: str,
        plan: str,
    ) -> dict:
        plan = canonical_plan_name(plan)
        if plan not in VALID_RAZORPAY_PLANS:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid plan '{plan}'. Choose 'pro' or 'enterprise'.",
            )

        plan_id = _plan_ids().get(plan, "")
        if not plan_id:
            raise HTTPException(
                status_code=503,
                detail=f"Razorpay plan ID for '{plan}' is not configured (RAZORPAY_PLAN_ID_{plan.upper()}).",
            )

        client = _client()
        company = self._get_company(company_id)

        # Get or create Razorpay customer
        customer_id = company.razorpay_customer_id
        if not customer_id:
            customer = client.customer.create({
                "name": user_name or company.name,
                "email": user_email,
                "notes": {
                    "company_id": str(company_id),
                    "company_name": company.name,
                },
            })
            customer_id = customer["id"]
            company.razorpay_customer_id = customer_id
            self._db.commit()

        # Create subscription
        subscription = client.subscription.create({
            "plan_id": plan_id,
            "customer_id": customer_id,
            "total_count": _SUBSCRIPTION_TOTAL_COUNT,
            "notes": {
                "company_id": str(company_id),
                "plan": plan,
            },
        })

        company.razorpay_subscription_id = subscription["id"]
        # Mark as pending until the first webhook confirms activation
        company.subscription_status = "pending"
        self._db.commit()

        logger.info(
            "razorpay_subscription_created company_id=%s plan=%s sub_id=%s",
            company_id, plan, subscription["id"],
        )

        return {
            "subscription_id": subscription["id"],
            "short_url": subscription.get("short_url"),
            "status": subscription.get("status"),
            "plan": plan,
        }

    # ------------------------------------------------------------------
    # Cancel subscription
    # ------------------------------------------------------------------

    def cancel_subscription(self, company_id: int) -> dict:
        company = self._get_company(company_id)
        if not company.razorpay_subscription_id:
            raise HTTPException(
                status_code=400,
                detail="No active Razorpay subscription found for this account.",
            )

        client = _client()
        # cancel_at_cycle_end=1 → cancels at end of current billing period (graceful)
        result = client.subscription.cancel(
            company.razorpay_subscription_id,
            {"cancel_at_cycle_end": 1},
        )

        company.subscription_status = "cancel_scheduled"
        self._db.commit()

        logger.info(
            "razorpay_subscription_cancel_scheduled company_id=%s sub_id=%s",
            company_id, company.razorpay_subscription_id,
        )

        return {
            "subscription_id": company.razorpay_subscription_id,
            "status": result.get("status"),
            "message": "Subscription will be cancelled at the end of the current billing period.",
        }

    # ------------------------------------------------------------------
    # Subscription info
    # ------------------------------------------------------------------

    def get_subscription_info(self, company_id: int) -> dict:
        company = self._get_company(company_id)
        info: dict = {
            "plan": company.subscription_plan or "free",
            "status": company.subscription_status or "active",
            "razorpay_customer_id": company.razorpay_customer_id,
            "razorpay_subscription_id": company.razorpay_subscription_id,
            "managed_by_razorpay": bool(company.razorpay_subscription_id),
        }
        if company.razorpay_subscription_id:
            try:
                client = _client()
                sub = client.subscription.fetch(company.razorpay_subscription_id)
                info["current_end"] = sub.get("current_end")
                info["charge_at"] = sub.get("charge_at")
                info["remaining_count"] = sub.get("remaining_count")
            except Exception:
                pass  # Non-fatal — return what we have from DB
        return info

    # ------------------------------------------------------------------
    # Webhook
    # ------------------------------------------------------------------

    def handle_webhook(self, payload: bytes, signature: str) -> dict:
        import razorpay

        body_str = payload.decode("utf-8")
        client = _client()

        try:
            client.utility.verify_webhook_signature(body_str, signature, _webhook_secret())
        except razorpay.errors.SignatureVerificationError:
            raise HTTPException(status_code=400, detail="Invalid Razorpay webhook signature.")

        event = json.loads(body_str)
        event_type: str = event.get("event", "")
        payload_data: dict = event.get("payload", {})

        if event_type == "subscription.activated":
            self._on_subscription_activated(payload_data)
        elif event_type == "subscription.charged":
            self._on_subscription_charged(payload_data)
        elif event_type == "subscription.cancelled":
            self._on_subscription_cancelled(payload_data)
        elif event_type == "payment.failed":
            self._on_payment_failed(payload_data)

        return {"received": True, "event": event_type}

    # ------------------------------------------------------------------
    # Private webhook handlers
    # ------------------------------------------------------------------

    def _sub_entity(self, payload: dict) -> dict:
        return (payload.get("subscription") or {}).get("entity") or {}

    def _company_by_notes(self, notes: dict) -> Optional[Company]:
        company_id_str = (notes or {}).get("company_id")
        if not company_id_str:
            return None
        try:
            return self._db.query(Company).filter(Company.id == int(company_id_str)).first()
        except (TypeError, ValueError):
            return None

    def _company_by_subscription_id(self, sub_id: str) -> Optional[Company]:
        if not sub_id:
            return None
        return (
            self._db.query(Company)
            .filter(Company.razorpay_subscription_id == sub_id)
            .first()
        )

    def _on_subscription_activated(self, payload: dict) -> None:
        sub = self._sub_entity(payload)
        notes = sub.get("notes") or {}
        company = self._company_by_notes(notes) or self._company_by_subscription_id(sub.get("id", ""))
        if not company:
            return
        plan = canonical_plan_name(notes.get("plan", "pro"))
        company.subscription_plan = plan if plan in VALID_RAZORPAY_PLANS else "pro"
        company.subscription_status = "active"
        company.razorpay_subscription_id = sub.get("id") or company.razorpay_subscription_id
        self._db.commit()
        logger.info("razorpay_subscription_activated company_id=%s plan=%s", company.id, plan)

    def _on_subscription_charged(self, payload: dict) -> None:
        sub = self._sub_entity(payload)
        notes = sub.get("notes") or {}
        company = self._company_by_notes(notes) or self._company_by_subscription_id(sub.get("id", ""))
        if not company:
            return
        company.subscription_status = "active"
        self._db.commit()
        logger.info("razorpay_subscription_charged company_id=%s", company.id)

    def _on_subscription_cancelled(self, payload: dict) -> None:
        sub = self._sub_entity(payload)
        notes = sub.get("notes") or {}
        company = self._company_by_notes(notes) or self._company_by_subscription_id(sub.get("id", ""))
        if not company:
            return
        company.subscription_plan = "free"
        company.subscription_status = "cancelled"
        self._db.commit()
        logger.info("razorpay_subscription_cancelled company_id=%s", company.id)

    def _on_payment_failed(self, payload: dict) -> None:
        payment = (payload.get("payment") or {}).get("entity") or {}
        sub_id = payment.get("subscription_id", "")
        company = self._company_by_subscription_id(sub_id)
        if not company:
            return
        company.subscription_status = "past_due"
        self._db.commit()
        logger.warning("razorpay_payment_failed company_id=%s sub_id=%s", company.id, sub_id)
