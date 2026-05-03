from sqlalchemy import (
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.sql import func

from app.database import Base
from app.models.sql_types import structured_json_type


class FactShockSimulationRun(Base):
    __tablename__ = "fact_shock_simulation_run"

    id = Column(Integer, primary_key=True, index=True)
    shock_run_id = Column(String(64), nullable=False, unique=True, index=True)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False)
    requested_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)

    question_text = Column(Text, nullable=True)
    shock_type = Column(String(40), nullable=False)
    shock_parameters_json = Column(structured_json_type(), nullable=False)
    assumptions_json = Column(structured_json_type(), nullable=True)
    status = Column(String(20), nullable=False, default="completed")
    error_message = Column(Text, nullable=True)

    iterations = Column(Integer, nullable=False, default=10000)
    model_version = Column(String(60), nullable=False, default="SHOCK_SIM_v1")

    problem = Column(Text, nullable=True)
    cause = Column(Text, nullable=True)
    impact_json = Column(structured_json_type(), nullable=True)
    recommended_decision_json = Column(structured_json_type(), nullable=True)
    expected_outcome_json = Column(structured_json_type(), nullable=True)
    revenue_distribution_json = Column(structured_json_type(), nullable=True)
    risk_impact_json = Column(structured_json_type(), nullable=True)

    started_at = Column(DateTime(timezone=True), server_default=func.now())
    completed_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        Index("ix_shock_run_company_created", "company_id", "created_at"),
        Index("ix_shock_run_company_status", "company_id", "status"),
        Index("ix_shock_run_company_type", "company_id", "shock_type"),
    )
