from __future__ import annotations

import json
import re
from statistics import median
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.fact_audit_event import FactAuditEvent
from app.models.fact_decision_log import FactDecisionLog
from app.services.audit_service import write_audit_event
from app.services.onboarding.workspace_onboarding_service import WorkspaceOnboardingService


class PilotReadinessService:
    CHECKIN_EVENT_TYPE = "pilot_checkin_recorded"
    TARGET_DESIGN_PARTNERS = 5
    REQUIRED_CORE_FLOW_WITHOUT_INTERVENTION = 3
    REQUIRED_REAL_DECISIONS = 2
    STAGE_ORDER = [
        "login",
        "upload",
        "validation",
        "activation",
        "business_health",
        "risk_drivers",
        "shock_simulator",
        "decision_scenarios",
        "ask_resilytics",
        "action",
    ]
    STAGE_LABELS = {
        "login": "Login",
        "upload": "Upload or Connect",
        "validation": "Validation",
        "activation": "Activation",
        "business_health": "Business Health",
        "risk_drivers": "Risk Drivers",
        "shock_simulator": "Shock Simulator",
        "decision_scenarios": "Decision Scenarios",
        "ask_resilytics": "Ask Resilytics",
        "action": "Action Taken",
    }
    TRUST_VERDICTS = {"yes", "mixed", "no"}

    def __init__(self, db: Session):
        self.db = db

    def record_checkin(
        self,
        *,
        company_id: int,
        user_id: int,
        participant_name: str,
        participant_id: str | None,
        session_label: str | None,
        stage_reached: str,
        core_flow_completed: bool,
        time_to_value_minutes: float | None,
        required_intervention: bool,
        intervention_reason: str | None,
        trust_verdict: str,
        took_real_decision: bool,
        would_pay_today: bool | None,
        blockers: list[str] | None,
        notes: str | None,
    ) -> dict[str, Any]:
        participant_name_clean = self._trim(participant_name, fallback="Unknown participant", limit=120)
        participant_identifier = self._participant_identifier(
            participant_id=participant_id,
            participant_name=participant_name_clean,
            user_id=user_id,
        )
        normalized_stage = self._normalize_stage(stage_reached)
        normalized_trust = self._normalize_trust_verdict(trust_verdict)
        normalized_blockers = self._normalize_blockers(blockers)
        payload = {
            "participant_name": participant_name_clean,
            "participant_identifier": participant_identifier,
            "session_label": self._trim(session_label, fallback=None, limit=160),
            "stage_reached": normalized_stage,
            "stage_label": self.STAGE_LABELS.get(normalized_stage, normalized_stage.replace("_", " ").title()),
            "core_flow_completed": bool(core_flow_completed),
            "time_to_value_minutes": round(float(time_to_value_minutes), 1) if time_to_value_minutes is not None else None,
            "required_intervention": bool(required_intervention),
            "intervention_reason": self._trim(intervention_reason, fallback=None, limit=400),
            "trust_verdict": normalized_trust,
            "took_real_decision": bool(took_real_decision),
            "would_pay_today": would_pay_today if would_pay_today is None else bool(would_pay_today),
            "blockers": normalized_blockers,
            "notes": self._trim(notes, fallback=None, limit=4000),
            "launch_blocker": bool(normalized_blockers) or normalized_trust == "no" or bool(required_intervention),
            "recorded_by_user_id": int(user_id),
        }

        write_audit_event(
            self.db,
            event_type=self.CHECKIN_EVENT_TYPE,
            severity="info",
            source="pilot_program",
            company_id=company_id,
            user_id=user_id,
            metadata=payload,
        )
        self.db.commit()

        row = (
            self.db.query(FactAuditEvent)
            .filter(
                FactAuditEvent.company_id == company_id,
                FactAuditEvent.event_type == self.CHECKIN_EVENT_TYPE,
            )
            .order_by(FactAuditEvent.id.desc())
            .first()
        )
        if row is None:
            raise RuntimeError("Pilot check-in was not persisted.")
        return {
            "message": "Pilot check-in recorded.",
            "checkin": self._serialize_checkin(row),
        }

    def list_checkins(self, *, company_id: int, limit: int = 50) -> dict[str, Any]:
        rows = (
            self.db.query(FactAuditEvent)
            .filter(
                FactAuditEvent.company_id == company_id,
                FactAuditEvent.event_type == self.CHECKIN_EVENT_TYPE,
            )
            .order_by(FactAuditEvent.created_at.desc(), FactAuditEvent.id.desc())
            .limit(max(1, min(limit, 200)))
            .all()
        )
        return {
            "company_id": company_id,
            "items": [self._serialize_checkin(row) for row in rows],
        }

    def readiness_summary(self, *, company_id: int) -> dict[str, Any]:
        rows = (
            self.db.query(FactAuditEvent)
            .filter(
                FactAuditEvent.company_id == company_id,
                FactAuditEvent.event_type == self.CHECKIN_EVENT_TYPE,
            )
            .order_by(FactAuditEvent.created_at.desc(), FactAuditEvent.id.desc())
            .all()
        )
        items = [self._serialize_checkin(row) for row in rows]
        participant_rollup: dict[str, dict[str, Any]] = {}
        time_to_value_values: list[float] = []
        for item in items:
            participant_key = str(item["participant_identifier"])
            bucket = participant_rollup.setdefault(
                participant_key,
                {
                    "participant_name": item["participant_name"],
                    "max_stage_index": -1,
                    "core_flow_without_intervention": False,
                    "real_decision": False,
                    "trust_yes": False,
                    "would_pay_today": False,
                },
            )
            bucket["max_stage_index"] = max(bucket["max_stage_index"], self._stage_index(item["stage_reached"]))
            bucket["core_flow_without_intervention"] = bucket["core_flow_without_intervention"] or (
                bool(item["core_flow_completed"]) and not bool(item["required_intervention"])
            )
            bucket["real_decision"] = bucket["real_decision"] or bool(item["took_real_decision"])
            bucket["trust_yes"] = bucket["trust_yes"] or str(item["trust_verdict"]) == "yes"
            bucket["would_pay_today"] = bucket["would_pay_today"] or bool(item["would_pay_today"])
            if item["time_to_value_minutes"] is not None:
                time_to_value_values.append(float(item["time_to_value_minutes"]))

        distinct_participants = len(participant_rollup)
        core_flow_without_intervention = sum(
            1 for value in participant_rollup.values() if bool(value["core_flow_without_intervention"])
        )
        real_decision_count = sum(1 for value in participant_rollup.values() if bool(value["real_decision"]))
        trust_yes_count = sum(1 for value in participant_rollup.values() if bool(value["trust_yes"]))
        would_pay_today_count = sum(1 for value in participant_rollup.values() if bool(value["would_pay_today"]))
        sessions_requiring_intervention = sum(1 for item in items if bool(item["required_intervention"]))
        sessions_with_launch_blockers = sum(1 for item in items if bool(item["launch_blocker"]))
        median_time_to_value = round(median(time_to_value_values), 1) if time_to_value_values else None
        evaluated_decision_count = int(
            self.db.query(func.count(FactDecisionLog.id))
            .filter(
                FactDecisionLog.company_id == company_id,
                FactDecisionLog.evaluation_date.isnot(None),
            )
            .scalar()
            or 0
        )
        stage_funnel = []
        for stage in self.STAGE_ORDER:
            stage_index = self._stage_index(stage)
            reached_count = sum(
                1 for value in participant_rollup.values() if int(value["max_stage_index"]) >= stage_index
            )
            stage_funnel.append(
                {
                    "stage": stage,
                    "label": self.STAGE_LABELS.get(stage, stage.replace("_", " ").title()),
                    "participants": reached_count,
                }
            )

        recent_blockers = [
            {
                "participant_name": item["participant_name"],
                "stage_reached": item["stage_reached"],
                "stage_label": item["stage_label"],
                "trust_verdict": item["trust_verdict"],
                "blockers": item["blockers"],
                "required_intervention": item["required_intervention"],
                "notes": item["notes"],
                "created_at": item["created_at"],
            }
            for item in items
            if bool(item["launch_blocker"])
        ][:5]
        gate_passed = (
            distinct_participants >= self.TARGET_DESIGN_PARTNERS
            and core_flow_without_intervention >= self.REQUIRED_CORE_FLOW_WITHOUT_INTERVENTION
            and real_decision_count >= self.REQUIRED_REAL_DECISIONS
        )
        workspace_status = WorkspaceOnboardingService(self.db).status(company_id=company_id)

        return {
            "company_id": company_id,
            "program": {
                "stage_options": [
                    {
                        "value": stage,
                        "label": self.STAGE_LABELS.get(stage, stage.replace("_", " ").title()),
                    }
                    for stage in self.STAGE_ORDER
                ],
                "trust_verdicts": [
                    {"value": "yes", "label": "Yes"},
                    {"value": "mixed", "label": "Mixed"},
                    {"value": "no", "label": "No"},
                ],
            },
            "launch_gate": {
                "target_design_partners": self.TARGET_DESIGN_PARTNERS,
                "current_design_partners": distinct_participants,
                "remaining_design_partners": max(0, self.TARGET_DESIGN_PARTNERS - distinct_participants),
                "required_core_flow_without_intervention": self.REQUIRED_CORE_FLOW_WITHOUT_INTERVENTION,
                "current_core_flow_without_intervention": core_flow_without_intervention,
                "remaining_core_flow_without_intervention": max(
                    0,
                    self.REQUIRED_CORE_FLOW_WITHOUT_INTERVENTION - core_flow_without_intervention,
                ),
                "required_real_decisions": self.REQUIRED_REAL_DECISIONS,
                "current_real_decisions": real_decision_count,
                "remaining_real_decisions": max(0, self.REQUIRED_REAL_DECISIONS - real_decision_count),
                "passed": gate_passed,
                "recommendation": (
                    "Pilot evidence threshold reached. The product is ready for a broader soft-launch conversation."
                    if gate_passed
                    else "Keep the launch constrained until at least 5 design partners are logged, 3 complete the core flow without intervention, and 2 make a real decision from the product."
                ),
            },
            "metrics": {
                "sessions_logged": len(items),
                "distinct_participants": distinct_participants,
                "median_time_to_value_minutes": median_time_to_value,
                "sessions_requiring_intervention": sessions_requiring_intervention,
                "sessions_with_launch_blockers": sessions_with_launch_blockers,
                "participants_with_trust_yes": trust_yes_count,
                "participants_would_pay_today": would_pay_today_count,
                "evaluated_decision_count": evaluated_decision_count,
            },
            "stage_funnel": stage_funnel,
            "workspace": {
                "data_state": workspace_status.get("data_state"),
                "data_state_reason": workspace_status.get("data_state_reason"),
                "active_dataset_version_label": workspace_status.get("active_dataset_version_label"),
                "active_dataset_source_name": workspace_status.get("active_dataset_source_name"),
                "active_dataset_trust_status": workspace_status.get("active_dataset_trust_status"),
                "active_dataset_decision_ready": workspace_status.get("active_dataset_decision_ready"),
            },
            "recent_checkins": items[:10],
            "recent_blockers": recent_blockers,
        }

    def _serialize_checkin(self, row: FactAuditEvent) -> dict[str, Any]:
        metadata = self._metadata(row.metadata_json)
        stage_reached = self._normalize_stage(metadata.get("stage_reached"))
        return {
            "id": int(row.id),
            "participant_name": str(metadata.get("participant_name") or "Unknown participant"),
            "participant_identifier": str(metadata.get("participant_identifier") or f"event:{row.id}"),
            "session_label": metadata.get("session_label"),
            "stage_reached": stage_reached,
            "stage_label": metadata.get("stage_label") or self.STAGE_LABELS.get(stage_reached, stage_reached.replace("_", " ").title()),
            "core_flow_completed": bool(metadata.get("core_flow_completed")),
            "time_to_value_minutes": self._as_float(metadata.get("time_to_value_minutes")),
            "required_intervention": bool(metadata.get("required_intervention")),
            "intervention_reason": metadata.get("intervention_reason"),
            "trust_verdict": self._normalize_trust_verdict(metadata.get("trust_verdict")),
            "took_real_decision": bool(metadata.get("took_real_decision")),
            "would_pay_today": metadata.get("would_pay_today"),
            "blockers": self._normalize_blockers(metadata.get("blockers")),
            "notes": metadata.get("notes"),
            "launch_blocker": bool(metadata.get("launch_blocker")),
            "recorded_by_user_id": int(row.user_id) if row.user_id is not None else None,
            "created_at": row.created_at.isoformat() if row.created_at is not None else None,
        }

    @staticmethod
    def _metadata(raw_payload: str | None) -> dict[str, Any]:
        if not raw_payload:
            return {}
        try:
            parsed = json.loads(raw_payload)
        except json.JSONDecodeError:
            return {}
        return parsed if isinstance(parsed, dict) else {}

    @staticmethod
    def _trim(value: Any, *, fallback: str | None, limit: int) -> str | None:
        text = str(value or "").strip()
        if not text:
            return fallback
        return text[:limit]

    @classmethod
    def _participant_identifier(cls, *, participant_id: str | None, participant_name: str, user_id: int) -> str:
        candidate = cls._trim(participant_id, fallback=None, limit=120)
        if candidate:
            return candidate
        normalized = re.sub(r"[^a-z0-9]+", "-", participant_name.lower()).strip("-")
        if normalized:
            return normalized[:120]
        return f"user-{int(user_id)}"

    @classmethod
    def _normalize_stage(cls, value: Any) -> str:
        candidate = str(value or "").strip().lower().replace(" ", "_").replace("-", "_")
        return candidate if candidate in cls.STAGE_ORDER else "activation"

    @classmethod
    def _normalize_trust_verdict(cls, value: Any) -> str:
        candidate = str(value or "").strip().lower()
        return candidate if candidate in cls.TRUST_VERDICTS else "mixed"

    @classmethod
    def _normalize_blockers(cls, value: Any) -> list[str]:
        if isinstance(value, str):
            items = [part.strip() for part in value.split(",")]
        elif isinstance(value, list):
            items = [str(part or "").strip() for part in value]
        else:
            items = []
        seen: set[str] = set()
        cleaned: list[str] = []
        for item in items:
            if not item:
                continue
            if item in seen:
                continue
            seen.add(item)
            cleaned.append(item[:160])
        return cleaned[:8]

    @classmethod
    def _stage_index(cls, stage: str) -> int:
        try:
            return cls.STAGE_ORDER.index(stage)
        except ValueError:
            return cls.STAGE_ORDER.index("activation")

    @staticmethod
    def _as_float(value: Any) -> float | None:
        if value is None or value == "":
            return None
        try:
            parsed = float(value)
        except (TypeError, ValueError):
            return None
        return round(parsed, 1)
