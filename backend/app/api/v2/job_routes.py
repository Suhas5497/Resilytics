from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.database import get_db
from app.services.async_job_service import AsyncJobService

router = APIRouter(prefix="/jobs", tags=["Async Jobs v2"])


@router.get("/{job_id}")
def get_async_job(
    job_id: str,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    payload = AsyncJobService(db).get_job(company_id=current_user.company_id, job_id=job_id)
    if payload is None:
        raise HTTPException(status_code=404, detail="Async job not found.")
    return payload


@router.get("/{job_id}/result")
def get_async_job_result(
    job_id: str,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    payload = AsyncJobService(db).get_result(company_id=current_user.company_id, job_id=job_id)
    if payload is None:
        raise HTTPException(status_code=404, detail="Async job not found.")
    return payload
