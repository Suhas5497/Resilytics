from sqlalchemy import Boolean, Column, DateTime, Float, ForeignKey, Index, Integer, String
from sqlalchemy.sql import func

from app.database import Base


class FactAlertRule(Base):
    __tablename__ = "fact_alert_rule"

    id = Column(Integer, primary_key=True, index=True)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False)
    created_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)

    name = Column(String(120), nullable=False)
    metric_key = Column(String(80), nullable=False)
    operator = Column(String(12), nullable=False)
    threshold_value = Column(Float, nullable=False)
    severity = Column(String(20), nullable=False, default="warning")
    enabled = Column(Boolean, nullable=False, default=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    __table_args__ = (
        Index("ix_alert_rule_company_enabled", "company_id", "enabled"),
        Index("ix_alert_rule_company_metric", "company_id", "metric_key"),
    )

