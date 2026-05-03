from __future__ import annotations

import json

import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import models  # noqa: F401
from app.api.v2.pilot_routes import PilotCheckinRequest
from app.database import Base
from app.models.company import Company
from app.models.fact_audit_event import FactAuditEvent
from app.services.platform.pilot_readiness_service import PilotReadinessService


@pytest.fixture()
def db_session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    testing_session_local = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    Base.metadata.create_all(bind=engine)
    session = testing_session_local()
    session.add(
        Company(
            id=1,
            name="Acme",
            industry="SaaS",
            country="US",
            subscription_plan="starter",
        )
    )
    session.commit()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def test_record_checkin_persists_structured_audit_metadata(db_session):
    service = PilotReadinessService(db_session)

    result = service.record_checkin(
        company_id=1,
        user_id=77,
        participant_name="  Jane Doe  ",
        participant_id=None,
        session_label="Week 1 Founder Call",
        stage_reached="Business Health",
        core_flow_completed=True,
        time_to_value_minutes=7.4,
        required_intervention=False,
        intervention_reason=None,
        trust_verdict="YES",
        took_real_decision=True,
        would_pay_today=True,
        blockers=["Needed better upload copy", "Needed better upload copy"],
        notes="User understood the verdict after the first screen.",
    )

    assert result["message"] == "Pilot check-in recorded."
    assert result["checkin"]["participant_name"] == "Jane Doe"
    assert result["checkin"]["stage_reached"] == "business_health"
    assert result["checkin"]["trust_verdict"] == "yes"
    assert result["checkin"]["blockers"] == ["Needed better upload copy"]

    row = db_session.query(FactAuditEvent).one()
    metadata = json.loads(row.metadata_json)
    assert metadata["participant_name"] == "Jane Doe"
    assert metadata["stage_reached"] == "business_health"
    assert metadata["took_real_decision"] is True
    assert metadata["recorded_by_user_id"] == 77


def test_readiness_summary_calculates_launch_gate_metrics(db_session):
    service = PilotReadinessService(db_session)

    initial_checkins = [
        {
            "participant_name": "Alex",
            "participant_id": "alex",
            "session_label": "Pilot Session 1",
            "stage_reached": "action",
            "core_flow_completed": True,
            "time_to_value_minutes": 6,
            "required_intervention": False,
            "intervention_reason": None,
            "trust_verdict": "yes",
            "took_real_decision": True,
            "would_pay_today": True,
            "blockers": [],
            "notes": "Moved directly to action.",
        },
        {
            "participant_name": "Brooke",
            "participant_id": "brooke",
            "session_label": "Pilot Session 2",
            "stage_reached": "action",
            "core_flow_completed": True,
            "time_to_value_minutes": 9,
            "required_intervention": False,
            "intervention_reason": None,
            "trust_verdict": "yes",
            "took_real_decision": True,
            "would_pay_today": True,
            "blockers": [],
            "notes": "Trusted the recommendation.",
        },
        {
            "participant_name": "Casey",
            "participant_id": "casey",
            "session_label": "Pilot Session 3",
            "stage_reached": "decision_scenarios",
            "core_flow_completed": True,
            "time_to_value_minutes": 12,
            "required_intervention": False,
            "intervention_reason": None,
            "trust_verdict": "mixed",
            "took_real_decision": False,
            "would_pay_today": False,
            "blockers": [],
            "notes": "Needed more proof before action.",
        },
        {
            "participant_name": "Drew",
            "participant_id": "drew",
            "session_label": "Pilot Session 4",
            "stage_reached": "validation",
            "core_flow_completed": False,
            "time_to_value_minutes": 18,
            "required_intervention": True,
            "intervention_reason": "Mapping confusion",
            "trust_verdict": "no",
            "took_real_decision": False,
            "would_pay_today": False,
            "blockers": ["Mapping confusion"],
            "notes": "Could not proceed without help.",
        },
    ]

    for offset, payload in enumerate(initial_checkins, start=1):
        service.record_checkin(
            company_id=1,
            user_id=offset,
            **payload,
        )

    summary_before_target = service.readiness_summary(company_id=1)

    assert summary_before_target["launch_gate"]["current_design_partners"] == 4
    assert summary_before_target["launch_gate"]["current_core_flow_without_intervention"] == 3
    assert summary_before_target["launch_gate"]["current_real_decisions"] == 2
    assert summary_before_target["launch_gate"]["passed"] is False
    assert summary_before_target["launch_gate"]["remaining_design_partners"] == 1
    assert summary_before_target["launch_gate"]["remaining_core_flow_without_intervention"] == 0
    assert summary_before_target["launch_gate"]["remaining_real_decisions"] == 0

    service.record_checkin(
        company_id=1,
        user_id=5,
        participant_name="Emery",
        participant_id="emery",
        session_label="Pilot Session 5",
        stage_reached="business_health",
        core_flow_completed=True,
        time_to_value_minutes=11,
        required_intervention=False,
        intervention_reason=None,
        trust_verdict="yes",
        took_real_decision=False,
        would_pay_today=True,
        blockers=[],
        notes="Reached value without help.",
    )

    summary = service.readiness_summary(company_id=1)

    assert summary["launch_gate"]["current_design_partners"] == 5
    assert summary["launch_gate"]["current_core_flow_without_intervention"] == 4
    assert summary["launch_gate"]["current_real_decisions"] == 2
    assert summary["launch_gate"]["passed"] is True
    assert summary["launch_gate"]["remaining_design_partners"] == 0
    assert summary["launch_gate"]["remaining_core_flow_without_intervention"] == 0
    assert summary["metrics"]["sessions_logged"] == 5
    assert summary["metrics"]["sessions_requiring_intervention"] == 1
    assert summary["metrics"]["sessions_with_launch_blockers"] == 1
    assert summary["metrics"]["participants_with_trust_yes"] == 3
    assert summary["metrics"]["participants_would_pay_today"] == 3
    assert summary["metrics"]["median_time_to_value_minutes"] == 11.0
    assert summary["recent_blockers"][0]["participant_name"] == "Drew"
    assert summary["workspace"]["data_state"] == "no_data"
    assert summary["program"]["stage_options"][0]["value"] == "login"


def test_pilot_checkin_request_rejects_invalid_stage():
    with pytest.raises(ValidationError):
        PilotCheckinRequest(
            participant_name="Taylor",
            stage_reached="boardroom",
        )
