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


class FactScenarioOption(Base):
    __tablename__ = "fact_scenario_option"

    id = Column(Integer, primary_key=True, index=True)
    scenario_run_fk = Column(Integer, ForeignKey("fact_scenario_run.id"), nullable=False)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False)

    option_name = Column(String(180), nullable=False)
    rank = Column(Integer, nullable=False)
    strategy_score = Column(Float, nullable=False, default=0.0)
    projected_revenue_delta_pct = Column(Float, nullable=False, default=0.0)
    projected_margin_delta_bps = Column(Float, nullable=False, default=0.0)
    risk_delta_json = Column(structured_json_type(), nullable=True)
    recommended_mitigation_json = Column(structured_json_type(), nullable=True)
    confidence = Column(Float, nullable=False, default=0.0)

    created_at = Column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        Index("ix_scenario_option_run", "scenario_run_fk"),
        Index("ix_scenario_option_company_created", "company_id", "created_at"),
    )
