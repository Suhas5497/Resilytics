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


class FactConnectorRegistry(Base):
    __tablename__ = "fact_connector_registry"

    id = Column(Integer, primary_key=True, index=True)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False)
    connector_type = Column(String(40), nullable=False)
    display_name = Column(String(120), nullable=False)
    status = Column(String(20), nullable=False, default="active")
    config_json = Column(Text, nullable=True)
    encrypted_credentials = Column(Text, nullable=True)
    metadata_json = Column(Text, nullable=True)
    last_tested_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    __table_args__ = (
        Index("ix_connector_registry_company_type", "company_id", "connector_type"),
        Index("ix_connector_registry_company_status", "company_id", "status"),
    )
