from sqlalchemy import Column, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.sql import func

from app.database import Base


class FactIngestionIssue(Base):
    __tablename__ = "fact_ingestion_issue"

    id = Column(Integer, primary_key=True, index=True)
    ingestion_run_id = Column(Integer, ForeignKey("fact_ingestion_run.id"), nullable=False)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False)

    issue_type = Column(String, nullable=False)
    severity = Column(String, nullable=False, default="warning")
    field_name = Column(String, nullable=True)
    message = Column(Text, nullable=False)
    affected_rows = Column(Integer, nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        Index("ix_ingestion_issue_run", "ingestion_run_id"),
        Index("ix_ingestion_issue_company_created", "company_id", "created_at"),
    )

