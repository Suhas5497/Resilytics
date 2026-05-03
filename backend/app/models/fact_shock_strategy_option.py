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


class FactShockStrategyOption(Base):
    __tablename__ = "fact_shock_strategy_option"

    id = Column(Integer, primary_key=True, index=True)
    shock_run_fk = Column(Integer, ForeignKey("fact_shock_simulation_run.id"), nullable=False)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False)

    strategy_name = Column(String(180), nullable=False)
    rank = Column(Integer, nullable=False)
    strategy_score = Column(Float, nullable=False, default=0.0)
    expected_revenue_recovery_pct = Column(Float, nullable=False, default=0.0)
    expected_margin_recovery_bps = Column(Float, nullable=False, default=0.0)
    risk_reduction_score = Column(Float, nullable=False, default=0.0)
    probability_of_success = Column(Float, nullable=False, default=0.0)
    confidence_score = Column(Float, nullable=False, default=0.0)
    operational_feasibility = Column(Float, nullable=False, default=0.0)
    details_json = Column(structured_json_type(), nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        Index("ix_shock_strategy_run", "shock_run_fk"),
        Index("ix_shock_strategy_company_created", "company_id", "created_at"),
        Index("ix_shock_strategy_company_rank", "company_id", "rank"),
    )
