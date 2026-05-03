from __future__ import annotations

from datetime import date
from types import SimpleNamespace

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import models  # noqa: F401
from app.database import Base
from app.migrations import runner
from app.models.company import Company
from app.models.fact_decision_memory import FactDecisionMemory
from app.models.fact_intelligence_snapshot import FactIntelligenceSnapshot
from app.models.fact_scenario_option import FactScenarioOption
from app.models.fact_scenario_run import FactScenarioRun
from app.models.fact_shock_simulation_run import FactShockSimulationRun
from app.models.fact_shock_strategy_option import FactShockStrategyOption
from app.models.user import User
from app.services.intelligence.composite_intelligence_service import CompositeIntelligenceService
from app.services.learning.decision_memory_service import DecisionMemoryService


def _build_session():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    session = sessionmaker(bind=engine, autoflush=False, autocommit=False)()
    company = Company(name="JSONB Test Co")
    session.add(company)
    session.commit()
    session.refresh(company)

    user = User(
        email="jsonb@test.local",
        password_hash="hashed",
        company_id=company.id,
        role="admin",
    )
    session.add(user)
    session.commit()
    session.refresh(user)
    return session, company, user


def test_structured_json_columns_round_trip_with_sqlite():
    session, company, user = _build_session()
    try:
        snapshot = FactIntelligenceSnapshot(
            company_id=company.id,
            snapshot_date=date(2026, 3, 11),
            business_health_score=81.2,
            revenue_fragility_index=43.1,
            sku_dependency_risk=38.5,
            growth_momentum_signal=72.3,
            geographic_exposure_risk=25.0,
            operational_volatility_score=31.4,
            composite_intelligence_score=77.0,
            confidence_score=0.82,
            problem="Composite score below target.",
            cause="High concentration.",
            impact_json={"downside_probability_3m": 0.31},
            recommended_decision_json={"primary": "Diversify revenue mix"},
            expected_outcome_json={"projected_downside_reduction_pct": 18.0},
            model_version="INTELLIGENCE_v2",
        )
        session.add(snapshot)
        session.commit()

        scenario_run = FactScenarioRun(
            scenario_run_id="scenario-json-1",
            company_id=company.id,
            requested_by_user_id=user.id,
            question_text="What if revenue drops 20%?",
            assumptions_json={"revenue_decline_pct": 20},
            status="completed",
        )
        session.add(scenario_run)
        session.commit()
        session.refresh(scenario_run)

        scenario_option = FactScenarioOption(
            scenario_run_fk=scenario_run.id,
            company_id=company.id,
            option_name="Retention defense",
            rank=1,
            strategy_score=8.4,
            projected_revenue_delta_pct=3.2,
            projected_margin_delta_bps=120.0,
            risk_delta_json={"downside_probability": 0.24},
            recommended_mitigation_json={"actions": ["Launch retention offers"]},
            confidence=0.79,
        )
        session.add(scenario_option)

        decision_memory = FactDecisionMemory(
            memory_id="memory-json-1",
            company_id=company.id,
            scenario_run_id=scenario_run.scenario_run_id,
            strategy_name="Retention defense",
            context_json={"question": "What if revenue drops 20%?", "assumptions": {"revenue_decline_pct": 20}},
            predicted_revenue_delta_pct=3.2,
            predicted_margin_delta_bps=120.0,
            predicted_risk_delta_json={"downside_probability": 0.24},
            predicted_confidence=0.79,
            predicted_strategy_score=8.4,
            outcome_status="pending",
            actual_risk_delta_json={"downside_probability": 0.21},
        )
        session.add(decision_memory)

        shock_run = FactShockSimulationRun(
            shock_run_id="shock-json-1",
            company_id=company.id,
            requested_by_user_id=user.id,
            question_text="What if we lose our top customer?",
            shock_type="customer_churn",
            shock_parameters_json={"shock_type": "customer_churn", "percentage_change": 18},
            assumptions_json={"confidence_assumption": 0.74},
            status="completed",
            impact_json={"projected_revenue_delta_pct": -18.0},
            recommended_decision_json={"primary": "Accelerate customer acquisition"},
            expected_outcome_json={"expected_revenue_recovery_pct": 6.0},
            revenue_distribution_json={"confidence_interval_95_pct": [-22.0, -12.0]},
            risk_impact_json={"metric_deltas": {"business_health_score": -8.5}},
        )
        session.add(shock_run)
        session.commit()
        session.refresh(shock_run)

        shock_option = FactShockStrategyOption(
            shock_run_fk=shock_run.id,
            company_id=company.id,
            strategy_name="Accelerate acquisition",
            rank=1,
            strategy_score=8.9,
            expected_revenue_recovery_pct=6.0,
            expected_margin_recovery_bps=90.0,
            risk_reduction_score=0.68,
            probability_of_success=0.72,
            confidence_score=0.81,
            operational_feasibility=0.76,
            details_json={"recommended_mitigation": {"actions": ["Expand paid acquisition"]}},
        )
        session.add(shock_option)
        session.commit()

        stored_snapshot = session.query(FactIntelligenceSnapshot).first()
        stored_scenario = session.query(FactScenarioRun).first()
        stored_option = session.query(FactScenarioOption).first()
        stored_memory = session.query(FactDecisionMemory).first()
        stored_shock = session.query(FactShockSimulationRun).first()
        stored_shock_option = session.query(FactShockStrategyOption).first()

        assert stored_snapshot is not None
        assert stored_snapshot.impact_json["downside_probability_3m"] == 0.31
        assert stored_snapshot.recommended_decision_json["primary"] == "Diversify revenue mix"
        assert stored_scenario is not None
        assert stored_scenario.assumptions_json["revenue_decline_pct"] == 20
        assert stored_option is not None
        assert stored_option.risk_delta_json["downside_probability"] == 0.24
        assert stored_option.recommended_mitigation_json["actions"] == ["Launch retention offers"]
        assert stored_memory is not None
        assert stored_memory.context_json["assumptions"]["revenue_decline_pct"] == 20
        assert stored_memory.actual_risk_delta_json["downside_probability"] == 0.21
        assert stored_shock is not None
        assert stored_shock.shock_parameters_json["shock_type"] == "customer_churn"
        assert stored_shock.revenue_distribution_json["confidence_interval_95_pct"] == [-22.0, -12.0]
        assert stored_shock_option is not None
        assert stored_shock_option.details_json["recommended_mitigation"]["actions"] == ["Expand paid acquisition"]
    finally:
        session.close()


def test_latest_with_details_returns_persisted_or_derived_dominant_risk_driver():
    session, company, _user = _build_session()
    try:
        stored = FactIntelligenceSnapshot(
            company_id=company.id,
            snapshot_date=date(2026, 3, 12),
            business_health_score=61.2,
            revenue_fragility_index=68.4,
            sku_dependency_risk=77.9,
            growth_momentum_signal=54.1,
            geographic_exposure_risk=31.0,
            operational_volatility_score=45.7,
            composite_intelligence_score=58.6,
            confidence_score=0.83,
            problem="Composite score below target.",
            cause="High concentration.",
            impact_json={"downside_probability_3m": 0.34},
            recommended_decision_json={"primary": "Diversify revenue mix"},
            expected_outcome_json={"projected_downside_reduction_pct": 18.0},
            model_version="INTELLIGENCE_v2",
        )
        session.add(stored)
        session.commit()

        payload = CompositeIntelligenceService(session).latest_with_details(company_id=company.id)

        assert payload is not None
        assert payload["dominant_risk_driver"] == "sku_dependency_risk"

        stored.impact_json = {
            "downside_probability_3m": 0.34,
            "dominant_risk_driver": "revenue_fragility_index",
        }
        session.commit()

        refreshed = CompositeIntelligenceService(session).latest_with_details(company_id=company.id)

        assert refreshed is not None
        assert refreshed["dominant_risk_driver"] == "revenue_fragility_index"
    finally:
        session.close()


def test_decision_memory_context_filter_returns_matching_items():
    session, company, _user = _build_session()
    try:
        service = DecisionMemoryService(session)
        service.remember_strategies(
            company_id=company.id,
            scenario_run_id="scenario-a",
            context={"shock_input": {"shock_type": "revenue_decline"}, "question": "rev"},
            options=[
                {
                    "option_name": "Revenue defense",
                    "projected_revenue_delta_pct": 2.0,
                    "projected_margin_delta_bps": 50.0,
                    "risk_delta": {"downside_probability": 0.3},
                    "confidence": 0.7,
                    "strategy_score": 6.1,
                }
            ],
        )
        service.remember_strategies(
            company_id=company.id,
            scenario_run_id="scenario-b",
            context={"shock_input": {"shock_type": "customer_churn"}, "question": "customer"},
            options=[
                {
                    "option_name": "Acquisition acceleration",
                    "projected_revenue_delta_pct": 4.0,
                    "projected_margin_delta_bps": 80.0,
                    "risk_delta": {"downside_probability": 0.22},
                    "confidence": 0.8,
                    "strategy_score": 7.4,
                }
            ],
        )

        filtered = service.list_memory(
            company_id=company.id,
            context_contains={"shock_input": {"shock_type": "customer_churn"}},
        )

        assert len(filtered["items"]) == 1
        assert filtered["items"][0]["scenario_run_id"] == "scenario-b"
        assert filtered["items"][0]["context"]["shock_input"]["shock_type"] == "customer_churn"
    finally:
        session.close()


def test_jsonb_optimization_migration_emits_safe_casts_and_gin_indexes(monkeypatch):
    executed_sql: list[str] = []

    class _Result:
        def mappings(self):
            return self

        def first(self):
            return None

    class _FakeConnection:
        dialect = SimpleNamespace(name="postgresql")

        def execute(self, statement, params=None):
            executed_sql.append(str(statement))
            return _Result()

    fake_conn = _FakeConnection()
    lookup_counts: dict[tuple[str, str], int] = {}

    monkeypatch.setattr(runner, "_table_exists", lambda conn, table_name: True)
    monkeypatch.setattr(runner, "_column_exists", lambda conn, table_name, column_name: True)

    def _fake_udt_name(conn, table_name, column_name):
        key = (table_name, column_name)
        count = lookup_counts.get(key, 0)
        lookup_counts[key] = count + 1
        return "text" if count == 0 else "jsonb"

    monkeypatch.setattr(runner, "_postgres_column_udt_name", _fake_udt_name)

    runner._run_jsonb_optimization_migration(fake_conn)  # type: ignore[arg-type]

    assert any("CREATE OR REPLACE FUNCTION public.app_try_parse_jsonb" in sql for sql in executed_sql)
    assert any("DROP MATERIALIZED VIEW IF EXISTS mv_command_center_latest" in sql for sql in executed_sql)
    assert any(
        "ALTER TABLE fact_shock_simulation_run" in sql
        and "COALESCE(public.app_try_parse_jsonb(shock_parameters_json), '{}'::jsonb)" in sql
        for sql in executed_sql
    )
    assert any("CREATE INDEX IF NOT EXISTS ix_decision_memory_context_json_gin" in sql for sql in executed_sql)
    assert any("USING GIN (risk_impact_json)" in sql for sql in executed_sql)
