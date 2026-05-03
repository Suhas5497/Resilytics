from __future__ import annotations

from datetime import date
from io import BytesIO

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import get_current_user, require_admin
from app.database import get_db
from app.services.reporting.executive_report_service import ExecutiveReportService

router = APIRouter(prefix="/reports", tags=["Reports v2"])


class ExecutiveReportGenerateRequest(BaseModel):
    report_type: str = Field(default="board_pack", min_length=2, max_length=40)
    period_start: date | None = None
    period_end: date | None = None


@router.post("/executive/generate")
def generate_executive_report(
    payload: ExecutiveReportGenerateRequest,
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
):
    return ExecutiveReportService(db).generate(
        company_id=current_user.company_id,
        user_id=current_user.id,
        report_type=payload.report_type,
        period_start=payload.period_start,
        period_end=payload.period_end,
        persist=True,
    )


@router.get("/executive/{report_id}")
def get_executive_report(
    report_id: str,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    payload = ExecutiveReportService(db).get(
        company_id=current_user.company_id,
        report_id=report_id,
    )
    if payload is None:
        raise HTTPException(status_code=404, detail="Executive report not found.")
    return payload


@router.get("/executive/{report_id}/download")
def download_executive_report(
    report_id: str,
    format: str = Query(default="md", pattern="^(md|json)$"),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    payload = ExecutiveReportService(db).get(
        company_id=current_user.company_id,
        report_id=report_id,
    )
    if payload is None:
        raise HTTPException(status_code=404, detail="Executive report not found.")

    if format == "json":
        body = payload.get("payload")
        import json

        content = json.dumps(body, indent=2, sort_keys=True).encode("utf-8")
        media_type = "application/json"
        filename = f"resilytics_executive_report_{report_id}.json"
    else:
        content = (payload.get("artifact_markdown") or "").encode("utf-8")
        media_type = "text/markdown"
        filename = f"resilytics_executive_report_{report_id}.md"

    return StreamingResponse(
        BytesIO(content),
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
