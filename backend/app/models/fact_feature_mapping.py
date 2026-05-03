from sqlalchemy import Column, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.sql import func

from app.database import Base


class FactFeatureMapping(Base):
    __tablename__ = "fact_feature_mapping"

    id = Column(Integer, primary_key=True, index=True)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False)
    source_type = Column(String(40), nullable=False)
    mapping_json = Column(Text, nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    __table_args__ = (
        UniqueConstraint("company_id", "source_type", name="uq_feature_mapping_company_source"),
        Index("ix_feature_mapping_company_source", "company_id", "source_type"),
    )
