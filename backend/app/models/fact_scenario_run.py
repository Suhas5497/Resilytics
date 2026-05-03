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


class FactScenarioRun(Base):
    __tablename__ = "fact_scenario_run"

    id = Column(Integer, primary_key=True, index=True)
    scenario_run_id = Column(String(64), nullable=False, unique=True, index=True)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False)
    requested_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)

    question_text = Column(Text, nullable=False)
    assumptions_json = Column(structured_json_type(), nullable=True)
    status = Column(String(20), nullable=False, default="completed")
    error_message = Column(Text, nullable=True)

    model_version = Column(String(60), nullable=False, default="SCENARIO_RUN_v1")
    started_at = Column(DateTime(timezone=True), server_default=func.now())
    completed_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        Index("ix_scenario_run_company_created", "company_id", "created_at"),
        Index("ix_scenario_run_company_status", "company_id", "status"),
    )
