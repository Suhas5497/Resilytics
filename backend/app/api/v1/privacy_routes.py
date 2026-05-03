from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.auth import get_current_user, require_admin
from app.database import get_db
from app.services.compliance.privacy_service import PrivacyService

router = APIRouter(prefix="/privacy", tags=["Privacy"])


@router.get("/me/export")
def export_my_data(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    service = PrivacyService(db)
    return service.export_my_data(current_user)


@router.get("/me/requests")
def my_privacy_requests(
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    service = PrivacyService(db)
    return service.list_requests(current_user, limit=limit)


@router.post("/me/delete")
def delete_my_account(
    confirm: bool = Query(default=False),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    if not confirm:
        raise HTTPException(status_code=400, detail="Set confirm=true to delete the account.")
    service = PrivacyService(db)
    return service.delete_my_account(current_user)


@router.post("/ccpa/do-not-sell")
def set_do_not_sell(
    enabled: bool = Query(default=True),
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
):
    service = PrivacyService(db)
    try:
        return service.set_ccpa_do_not_sell(current_user, enabled=enabled)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
