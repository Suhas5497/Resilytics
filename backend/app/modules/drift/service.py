from __future__ import annotations

from datetime import date
import json
from typing import Any, Dict, List

from sqlalchemy.orm import Session

from app.models.fact_model_drift import FactModelDrift
from app.services.intelligence.drift_service import DriftService


class DriftModuleService:
    def __init__(self, db: Session, company_id: int):
        self.db = db
        self.company_id = company_id
        self.drift = DriftService(db)

    def current(self, alert_threshold: float = 45.0, as_of_date: date | None = None) -> Dict[str, Any]:
        return self.drift.detect(
            company_id=self.company_id,
            persist=False,
            alert_threshold=alert_threshold,
            as_of_date=as_of_date,
        )

    def history(self, limit: int = 30, as_of_date: date | None = None) -> List[Dict[str, Any]]:
        query = self.db.query(FactModelDrift).filter(FactModelDrift.company_id == self.company_id)
        if as_of_date is not None:
            query = query.filter(FactModelDrift.drift_date <= as_of_date)
        rows = (
            query.order_by(FactModelDrift.drift_date.desc())
            .limit(max(1, min(365, limit)))
            .all()
        )
        return [
            {
                "id": row.id,
                "drift_date": str(row.drift_date),
                "drift_score": float(row.drift_score or 0.0),
                "alert_flag": row.alert_flag,
                "kl_divergence": float(row.kl_divergence or 0.0),
                "hhi_shift": float(row.hhi_shift or 0.0),
                "growth_variance_shift": float(row.growth_variance_shift or 0.0),
                "rdi_variance_shift": float(row.rdi_variance_shift or 0.0),
                "details": json.loads(row.details_json) if row.details_json else None,
            }
            for row in rows
        ]

    def drift_monitor(self, alert_threshold: float = 45.0, as_of_date: date | None = None) -> Dict[str, Any]:
        return {
            "current_drift": self.current(alert_threshold=alert_threshold, as_of_date=as_of_date),
            "history": self.history(limit=30, as_of_date=as_of_date),
        }
