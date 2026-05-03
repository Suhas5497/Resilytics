from sqlalchemy import Column, Integer, Float, String, Date, DateTime, ForeignKey, Text
from sqlalchemy.sql import func

from app.database import Base


class FactModelDrift(Base):
    __tablename__ = "fact_model_drift"

    id = Column(Integer, primary_key=True, index=True)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False)

    drift_date = Column(Date, nullable=False)

    kl_divergence = Column(Float, nullable=False, default=0.0)
    hhi_shift = Column(Float, nullable=False, default=0.0)
    growth_variance_shift = Column(Float, nullable=False, default=0.0)
    rdi_variance_shift = Column(Float, nullable=False, default=0.0)

    drift_score = Column(Float, nullable=False, default=0.0)
    alert_flag = Column(String, nullable=False, default="NO_ALERT")

    details_json = Column(Text, nullable=True)
    model_version = Column(String, nullable=False, default="DRIFT_v1")

    created_at = Column(DateTime(timezone=True), server_default=func.now())
