from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.database import get_db
from app.models.user import User
from app.services.billing.usage_service import UsageService

router = APIRouter(prefix="/usage", tags=["Usage"])


@router.get("/summary")
def usage_summary(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Returns the current tenant's usage vs plan limits for the current billing period.
    """
    return UsageService(db).usage_summary(int(current_user.company_id))
