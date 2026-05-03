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


class FactStreamDlq(Base):
    __tablename__ = "fact_stream_dlq"

    id = Column(Integer, primary_key=True, index=True)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=True)
    topic = Column(String(120), nullable=False)
    event_id = Column(String(64), nullable=False, index=True)
    event_type = Column(String(120), nullable=False)
    payload_json = Column(Text, nullable=True)
    error_message = Column(Text, nullable=True)
    retry_count = Column(Integer, nullable=False, default=0)
    source_service = Column(String(80), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        Index("ix_stream_dlq_topic_created", "topic", "created_at"),
        Index("ix_stream_dlq_company_created", "company_id", "created_at"),
    )
