from sqlalchemy import (
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.sql import func

from app.database import Base


class FactRiskDriverContribution(Base):
    __tablename__ = "fact_risk_driver_contribution"

    id = Column(Integer, primary_key=True, index=True)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False)
    intelligence_snapshot_id = Column(
        Integer,
        ForeignKey("fact_intelligence_snapshot.id"),
        nullable=False,
    )

    driver_key = Column(String(80), nullable=False)
    driver_label = Column(String(180), nullable=False)
    contribution_score = Column(Float, nullable=False, default=0.0)
    severity = Column(String(20), nullable=False, default="info")
    evidence_json = Column(Text, nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        Index("ix_risk_driver_snapshot", "intelligence_snapshot_id"),
        Index("ix_risk_driver_company_created", "company_id", "created_at"),
    )
