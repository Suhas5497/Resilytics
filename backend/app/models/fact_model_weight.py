from sqlalchemy import Column, Integer, Float, String, Date, DateTime, ForeignKey
from sqlalchemy.sql import func

from app.database import Base


class FactModelWeight(Base):
    __tablename__ = "fact_model_weight"

    id = Column(Integer, primary_key=True, index=True)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False)

    snapshot_date = Column(Date, nullable=False)

    growth_weight = Column(Float, nullable=False)
    stability_weight = Column(Float, nullable=False)
    concentration_weight = Column(Float, nullable=False)
    geo_weight = Column(Float, nullable=False)
    ops_weight = Column(Float, nullable=False)

    reliability_score = Column(Float, nullable=False, default=0.0)
    method = Column(String, nullable=False, default="adaptive_ema")
    model_version = Column(String, nullable=False, default="WEIGHTS_v1")

    created_at = Column(DateTime(timezone=True), server_default=func.now())
