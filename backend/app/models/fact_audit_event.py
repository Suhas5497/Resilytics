from sqlalchemy import Column, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.sql import func

from app.database import Base


class FactAuditEvent(Base):
    __tablename__ = "fact_audit_event"

    id = Column(Integer, primary_key=True, index=True)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    event_type = Column(String(80), nullable=False)
    severity = Column(String(20), nullable=False, default="info")
    source = Column(String(50), nullable=False, default="api")
    ip_address = Column(String(64), nullable=True)
    request_id = Column(String(64), nullable=True)
    metadata_json = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        Index("ix_audit_event_company_created", "company_id", "created_at"),
        Index("ix_audit_event_type_created", "event_type", "created_at"),
    )
