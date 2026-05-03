from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import secrets
from typing import Any, Dict, List

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.auth import hash_password
from app.models.company import Company
from app.models.fact_async_job import FactAsyncJob
from app.models.fact_ingestion_run import FactIngestionRun
from app.models.fact_kpi_snapshot import FactKpiSnapshot
from app.models.fact_privacy_request import FactPrivacyRequest
from app.models.fact_sales import FactSales
from app.models.user import User
from app.services.audit_service import write_audit_event


def _mask_email(email: str, user_id: int) -> str:
    digest = hashlib.sha256(f"{email}|{user_id}|deleted".encode("utf-8")).hexdigest()[:12]
    return f"deleted_user_{user_id}_{digest}@deleted.local"


class PrivacyService:
    def __init__(self, db: Session):
        self.db = db

    def _company_stats(self, company_id: int) -> Dict[str, int]:
        return {
            "sales_rows": int(
                self.db.query(func.count(FactSales.id))
                .filter(FactSales.company_id == company_id)
                .scalar()
                or 0
            ),
            "kpi_snapshots": int(
                self.db.query(func.count(FactKpiSnapshot.id))
                .filter(FactKpiSnapshot.company_id == company_id)
                .scalar()
                or 0
            ),
            "ingestion_runs": int(
                self.db.query(func.count(FactIngestionRun.id))
                .filter(FactIngestionRun.company_id == company_id)
                .scalar()
                or 0
            ),
            "async_jobs": int(
                self.db.query(func.count(FactAsyncJob.id))
                .filter(FactAsyncJob.company_id == company_id)
                .scalar()
                or 0
            ),
        }

    def export_my_data(self, user: User) -> Dict[str, Any]:
        company = self.db.query(Company).filter(Company.id == user.company_id).first()
        payload: Dict[str, Any] = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "user": {
                "id": int(user.id),
                "email": user.email,
                "company_id": int(user.company_id),
                "role": user.role,
                "created_at": str(user.created_at) if user.created_at else None,
                "last_login_at": str(user.last_login_at) if user.last_login_at else None,
            },
            "company": None,
        }

        if company is not None:
            payload["company"] = {
                "id": int(company.id),
                "name": company.name,
                "industry": company.industry,
                "country": company.country,
                "subscription_plan": company.subscription_plan,
                "subscription_status": company.subscription_status,
                "ccpa_do_not_sell": bool(company.ccpa_do_not_sell),
                "privacy_contact_email": company.privacy_contact_email,
                "created_at": str(company.created_at) if company.created_at else None,
                "stats": self._company_stats(company.id),
            }

        row = FactPrivacyRequest(
            company_id=user.company_id,
            user_id=user.id,
            request_type="export",
            status="completed",
            response_json=json.dumps(payload, sort_keys=True),
            completed_at=datetime.now(timezone.utc),
        )
        self.db.add(row)
        write_audit_event(
            self.db,
            event_type="privacy_export",
            company_id=user.company_id,
            user_id=user.id,
            metadata={"privacy_request_id": None},
        )
        self.db.commit()
        return payload

    def list_requests(self, user: User, limit: int = 50) -> List[Dict[str, Any]]:
        rows = (
            self.db.query(FactPrivacyRequest)
            .filter(FactPrivacyRequest.user_id == user.id)
            .order_by(FactPrivacyRequest.requested_at.desc())
            .limit(max(1, min(200, limit)))
            .all()
        )
        return [
            {
                "id": int(r.id),
                "request_type": r.request_type,
                "status": r.status,
                "requested_at": str(r.requested_at) if r.requested_at else None,
                "completed_at": str(r.completed_at) if r.completed_at else None,
            }
            for r in rows
        ]

    def set_ccpa_do_not_sell(self, user: User, enabled: bool) -> Dict[str, Any]:
        company = self.db.query(Company).filter(Company.id == user.company_id).first()
        if company is None:
            raise ValueError("Company not found.")

        company.ccpa_do_not_sell = bool(enabled)
        if not company.privacy_contact_email:
            company.privacy_contact_email = user.email

        self.db.add(
            FactPrivacyRequest(
                company_id=user.company_id,
                user_id=user.id,
                request_type="do_not_sell",
                status="completed",
                response_json=json.dumps({"ccpa_do_not_sell": bool(enabled)}, sort_keys=True),
                completed_at=datetime.now(timezone.utc),
            )
        )
        write_audit_event(
            self.db,
            event_type="privacy_do_not_sell_update",
            company_id=user.company_id,
            user_id=user.id,
            metadata={"enabled": bool(enabled)},
        )
        self.db.commit()
        return {
            "company_id": user.company_id,
            "ccpa_do_not_sell": bool(company.ccpa_do_not_sell),
            "privacy_contact_email": company.privacy_contact_email,
        }

    def delete_my_account(self, user: User) -> Dict[str, Any]:
        now = datetime.now(timezone.utc)
        original_email = user.email or f"user_{user.id}@unknown.local"

        user.email = _mask_email(original_email, user.id)
        user.password_hash = hash_password(secrets.token_urlsafe(32))
        user.failed_login_attempts = 0
        user.locked_until = now
        user.last_failed_login_at = now
        user.role = "deleted"

        company = self.db.query(Company).filter(Company.id == user.company_id).first()
        if company is not None:
            if company.privacy_contact_email == original_email:
                company.privacy_contact_email = None

        self.db.add(
            FactPrivacyRequest(
                company_id=user.company_id,
                user_id=user.id,
                request_type="delete",
                status="completed",
                response_json=json.dumps(
                    {
                        "message": "Account anonymized and access revoked.",
                        "anonymized_email": user.email,
                    },
                    sort_keys=True,
                ),
                completed_at=now,
            )
        )
        write_audit_event(
            self.db,
            event_type="privacy_delete_account",
            severity="warning",
            company_id=user.company_id,
            user_id=user.id,
        )
        self.db.commit()
        return {
            "message": "Account anonymized and access revoked.",
            "user_id": user.id,
        }
