from __future__ import annotations

from datetime import date
from typing import Any, Dict

from sqlalchemy.orm import Session

from app.services.intelligence.forecast_service import ForecastService
from app.services.kpi_engine import KPIEngine


class ForecastingModuleService:
    def __init__(self, db: Session, company_id: int):
        self.db = db
        self.company_id = company_id
        self.kpi = KPIEngine(db)
        self.forecast = ForecastService(db)

    def growth_engine(self, as_of_date: date | None = None) -> Dict[str, Any]:
        return {
            "growth_metrics": self.kpi.growth_metrics(company_id=self.company_id, as_of_date=as_of_date),
            "monthly_trend": self.kpi.monthly_trend(company_id=self.company_id, as_of_date=as_of_date),
            "forecast_3m": self.forecast.forecast_3m(company_id=self.company_id, as_of_date=as_of_date),
        }

    def forecasting_dashboard(
        self,
        horizon_days: int = 90,
        simulations: int = 400,
        as_of_date: date | None = None,
    ) -> Dict[str, Any]:
        return {
            "forecast_3m": self.forecast.forecast_3m(
                company_id=self.company_id,
                horizon_days=horizon_days,
                simulations=simulations,
                as_of_date=as_of_date,
            ),
            "monthly_trend": self.kpi.monthly_trend(company_id=self.company_id, as_of_date=as_of_date),
        }
