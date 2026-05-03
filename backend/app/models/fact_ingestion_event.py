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


class FactIngestionEvent(Base):
    __tablename__ = "fact_ingestion_event"

    id = Column(Integer, primary_key=True, index=True)
    event_id = Column(String(64), nullable=False, unique=True, index=True)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False)
    source_name = Column(String(120), nullable=False, default="unknown")
    event_type = Column(String(80), nullable=False, default="ingestion.received")
    status = Column(String(20), nullable=False, default="received")
    payload_json = Column(Text, nullable=True)
    error_message = Column(Text, nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    processed_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("ix_ingestion_event_company_created", "company_id", "created_at"),
        Index("ix_ingestion_event_company_status", "company_id", "status"),
    )
