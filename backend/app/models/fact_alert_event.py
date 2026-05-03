from sqlalchemy import Column, DateTime, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.sql import func

from app.database import Base


class FactAlertEvent(Base):
    __tablename__ = "fact_alert_event"

    id = Column(Integer, primary_key=True, index=True)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False)
    rule_id = Column(Integer, ForeignKey("fact_alert_rule.id"), nullable=True)

    status = Column(String(20), nullable=False, default="open")
    severity = Column(String(20), nullable=False, default="warning")
    metric_key = Column(String(80), nullable=False)
    metric_value = Column(Float, nullable=True)
    threshold_value = Column(Float, nullable=True)
    message = Column(Text, nullable=False)
    context_json = Column(Text, nullable=True)

    acknowledged_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    acknowledged_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        Index("ix_alert_event_company_status_created", "company_id", "status", "created_at"),
        Index("ix_alert_event_company_metric_created", "company_id", "metric_key", "created_at"),
    )

