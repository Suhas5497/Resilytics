from sqlalchemy import (
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
)
from sqlalchemy.sql import func

from app.database import Base
from app.models.sql_types import structured_json_type


class FactDecisionMemory(Base):
    __tablename__ = "fact_decision_memory"

    id = Column(Integer, primary_key=True, index=True)
    memory_id = Column(String(64), nullable=False, unique=True, index=True)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False)
    scenario_run_id = Column(String(64), nullable=True)
    strategy_name = Column(String(180), nullable=False)
    context_json = Column(structured_json_type(), nullable=True)

    predicted_revenue_delta_pct = Column(Float, nullable=True)
    predicted_margin_delta_bps = Column(Float, nullable=True)
    predicted_risk_delta_json = Column(structured_json_type(), nullable=True)
    predicted_confidence = Column(Float, nullable=True)
    predicted_strategy_score = Column(Float, nullable=True)

    outcome_status = Column(String(20), nullable=False, default="pending")
    actual_revenue_delta_pct = Column(Float, nullable=True)
    actual_margin_delta_bps = Column(Float, nullable=True)
    actual_risk_delta_json = Column(structured_json_type(), nullable=True)
    success_score = Column(Float, nullable=True)
    calibration_error = Column(Float, nullable=True)
    realized_at = Column(DateTime(timezone=True), nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    __table_args__ = (
        Index("ix_decision_memory_company_created", "company_id", "created_at"),
        Index("ix_decision_memory_company_strategy", "company_id", "strategy_name"),
        Index("ix_decision_memory_company_status", "company_id", "outcome_status"),
    )
