from sqlalchemy import (
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.sql import func

from app.database import Base


class FactConnectorHealth(Base):
    __tablename__ = "fact_connector_health"

    id = Column(Integer, primary_key=True, index=True)
    connector_registry_id = Column(Integer, ForeignKey("fact_connector_registry.id"), nullable=False)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False)
    connector_type = Column(String(40), nullable=False)
    status = Column(String(20), nullable=False, default="healthy")
    sync_lag_minutes = Column(Float, nullable=True)
    error_rate_24h = Column(Float, nullable=True)
    rows_processed_24h = Column(Integer, nullable=True)
    last_success_at = Column(DateTime(timezone=True), nullable=True)
    last_error_at = Column(DateTime(timezone=True), nullable=True)
    last_error_message = Column(Text, nullable=True)
    details_json = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    __table_args__ = (
        Index("ix_connector_health_company_type", "company_id", "connector_type"),
        Index("ix_connector_health_company_status", "company_id", "status"),
        Index("ix_connector_health_registry", "connector_registry_id"),
    )
