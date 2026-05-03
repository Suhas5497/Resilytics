from sqlalchemy import Column, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.sql import func

from app.database import Base


class FactIngestionRun(Base):
    __tablename__ = "fact_ingestion_run"

    id = Column(Integer, primary_key=True, index=True)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False)

    run_kind = Column(String, nullable=False, default="sales")
    source_type = Column(String, nullable=False, default="csv")
    source_name = Column(String, nullable=True)
    status = Column(String, nullable=False, default="pending")

    rows_input = Column(Integer, nullable=False, default=0)
    rows_output = Column(Integer, nullable=False, default=0)
    rows_inserted = Column(Integer, nullable=False, default=0)
    rows_skipped = Column(Integer, nullable=False, default=0)

    validation_json = Column(Text, nullable=True)
    summary_json = Column(Text, nullable=True)
    error_message = Column(Text, nullable=True)

    started_at = Column(DateTime(timezone=True), server_default=func.now())
    completed_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("ix_ingestion_run_company_started", "company_id", "started_at"),
        Index("ix_ingestion_run_company_kind", "company_id", "run_kind"),
    )

