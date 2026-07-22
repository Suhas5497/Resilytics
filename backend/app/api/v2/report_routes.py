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
    format: str = Query(default="pdf", pattern="^(pdf|md|json)$"),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    report = ExecutiveReportService(db).get(
        company_id=current_user.company_id,
        report_id=report_id,
    )
    if report is None:
        raise HTTPException(status_code=404, detail="Executive report not found.")

    if format == "json":
        import json

        content = json.dumps(report.get("payload"), indent=2, sort_keys=True).encode("utf-8")
        media_type = "application/json"
        filename = f"resilytics_executive_report_{report_id}.json"
    elif format == "md":
        content = (report.get("artifact_markdown") or "").encode("utf-8")
        media_type = "text/markdown"
        filename = f"resilytics_executive_report_{report_id}.md"
    else:  # pdf — a real text-based document rendered from the payload
        from app.models.company import Company
        from app.services.reporting.executive_report_pdf import render_executive_report_pdf

        company = db.query(Company).filter(Company.id == current_user.company_id).first()
        period_start = _parse_iso_date(report.get("period_start"))
        period_end = _parse_iso_date(report.get("period_end"))
        content = render_executive_report_pdf(
            report.get("payload") or {},
            company_name=(company.name if company and company.name else "Your Company"),
            period_start=period_start,
            period_end=period_end,
            report_type=report.get("report_type") or "board_pack",
        )
        media_type = "application/pdf"
        filename = f"resilytics_executive_report_{report_id}.pdf"

    return StreamingResponse(
        BytesIO(content),
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _parse_iso_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None
