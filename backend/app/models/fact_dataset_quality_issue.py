from sqlalchemy import Column, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.sql import func

from app.database import Base


class FactDatasetQualityIssue(Base):
    __tablename__ = "fact_dataset_quality_issue"

    id = Column(Integer, primary_key=True, index=True)
    dataset_version_id = Column(Integer, ForeignKey("fact_dataset_version.id"), nullable=False)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False)

    severity = Column(String(20), nullable=False, default="warning")
    issue_type = Column(String(60), nullable=False)
    field_name = Column(String(120), nullable=True)
    message = Column(Text, nullable=False)
    affected_rows = Column(Integer, nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        Index("ix_dataset_quality_issue_version", "dataset_version_id"),
        Index("ix_dataset_quality_issue_company_created", "company_id", "created_at"),
    )

