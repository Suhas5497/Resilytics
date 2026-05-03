from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Dict, List

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.fact_daily_revenue import FactDailyRevenue
from app.models.fact_decision_log import FactDecisionLog
from app.models.fact_decision_memory import FactDecisionMemory


def _safe_pct_delta(old: float, new: float) -> float:
    if old == 0:
        return 0.0
    return ((new - old) / old) * 100.0


def _sign(value: float) -> int:
    if value > 0:
        return 1
    if value < 0:
        return -1
    return 0


class DecisionEvaluationService:
    def __init__(self, db: Session):
        self.db = db

    def _window_metrics(self, company_id: int, start_date: date, end_date: date) -> Dict[str, float]:
        row = (
            self.db.query(
                func.avg(FactDailyRevenue.total_revenue).label("avg_revenue"),
                func.avg(FactDailyRevenue.avg_order_value).label("avg_margin_proxy"),
                func.avg(FactDailyRevenue.volatility_index).label("avg_volatility"),
            )
            .filter(
                FactDailyRevenue.company_id == company_id,
                FactDailyRevenue.date >= start_date,
                FactDailyRevenue.date <= end_date,
            )
            .first()
        )

        return {
            "avg_revenue": float(row.avg_revenue or 0.0),
            "avg_margin_proxy": float(row.avg_margin_proxy or 0.0),
            "avg_volatility": float(row.avg_volatility or 0.0),
        }

    def _update_memory_outcome(
        self,
        *,
        company_id: int,
        decision_type: str,
        actual_revenue_delta: float,
        actual_margin_delta: float,
        created_at: datetime,
    ) -> bool:
        normalized_candidates = []
        decision_name = (decision_type or "").strip()
        if decision_name:
            normalized_candidates.append(decision_name)
        if "::" in decision_name:
            normalized_candidates.append(decision_name.split("::", 1)[1].strip())

        if not normalized_candidates:
            return False

        memory_row = (
            self.db.query(FactDecisionMemory)
            .filter(
                FactDecisionMemory.company_id == company_id,
                FactDecisionMemory.strategy_name.in_(normalized_candidates),
                FactDecisionMemory.outcome_status == "pending",
                FactDecisionMemory.created_at <= created_at,
            )
            .order_by(FactDecisionMemory.created_at.asc())
            .first()
        )
        if memory_row is None:
            return False

        predicted_revenue_delta = float(memory_row.predicted_revenue_delta_pct or 0.0)
        direction_match = 1.0 if _sign(predicted_revenue_delta) == _sign(actual_revenue_delta) else 0.0
        error = abs(actual_revenue_delta - predicted_revenue_delta)
        relative_error = error / max(1.0, abs(predicted_revenue_delta), abs(actual_revenue_delta))
        magnitude_score = max(0.0, 1.0 - relative_error)
        success_score = (0.65 * direction_match) + (0.35 * magnitude_score)

        confidence = float(memory_row.predicted_confidence or 0.0)
        calibration_error = abs(confidence - direction_match)

        memory_row.actual_revenue_delta_pct = round(actual_revenue_delta, 4)
        memory_row.actual_margin_delta_bps = round(actual_margin_delta * 100.0, 2)
        memory_row.outcome_status = "realized"
        memory_row.success_score = round(success_score, 4)
        memory_row.calibration_error = round(calibration_error, 4)
        memory_row.realized_at = datetime.now(timezone.utc)
        return True

    def evaluate_company(
        self,
        company_id: int,
        min_age_days: int = 7,
        baseline_window_days: int = 7,
        outcome_window_days: int = 7,
        limit: int = 100,
    ) -> Dict:
        now_utc = datetime.now(timezone.utc)
        cutoff = now_utc - timedelta(days=min_age_days)
        today_utc = now_utc.date()

        candidates: List[FactDecisionLog] = (
            self.db.query(FactDecisionLog)
            .filter(
                FactDecisionLog.company_id == company_id,
                FactDecisionLog.created_at <= cutoff,
                FactDecisionLog.evaluation_date.is_(None),
            )
            .order_by(FactDecisionLog.created_at.asc())
            .limit(limit)
            .all()
        )

        if not candidates:
            return {"evaluated": 0, "message": "No pending decisions eligible for evaluation."}

        evaluated = 0
        skipped = 0
        memory_updated = 0

        for row in candidates:
            created_at = row.created_at
            if created_at is None:
                skipped += 1
                continue

            created_date = created_at.date()

            baseline_end = created_date - timedelta(days=1)
            baseline_start = baseline_end - timedelta(days=baseline_window_days - 1)

            # Evaluate actual outcomes in the post-decision window, not against "today".
            outcome_start = created_date + timedelta(days=1)
            outcome_end = outcome_start + timedelta(days=outcome_window_days - 1)
            if outcome_end > today_utc:
                skipped += 1
                continue

            baseline = self._window_metrics(company_id, baseline_start, baseline_end)
            outcome = self._window_metrics(company_id, outcome_start, outcome_end)

            if baseline["avg_revenue"] <= 0:
                skipped += 1
                continue

            actual_revenue_delta = _safe_pct_delta(baseline["avg_revenue"], outcome["avg_revenue"])
            actual_margin_delta = outcome["avg_margin_proxy"] - baseline["avg_margin_proxy"]
            actual_volatility_delta = outcome["avg_volatility"] - baseline["avg_volatility"]

            predicted_revenue_delta = float(row.predicted_revenue_delta or 0.0)
            prediction_error = actual_revenue_delta - predicted_revenue_delta
            error_magnitude = abs(prediction_error)

            predicted_sign = 0
            if predicted_revenue_delta > 0:
                predicted_sign = 1
            elif predicted_revenue_delta < 0:
                predicted_sign = -1

            actual_sign = 0
            if actual_revenue_delta > 0:
                actual_sign = 1
            elif actual_revenue_delta < 0:
                actual_sign = -1

            direction_accuracy = 1.0 if predicted_sign == actual_sign else 0.0

            row.actual_revenue_delta = round(actual_revenue_delta, 4)
            row.actual_margin_delta = round(actual_margin_delta, 4)
            row.actual_volatility_delta = round(actual_volatility_delta, 4)
            row.prediction_error = round(prediction_error, 4)
            row.error_magnitude = round(error_magnitude, 4)
            row.direction_accuracy = direction_accuracy
            row.evaluation_date = now_utc
            row.decision_status = "evaluated"

            if self._update_memory_outcome(
                company_id=company_id,
                decision_type=str(row.decision_type or ""),
                actual_revenue_delta=actual_revenue_delta,
                actual_margin_delta=actual_margin_delta,
                created_at=created_at,
            ):
                memory_updated += 1

            evaluated += 1

        self.db.commit()

        return {
            "evaluated": evaluated,
            "skipped": skipped,
            "decision_memory_updated": memory_updated,
            "company_id": company_id,
            "cutoff_days": min_age_days,
            "baseline_window_days": baseline_window_days,
            "outcome_window_days": outcome_window_days,
        }
