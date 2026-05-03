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


class FactRootCauseGraph(Base):
    __tablename__ = "fact_root_cause_graph"

    id = Column(Integer, primary_key=True, index=True)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False)
    intelligence_snapshot_id = Column(
        Integer,
        ForeignKey("fact_intelligence_snapshot.id"),
        nullable=False,
    )

    source_driver = Column(String(80), nullable=False)
    target_driver = Column(String(80), nullable=False)
    effect_size = Column(Float, nullable=False, default=0.0)
    confidence = Column(Float, nullable=False, default=0.0)

    created_at = Column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        Index("ix_root_cause_snapshot", "intelligence_snapshot_id"),
        Index("ix_root_cause_company_created", "company_id", "created_at"),
    )
