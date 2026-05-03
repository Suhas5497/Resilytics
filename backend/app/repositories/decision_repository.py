from sqlalchemy.orm import Session
from app.models.fact_decision_log import FactDecisionLog as DecisionLog
import json


class DecisionRepository:

    def __init__(self, db: Session):
        self.db = db

    def save_simulation(
        self,
        company_id: int,
        decision_name: str,
        current_rrs: float,
        projected_rrs: float,
        revenue_delta_percent: float,
        confidence: float,
        margin_delta: float = 0.0,
        model_version: str = "SIMULATION_v1",
    ):
        delta_rrs = float(projected_rrs) - float(current_rrs)
        log = DecisionLog(
            company_id=company_id,
            decision_type=decision_name,
            parameters=json.dumps(
                {
                    "current_rrs": float(current_rrs),
                    "projected_rrs": float(projected_rrs),
                },
                sort_keys=True,
            ),
            predicted_delta_rrs=delta_rrs,
            predicted_revenue_delta=float(revenue_delta_percent),
            predicted_margin_delta=float(margin_delta),
            simulation_confidence=float(confidence),
            model_version=model_version,
            decision_status="simulated",
        )
        self.db.add(log)
        self.db.commit()
