from __future__ import annotations

from datetime import date
from unittest.mock import MagicMock, patch

from app.services.kpi_service import get_kpi_snapshot, get_monthly_revenue_trend


def test_get_kpi_snapshot_forwards_as_of_date():
    db = object()
    anchor = date(2026, 1, 31)
    expected = {"total_revenue": 1250.0}
    engine = MagicMock()
    engine.revenue_snapshot.return_value = expected

    with patch("app.services.kpi_service.KPIEngine", return_value=engine) as engine_class:
        result = get_kpi_snapshot(db, company_id=7, as_of_date=anchor)

    engine_class.assert_called_once_with(db)
    engine.revenue_snapshot.assert_called_once_with(company_id=7, as_of_date=anchor)
    assert result == expected


def test_get_monthly_revenue_trend_forwards_year_and_as_of_date():
    db = object()
    anchor = date(2026, 2, 28)
    expected = [{"year": 2026, "month": 2, "revenue": 980.0}]
    engine = MagicMock()
    engine.monthly_trend.return_value = expected

    with patch("app.services.kpi_service.KPIEngine", return_value=engine) as engine_class:
        result = get_monthly_revenue_trend(
            db,
            company_id=9,
            year=2026,
            as_of_date=anchor,
        )

    engine_class.assert_called_once_with(db)
    engine.monthly_trend.assert_called_once_with(
        company_id=9,
        year=2026,
        as_of_date=anchor,
    )
    assert result == expected
