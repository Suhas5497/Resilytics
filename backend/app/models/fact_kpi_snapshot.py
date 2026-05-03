from sqlalchemy import Column, Integer, Float, String, Date, ForeignKey, DateTime
from sqlalchemy.sql import func
from app.database import Base


class FactKpiSnapshot(Base):
    __tablename__ = "fact_kpi_snapshot"

    id = Column(Integer, primary_key=True, index=True)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False)

    snapshot_date = Column(Date, nullable=False)

    growth_score = Column(Float, nullable=False)
    stability_score = Column(Float, nullable=False)
    concentration_score = Column(Float, nullable=False)
    geo_score = Column(Float, nullable=False)
    ops_score = Column(Float, nullable=False)

    rdi_score = Column(Float, nullable=False)
    risk_class = Column(String, nullable=False)
    confidence_score = Column(Float, nullable=False)

    model_version = Column(String, nullable=False)

    created_at = Column(DateTime(timezone=True), server_default=func.now())