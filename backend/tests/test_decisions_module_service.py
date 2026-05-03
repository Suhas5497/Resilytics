from __future__ import annotations

import json

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import models  # noqa: F401
from app.database import Base
from app.models.company import Company
from app.models.fact_audit_event import FactAuditEvent
from app.models.fact_decision_log import FactDecisionLog
from app.modules.decisions.service import DecisionsModuleService


def _build_session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    Base.metadata.create_all(bind=engine)
    session = TestingSessionLocal()
    session.add(Company(id=1, name="Acme"))
    session.commit()
    return session, engine


def test_approval_queue_returns_governance_ready_items():
    session, engine = _build_session()
    try:
        session.add_all(
            [
                FactDecisionLog(
                    company_id=1,
                    decision_type="phase11::Optimize Pricing",
                    model_version="POLICY_v1",
                    decision_status="recommended",
                    simulation_confidence=0.82,
                    predicted_revenue_delta=6.4,
                ),
                FactDecisionLog(
                    company_id=1,
                    decision_type="phase11::Expand Region",
                    model_version="POLICY_v1",
                    decision_status="approved",
                    simulation_confidence=0.71,
                    predicted_revenue_delta=4.1,
                ),
            ]
        )
        session.commit()

        payload = DecisionsModuleService(session, 1).approval_queue(limit=10)

        assert len(payload) == 1
        assert payload[0]["decision_status"] == "recommended"
        assert payload[0]["decision_type"] == "phase11::Optimize Pricing"
    finally:
        session.close()
        engine.dispose()


def test_update_decision_status_persists_governance_history():
    session, engine = _build_session()
    try:
        row = FactDecisionLog(
            company_id=1,
            decision_type="phase11::Optimize Pricing",
            model_version="POLICY_v1",
            decision_status="recommended",
            parameters=json.dumps({"governance": {"owner": "finance_lead"}}, sort_keys=True),
        )
        session.add(row)
        session.commit()
        session.refresh(row)

        updated = DecisionsModuleService(session, 1).update_decision_status(
            decision_id=row.id,
            status="approved",
            note="Approved for controlled rollout.",
            actor_email="admin@acme.local",
        )

        refreshed = session.query(FactDecisionLog).filter(FactDecisionLog.id == row.id).first()
        stored_parameters = json.loads(refreshed.parameters or "{}")
        audit_row = session.query(FactAuditEvent).order_by(FactAuditEvent.id.desc()).first()

        assert updated["decision_status"] == "approved"
        assert stored_parameters["governance"]["approval_note"] == "Approved for controlled rollout."
        assert stored_parameters["governance"]["last_status_change_by"] == "admin@acme.local"
        assert stored_parameters["governance"]["status_history"][-1]["status"] == "approved"
        assert stored_parameters["governance"]["collaboration_notes"][-1]["note"] == "Approved for controlled rollout."
        assert audit_row is not None
        assert audit_row.event_type == "decision_status_updated"
    finally:
        session.close()
        engine.dispose()


def test_update_decision_status_supports_note_only_without_duplicate_status_history():
    session, engine = _build_session()
    try:
        row = FactDecisionLog(
            company_id=1,
            decision_type="phase11::Optimize Pricing",
            model_version="POLICY_v1",
            decision_status="in_review",
            parameters=json.dumps(
                {
                    "governance": {
                        "owner": "finance_lead",
                        "status_history": [
                            {
                                "status": "in_review",
                                "changed_at": "2026-03-24T00:00:00+00:00",
                                "changed_by": "admin@acme.local",
                            }
                        ],
                    }
                },
                sort_keys=True,
            ),
        )
        session.add(row)
        session.commit()
        session.refresh(row)

        updated = DecisionsModuleService(session, 1).update_decision_status(
            decision_id=row.id,
            status="in_review",
            note="Waiting for finance sign-off before rollout.",
            actor_email="reviewer@acme.local",
        )

        refreshed = session.query(FactDecisionLog).filter(FactDecisionLog.id == row.id).first()
        stored_parameters = json.loads(refreshed.parameters or "{}")
        audit_row = session.query(FactAuditEvent).order_by(FactAuditEvent.id.desc()).first()

        assert updated["decision_status"] == "in_review"
        assert len(stored_parameters["governance"]["status_history"]) == 1
        assert stored_parameters["governance"]["collaboration_notes"][-1]["note"] == "Waiting for finance sign-off before rollout."
        assert audit_row is not None
        assert audit_row.event_type == "decision_comment_added"
    finally:
        session.close()
        engine.dispose()
