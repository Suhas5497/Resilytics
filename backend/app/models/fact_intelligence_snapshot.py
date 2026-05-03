from sqlalchemy import (
    Column,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.sql import func

from app.database import Base
from app.models.sql_types import structured_json_type


class FactIntelligenceSnapshot(Base):
    __tablename__ = "fact_intelligence_snapshot"

    id = Column(Integer, primary_key=True, index=True)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False)
    snapshot_date = Column(Date, nullable=False)

    business_health_score = Column(Float, nullable=False)
    revenue_fragility_index = Column(Float, nullable=False)
    sku_dependency_risk = Column(Float, nullable=False)
    growth_momentum_signal = Column(Float, nullable=False)
    geographic_exposure_risk = Column(Float, nullable=False)
    operational_volatility_score = Column(Float, nullable=False)
    composite_intelligence_score = Column(Float, nullable=False)
    confidence_score = Column(Float, nullable=False, default=0.0)

    problem = Column(Text, nullable=True)
    cause = Column(Text, nullable=True)
    impact_json = Column(structured_json_type(), nullable=True)
    recommended_decision_json = Column(structured_json_type(), nullable=True)
    expected_outcome_json = Column(structured_json_type(), nullable=True)

    model_version = Column(String(60), nullable=False, default="INTELLIGENCE_v2")
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        UniqueConstraint(
            "company_id",
            "snapshot_date",
            "model_version",
            name="uq_intelligence_snapshot_company_date_model",
        ),
        Index("ix_intelligence_snapshot_company_date", "company_id", "snapshot_date"),
    )
