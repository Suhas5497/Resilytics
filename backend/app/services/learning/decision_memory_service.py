from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import math
import uuid
from typing import Any, Dict, List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.fact_decision_memory import FactDecisionMemory
from app.services.streaming.event_recalculation_service import EventRecalculationService
from app.services.streaming.event_stream_service import EventStreamService


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(numeric):
        return default
    return numeric


def _safe_json_payload(payload: Any, default: Any = None) -> Any:
    if payload is None:
        return default
    try:
        return json.loads(json.dumps(payload, sort_keys=True))
    except (TypeError, ValueError):
        return default


def _safe_json_loads(payload: Any, default: Any) -> Any:
    if payload is None:
        return default
    if isinstance(payload, (dict, list)):
        return payload
    if not isinstance(payload, str):
        return default
    try:
        return json.loads(payload)
    except json.JSONDecodeError:
        return default


def _direction(value: float) -> int:
    if value > 0:
        return 1
    if value < 0:
        return -1
    return 0


def _json_contains(candidate: Any, expected: Any) -> bool:
    if isinstance(expected, dict):
        if not isinstance(candidate, dict):
            return False
        for key, value in expected.items():
            if key not in candidate or not _json_contains(candidate.get(key), value):
                return False
        return True
    if isinstance(expected, list):
        if not isinstance(candidate, list):
            return False
        return all(any(_json_contains(item, probe) for item in candidate) for probe in expected)
    return candidate == expected


class DecisionMemoryService:
    MODEL_VERSION = "DECISION_MEMORY_v1"

    def __init__(self, db: Session):
        self.db = db

    def remember_strategies(
        self,
        *,
        company_id: int,
        scenario_run_id: str,
        options: List[Dict[str, Any]],
        context: Dict[str, Any] | None = None,
    ) -> Dict[str, Any]:
        rows: List[FactDecisionMemory] = []
        for row in options:
            memory_id = uuid.uuid4().hex
            strategy_name = str(row.get("option_name") or "Unnamed Strategy").strip()[:180]
            rows.append(
                FactDecisionMemory(
                    memory_id=memory_id,
                    company_id=company_id,
                    scenario_run_id=scenario_run_id,
                    strategy_name=strategy_name,
                    context_json=_safe_json_payload(context or {}, {}),
                    predicted_revenue_delta_pct=_safe_float(row.get("projected_revenue_delta_pct")),
                    predicted_margin_delta_bps=_safe_float(row.get("projected_margin_delta_bps")),
                    predicted_risk_delta_json=_safe_json_payload(row.get("risk_delta") or {}, {}),
                    predicted_confidence=_safe_float(row.get("confidence")),
                    predicted_strategy_score=_safe_float(row.get("strategy_score")),
                    outcome_status="pending",
                )
            )
        for row in rows:
            self.db.add(row)
        self.db.commit()

        return {
            "company_id": company_id,
            "scenario_run_id": scenario_run_id,
            "stored_count": len(rows),
            "memory_ids": [row.memory_id for row in rows],
        }

    def update_outcome(
        self,
        *,
        company_id: int,
        memory_id: str,
        actual_revenue_delta_pct: float,
        actual_margin_delta_bps: float,
        actual_risk_delta: Dict[str, Any] | None = None,
        status: str = "realized",
    ) -> Dict[str, Any]:
        row = (
            self.db.query(FactDecisionMemory)
            .filter(
                FactDecisionMemory.company_id == company_id,
                FactDecisionMemory.memory_id == memory_id,
            )
            .first()
        )
        if row is None:
            raise ValueError("Decision memory item not found.")

        predicted_revenue_delta = _safe_float(row.predicted_revenue_delta_pct)
        actual_revenue_delta = _safe_float(actual_revenue_delta_pct)
        predicted_direction = _direction(predicted_revenue_delta)
        actual_direction = _direction(actual_revenue_delta)
        direction_match = 1.0 if predicted_direction == actual_direction else 0.0

        error = actual_revenue_delta - predicted_revenue_delta
        relative_error = abs(error) / max(1.0, abs(predicted_revenue_delta), abs(actual_revenue_delta))
        magnitude_score = max(0.0, 1.0 - relative_error)
        success_score = (0.65 * direction_match) + (0.35 * magnitude_score)

        predicted_confidence = max(0.0, min(1.0, _safe_float(row.predicted_confidence)))
        calibration_error = abs(predicted_confidence - direction_match)

        row.actual_revenue_delta_pct = actual_revenue_delta
        row.actual_margin_delta_bps = _safe_float(actual_margin_delta_bps)
        row.actual_risk_delta_json = _safe_json_payload(actual_risk_delta or {}, {})
        row.outcome_status = (status or "realized").strip()[:20] or "realized"
        row.success_score = round(success_score, 4)
        row.calibration_error = round(calibration_error, 4)
        row.realized_at = datetime.now(timezone.utc)
        self.db.commit()
        self.db.refresh(row)

        return self.serialize(row)

    def enqueue_outcome_evaluation(
        self,
        *,
        company_id: int,
        memory_id: str,
        actual_revenue_delta_pct: float,
        actual_margin_delta_bps: float,
        actual_risk_delta: Dict[str, Any] | None = None,
        status: str = "realized",
    ) -> Dict[str, Any]:
        row = (
            self.db.query(FactDecisionMemory)
            .filter(
                FactDecisionMemory.company_id == company_id,
                FactDecisionMemory.memory_id == memory_id,
            )
            .first()
        )
        if row is None:
            raise ValueError("Decision memory item not found.")

        stream = EventStreamService.publish_decision_evaluation(
            company_id=company_id,
            decision_id=memory_id,
            strategy_name=row.strategy_name,
            payload={
                "memory_id": memory_id,
                "actual_revenue_delta_pct": float(actual_revenue_delta_pct),
                "actual_margin_delta_bps": float(actual_margin_delta_bps),
                "actual_risk_delta": actual_risk_delta or {},
                "status": status,
            },
        )
        fallback_result = None
        if EventStreamService.requires_fallback(stream):
            outcome = self.update_outcome(
                company_id=company_id,
                memory_id=memory_id,
                actual_revenue_delta_pct=float(actual_revenue_delta_pct),
                actual_margin_delta_bps=float(actual_margin_delta_bps),
                actual_risk_delta=actual_risk_delta or {},
                status=status,
            )
            fallback_result = {
                "outcome": outcome,
                "recompute": EventRecalculationService.request_intelligence_recompute(
                    db=self.db,
                    company_id=company_id,
                    reason="decision_evaluation",
                    payload={"memory_id": memory_id},
                    submitted_by="decision-memory:fallback",
                ),
            }
        return {
            "memory_id": memory_id,
            "strategy_name": row.strategy_name,
            "queued": stream.get("status") in {"published"},
            "stream": stream,
            "fallback": fallback_result,
        }

    def strategy_priors(
        self,
        *,
        company_id: int,
        min_samples: int = 3,
        lookback_days: int = 365,
    ) -> Dict[str, Dict[str, float]]:
        cutoff = datetime.now(timezone.utc) - timedelta(days=max(1, int(lookback_days)))
        grouped = (
            self.db.query(
                FactDecisionMemory.strategy_name.label("strategy_name"),
                func.count(FactDecisionMemory.id).label("sample_size"),
                func.avg(FactDecisionMemory.success_score).label("mean_success_score"),
                func.avg(FactDecisionMemory.calibration_error).label("mean_calibration_error"),
            )
            .filter(
                FactDecisionMemory.company_id == company_id,
                FactDecisionMemory.created_at >= cutoff,
                FactDecisionMemory.success_score.isnot(None),
                FactDecisionMemory.outcome_status.in_(["realized", "measured", "completed"]),
            )
            .group_by(FactDecisionMemory.strategy_name)
            .all()
        )

        priors: Dict[str, Dict[str, float]] = {}
        for row in grouped:
            sample_size = int(row.sample_size or 0)
            if sample_size < max(1, int(min_samples)):
                continue
            mean_success = max(0.0, min(1.0, _safe_float(row.mean_success_score)))
            mean_calibration_error = max(0.0, min(1.0, _safe_float(row.mean_calibration_error)))
            confidence_bias = 1.0 - mean_calibration_error
            priors[str(row.strategy_name)] = {
                "sample_size": float(sample_size),
                "success_rate": round(mean_success, 4),
                "confidence_bias": round(confidence_bias, 4),
            }
        return priors

    def list_memory(
        self,
        *,
        company_id: int,
        status: Optional[str] = None,
        context_contains: Dict[str, Any] | None = None,
        limit: int = 50,
    ) -> Dict[str, Any]:
        normalized_context_filter = _safe_json_payload(context_contains, None)
        query = self.db.query(FactDecisionMemory).filter(FactDecisionMemory.company_id == company_id)
        if status:
            query = query.filter(FactDecisionMemory.outcome_status == status)
        bind = self.db.get_bind()
        if normalized_context_filter:
            if bind is not None and bind.dialect.name == "postgresql":
                query = query.filter(FactDecisionMemory.context_json.contains(normalized_context_filter))
        rows = (
            query.order_by(FactDecisionMemory.created_at.desc())
            .limit(max(1, min(500, int(limit * 3 if normalized_context_filter and (bind is None or bind.dialect.name != "postgresql") else limit))))
            .all()
        )
        if normalized_context_filter and (bind is None or bind.dialect.name != "postgresql"):
            rows = [
                row
                for row in rows
                if _json_contains(_safe_json_loads(row.context_json, {}), normalized_context_filter)
            ]
        rows = rows[: max(1, min(500, int(limit)))]
        return {
            "company_id": company_id,
            "items": [self.serialize(row) for row in rows],
        }

    def strategy_leaderboard(self, *, company_id: int, limit: int = 20) -> Dict[str, Any]:
        grouped = (
            self.db.query(
                FactDecisionMemory.strategy_name.label("strategy_name"),
                func.count(FactDecisionMemory.id).label("sample_size"),
                func.avg(FactDecisionMemory.success_score).label("mean_success_score"),
                func.avg(FactDecisionMemory.calibration_error).label("mean_calibration_error"),
                func.avg(FactDecisionMemory.predicted_revenue_delta_pct).label("avg_predicted_revenue_delta_pct"),
                func.avg(FactDecisionMemory.actual_revenue_delta_pct).label("avg_actual_revenue_delta_pct"),
            )
            .filter(
                FactDecisionMemory.company_id == company_id,
                FactDecisionMemory.success_score.isnot(None),
            )
            .group_by(FactDecisionMemory.strategy_name)
            .order_by(func.avg(FactDecisionMemory.success_score).desc(), func.count(FactDecisionMemory.id).desc())
            .limit(max(1, min(100, int(limit))))
            .all()
        )
        items: List[Dict[str, Any]] = []
        for row in grouped:
            items.append(
                {
                    "strategy_name": str(row.strategy_name),
                    "sample_size": int(row.sample_size or 0),
                    "success_rate": round(max(0.0, min(1.0, _safe_float(row.mean_success_score))), 4),
                    "confidence_calibration": round(1.0 - max(0.0, min(1.0, _safe_float(row.mean_calibration_error))), 4),
                    "avg_predicted_revenue_delta_pct": round(_safe_float(row.avg_predicted_revenue_delta_pct), 4),
                    "avg_actual_revenue_delta_pct": round(_safe_float(row.avg_actual_revenue_delta_pct), 4),
                }
            )

        return {
            "company_id": company_id,
            "items": items,
        }

    def learning_metrics(self, *, company_id: int) -> Dict[str, Any]:
        evaluated = (
            self.db.query(FactDecisionMemory)
            .filter(
                FactDecisionMemory.company_id == company_id,
                FactDecisionMemory.success_score.isnot(None),
            )
            .all()
        )
        if not evaluated:
            return {
                "company_id": company_id,
                "evaluated_count": 0,
                "prediction_accuracy": 0.0,
                "strategy_success_rate": 0.0,
                "confidence_calibration": 0.0,
                "decision_effectiveness_score": 0.0,
            }

        prediction_accuracy_values = []
        success_values = []
        calibration_values = []

        for row in evaluated:
            predicted = _safe_float(row.predicted_revenue_delta_pct)
            actual = _safe_float(row.actual_revenue_delta_pct)
            abs_error = abs(predicted - actual)
            scale = max(1.0, abs(actual), abs(predicted))
            prediction_accuracy_values.append(max(0.0, 1.0 - (abs_error / scale)))
            success_values.append(_safe_float(row.success_score))
            calibration_values.append(1.0 - _safe_float(row.calibration_error))

        prediction_accuracy = sum(prediction_accuracy_values) / max(1, len(prediction_accuracy_values))
        success_rate = sum(success_values) / max(1, len(success_values))
        calibration = sum(calibration_values) / max(1, len(calibration_values))
        effectiveness = (
            0.45 * prediction_accuracy
            + 0.35 * success_rate
            + 0.20 * calibration
        )

        return {
            "company_id": company_id,
            "evaluated_count": len(evaluated),
            "prediction_accuracy": round(max(0.0, min(1.0, prediction_accuracy)), 4),
            "strategy_success_rate": round(max(0.0, min(1.0, success_rate)), 4),
            "confidence_calibration": round(max(0.0, min(1.0, calibration)), 4),
            "decision_effectiveness_score": round(max(0.0, min(1.0, effectiveness)), 4),
        }

    @staticmethod
    def serialize(row: FactDecisionMemory) -> Dict[str, Any]:
        return {
            "memory_id": row.memory_id,
            "scenario_run_id": row.scenario_run_id,
            "strategy_name": row.strategy_name,
            "context": _safe_json_loads(row.context_json, {}),
            "predicted_revenue_delta_pct": _safe_float(row.predicted_revenue_delta_pct),
            "predicted_margin_delta_bps": _safe_float(row.predicted_margin_delta_bps),
            "predicted_risk_delta": _safe_json_loads(row.predicted_risk_delta_json, {}),
            "predicted_confidence": _safe_float(row.predicted_confidence),
            "predicted_strategy_score": _safe_float(row.predicted_strategy_score),
            "outcome_status": row.outcome_status,
            "actual_revenue_delta_pct": _safe_float(row.actual_revenue_delta_pct),
            "actual_margin_delta_bps": _safe_float(row.actual_margin_delta_bps),
            "actual_risk_delta": _safe_json_loads(row.actual_risk_delta_json, {}),
            "success_score": _safe_float(row.success_score),
            "calibration_error": _safe_float(row.calibration_error),
            "realized_at": str(row.realized_at) if row.realized_at else None,
            "created_at": str(row.created_at) if row.created_at else None,
            "updated_at": str(row.updated_at) if row.updated_at else None,
        }
