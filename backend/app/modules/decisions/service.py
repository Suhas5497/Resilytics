from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from typing import Any, Dict, List

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.fact_decision_log import FactDecisionLog
from app.services.audit_service import write_audit_event
from app.services.intelligence.phase11_policy_engine import (
    Phase11PolicyConfig,
    Phase11PolicyEngine,
)


class DecisionsModuleService:
    def __init__(self, db: Session, company_id: int):
        self.db = db
        self.company_id = company_id

    def recent_decisions(self, limit: int = 20) -> List[Dict[str, Any]]:
        rows = (
            self.db.query(FactDecisionLog)
            .filter(FactDecisionLog.company_id == self.company_id)
            .order_by(FactDecisionLog.created_at.desc())
            .limit(max(1, min(100, limit)))
            .all()
        )
        return [
            {
                "id": row.id,
                "decision_type": row.decision_type,
                "decision_status": row.decision_status,
                "predicted_delta_rrs": float(row.predicted_delta_rrs or 0.0),
                "predicted_revenue_delta": float(row.predicted_revenue_delta or 0.0),
                "predicted_margin_delta": float(row.predicted_margin_delta or 0.0),
                "actual_revenue_delta": float(row.actual_revenue_delta or 0.0),
                "actual_margin_delta": float(row.actual_margin_delta or 0.0),
                "prediction_error": float(row.prediction_error or 0.0),
                "error_magnitude": float(row.error_magnitude or 0.0),
                "direction_accuracy": float(row.direction_accuracy or 0.0),
                "simulation_confidence": float(row.simulation_confidence or 0.0),
                "model_version": row.model_version,
                "parameters": self._load_parameters(row),
                "governance": self._governance_payload(
                    self._load_parameters(row) or {},
                    decision_type=row.decision_type or "decision",
                ),
                "evaluation_date": str(row.evaluation_date) if row.evaluation_date else None,
                "created_at": str(row.created_at) if row.created_at else None,
            }
            for row in rows
        ]

    @staticmethod
    def _load_parameters(row: FactDecisionLog) -> Dict[str, Any] | None:
        if not row.parameters:
            return None
        try:
            payload = json.loads(row.parameters)
        except Exception:  # noqa: BLE001
            return None
        return payload if isinstance(payload, dict) else None

    @staticmethod
    def _governance_payload(parameters: Dict[str, Any], *, decision_type: str) -> Dict[str, Any]:
        governance = parameters.get("governance") if isinstance(parameters.get("governance"), dict) else {}
        governance.setdefault("owner", DecisionsModuleService._owner_for_decision(decision_type or "decision"))
        history = governance.get("status_history")
        if not isinstance(history, list):
            governance["status_history"] = []
        notes = governance.get("collaboration_notes")
        if not isinstance(notes, list):
            governance["collaboration_notes"] = []
        return governance

    def approval_queue(self, limit: int = 20) -> List[Dict[str, Any]]:
        rows = (
            self.db.query(FactDecisionLog)
            .filter(
                FactDecisionLog.company_id == self.company_id,
                FactDecisionLog.decision_status.in_(["recommended", "pending", "proposed", "in_review"]),
            )
            .order_by(FactDecisionLog.created_at.desc(), FactDecisionLog.id.desc())
            .limit(max(1, min(100, limit)))
            .all()
        )
        items: List[Dict[str, Any]] = []
        for row in rows:
            parameters = self._load_parameters(row) or {}
            governance = self._governance_payload(parameters, decision_type=row.decision_type or "decision")
            items.append(
                {
                    "id": row.id,
                    "decision_type": row.decision_type,
                    "decision_status": row.decision_status,
                    "simulation_confidence": float(row.simulation_confidence or 0.0),
                    "predicted_revenue_delta": float(row.predicted_revenue_delta or 0.0),
                    "predicted_margin_delta": float(row.predicted_margin_delta or 0.0),
                    "owner": governance.get("owner") or "executive_team",
                    "approval_note": governance.get("approval_note"),
                    "last_status_change_at": governance.get("last_status_change_at"),
                    "last_status_change_by": governance.get("last_status_change_by"),
                    "last_note_at": governance.get("last_note_at"),
                    "last_note_by": governance.get("last_note_by"),
                    "status_history": governance.get("status_history")[-10:],
                    "collaboration_notes": governance.get("collaboration_notes")[-10:],
                    "created_at": str(row.created_at) if row.created_at else None,
                    "model_version": row.model_version,
                }
            )
        return items

    def update_decision_status(
        self,
        *,
        decision_id: int,
        status: str,
        note: str | None = None,
        actor_email: str | None = None,
    ) -> Dict[str, Any]:
        row = (
            self.db.query(FactDecisionLog)
            .filter(FactDecisionLog.company_id == self.company_id, FactDecisionLog.id == decision_id)
            .first()
        )
        if row is None:
            raise ValueError("Decision not found.")

        parameters = self._load_parameters(row) or {}
        governance = self._governance_payload(parameters, decision_type=row.decision_type or "decision")
        history = list(governance.get("status_history") or [])
        collaboration_notes = list(governance.get("collaboration_notes") or [])
        now_iso = datetime.now(timezone.utc).isoformat()
        previous_status = str(row.decision_status or "pending")
        status_changed = previous_status != status

        if status_changed:
            history.append(
                {
                    "status": status,
                    "note": note,
                    "changed_at": now_iso,
                    "changed_by": actor_email,
                    "from_status": previous_status,
                }
            )
        if note:
            collaboration_notes.append(
                {
                    "note": note,
                    "status": status,
                    "added_at": now_iso,
                    "added_by": actor_email,
                }
            )

        governance.update(
            {
                "approval_note": note,
                "owner": governance.get("owner") or self._owner_for_decision(row.decision_type or "decision"),
                "status_history": history[-20:],
                "collaboration_notes": collaboration_notes[-20:],
                "last_note_at": now_iso if note else governance.get("last_note_at"),
                "last_note_by": actor_email if note else governance.get("last_note_by"),
            }
        )
        if status_changed:
            governance["last_status_change_at"] = now_iso
            governance["last_status_change_by"] = actor_email

        parameters["governance"] = governance
        row.parameters = json.dumps(parameters, sort_keys=True)
        if status_changed:
            row.decision_status = status

        write_audit_event(
            self.db,
            event_type="decision_status_updated" if status_changed else "decision_comment_added",
            severity="warning" if status == "rejected" else "info",
            source="dashboard",
            company_id=self.company_id,
            metadata={
                "decision_id": row.id,
                "decision_type": row.decision_type,
                "from_status": previous_status,
                "to_status": status,
                "status_changed": status_changed,
                "note": note,
                "actor_email": actor_email,
                "model_version": row.model_version,
            },
        )
        self.db.commit()
        self.db.refresh(row)
        return {
            "id": row.id,
            "decision_type": row.decision_type,
            "decision_status": row.decision_status,
            "approval_note": governance.get("approval_note"),
            "last_status_change_at": governance.get("last_status_change_at"),
            "last_status_change_by": governance.get("last_status_change_by"),
            "last_note_at": governance.get("last_note_at"),
            "last_note_by": governance.get("last_note_by"),
            "status_history": governance.get("status_history")[-10:],
            "collaboration_notes": governance.get("collaboration_notes")[-10:],
            "model_version": row.model_version,
        }

    def _impact_tracking_summary(self) -> Dict[str, Any]:
        summary = (
            self.db.query(
                func.count(FactDecisionLog.id).label("evaluated_count"),
                func.avg(FactDecisionLog.error_magnitude).label("avg_error_magnitude"),
                func.avg(FactDecisionLog.direction_accuracy).label("direction_accuracy_ratio"),
                func.avg(FactDecisionLog.predicted_revenue_delta).label("avg_predicted_revenue_delta"),
                func.avg(FactDecisionLog.actual_revenue_delta).label("avg_actual_revenue_delta"),
            )
            .filter(
                FactDecisionLog.company_id == self.company_id,
                FactDecisionLog.evaluation_date.isnot(None),
            )
            .first()
        )

        pending_count = (
            self.db.query(func.count(FactDecisionLog.id))
            .filter(
                FactDecisionLog.company_id == self.company_id,
                FactDecisionLog.evaluation_date.is_(None),
            )
            .scalar()
            or 0
        )

        evaluated_count = int(getattr(summary, "evaluated_count", 0) or 0)
        return {
            "evaluated_decision_count": evaluated_count,
            "pending_decision_count": int(pending_count),
            "mean_absolute_prediction_error": round(float(getattr(summary, "avg_error_magnitude", 0.0) or 0.0), 4),
            "direction_accuracy_percent": round(
                float(getattr(summary, "direction_accuracy_ratio", 0.0) or 0.0) * 100.0, 2
            ),
            "avg_predicted_revenue_delta_percent": round(
                float(getattr(summary, "avg_predicted_revenue_delta", 0.0) or 0.0), 4
            ),
            "avg_actual_revenue_delta_percent": round(
                float(getattr(summary, "avg_actual_revenue_delta", 0.0) or 0.0), 4
            ),
        }

    @staticmethod
    def _confidence_band(confidence: float, downside_probability: float) -> str:
        if confidence >= 0.8 and downside_probability <= 0.2:
            return "high"
        if confidence >= 0.6 and downside_probability <= 0.35:
            return "moderate"
        return "low"

    @staticmethod
    def _owner_for_decision(decision_name: str) -> str:
        normalized = decision_name.lower()
        if "ops" in normalized or "operational" in normalized:
            return "operations_lead"
        if "margin" in normalized or "pricing" in normalized or "cost" in normalized:
            return "finance_lead"
        if "growth" in normalized or "acquisition" in normalized or "geo" in normalized:
            return "growth_lead"
        return "executive_team"

    @staticmethod
    def _risk_statement(
        *,
        downside_probability: float,
        concentration_risk: float,
        stress_resistance: float,
    ) -> str:
        if downside_probability >= 0.35:
            return "Downside exposure is elevated under current structural conditions."
        if concentration_risk >= 60:
            return "Concentration-driven fragility is materially constraining durable growth."
        if stress_resistance <= 40:
            return "Operational stress resistance is weak and requires controlled execution."
        return "Structural risk is manageable with controlled optimization and monitoring."

    def _build_decision_objects(self, *, policy_preview: Dict[str, Any] | None) -> List[Dict[str, Any]]:
        if not isinstance(policy_preview, dict):
            return []

        baseline_components = policy_preview.get("baseline_components") or {}
        concentration_risk = float(baseline_components.get("concentration_risk", 0.0) or 0.0)
        stress_resistance = float(baseline_components.get("stress_resistance", 0.0) or 0.0)
        recommendations = policy_preview.get("recommendations") or []
        if not isinstance(recommendations, list):
            return []

        now_utc = datetime.now(timezone.utc)
        objects: List[Dict[str, Any]] = []
        for index, item in enumerate(recommendations[:10]):
            if not isinstance(item, dict):
                continue

            deterministic = item.get("deterministic_result") if isinstance(item.get("deterministic_result"), dict) else {}
            risk_profile = item.get("risk_profile") if isinstance(item.get("risk_profile"), dict) else {}

            lever = str(item.get("decision") or f"Decision {index + 1}")
            rationale = str(item.get("rationale") or "").strip()
            confidence = float(deterministic.get("confidence", 0.0) or 0.0)
            downside_probability = float(risk_profile.get("downside_probability", 0.0) or 0.0)
            expected_revenue_delta = float(deterministic.get("expected_revenue_delta_percent", 0.0) or 0.0)
            expected_margin_delta = float(deterministic.get("expected_margin_delta", 0.0) or 0.0)
            expected_rrs_delta = float(deterministic.get("delta_rrs", 0.0) or 0.0)
            spread = max(1.0, abs(expected_revenue_delta) * 0.35 + downside_probability * 4.0)
            due_window = (now_utc + timedelta(days=30 + (index * 7))).date().isoformat()

            risk_statement = self._risk_statement(
                downside_probability=downside_probability,
                concentration_risk=concentration_risk,
                stress_resistance=stress_resistance,
            )

            objects.append(
                {
                    "id": f"decision-object-{index + 1}",
                    "risk_statement": risk_statement,
                    "financial_impact_range": {
                        "unit": "revenue_delta_percent",
                        "low": round(expected_revenue_delta - spread, 2),
                        "high": round(expected_revenue_delta + spread, 2),
                    },
                    "confidence_band": self._confidence_band(confidence=confidence, downside_probability=downside_probability),
                    "recommended_lever": lever,
                    "expected_metric_delta": {
                        "metric": "rdi_score",
                        "delta": round(expected_rrs_delta, 2),
                        "supporting_margin_delta": round(expected_margin_delta, 2),
                    },
                    "owner": self._owner_for_decision(lever),
                    "due_window": due_window,
                    "lifecycle_status": "proposed",
                    "downside_probability": round(downside_probability, 4),
                    "confidence_score": round(confidence, 4),
                    "rationale": rationale,
                }
            )
        return objects

    def strategic_decisions_hub(self) -> Dict[str, Any]:
        preview = {}
        try:
            preview = Phase11PolicyEngine(
                db=self.db,
                company_id=self.company_id,
                config=Phase11PolicyConfig(),
            ).recommend(persist=False)
        except ValueError as exc:
            preview = {"message": str(exc)}

        scenario_view = (
            preview.get("scenario_comparison", [])
            if isinstance(preview, dict)
            else []
        )
        decision_objects = self._build_decision_objects(policy_preview=preview if isinstance(preview, dict) else {})

        return {
            "policy_preview": preview,
            "scenario_comparison": scenario_view,
            "decision_objects": decision_objects,
            "impact_tracking": self._impact_tracking_summary(),
            "recent_decisions": self.recent_decisions(limit=20),
            "approval_queue": self.approval_queue(limit=10),
        }
