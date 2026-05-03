from __future__ import annotations

from datetime import date
from typing import Optional

from sqlalchemy.orm import Session

from app.services.kpi_engine import KPIEngine


def get_kpi_snapshot(
    db: Session,
    company_id: int = 1,
    as_of_date: date | None = None,
):
    """
    Backward-compatible wrapper around KPIEngine.
    """
    return KPIEngine(db).revenue_snapshot(company_id=company_id, as_of_date=as_of_date)


def get_monthly_revenue_trend(
    db: Session,
    company_id: int = 1,
    year: Optional[int] = None,
    as_of_date: date | None = None,
):
    """
    Backward-compatible wrapper around KPIEngine.
    """
    return KPIEngine(db).monthly_trend(
        company_id=company_id,
        year=year,
        as_of_date=as_of_date,
    )
