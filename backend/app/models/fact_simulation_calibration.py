from sqlalchemy import Column, Date, DateTime, Float, ForeignKey, Index, Integer, String
from sqlalchemy.sql import func

from app.database import Base
from app.models.sql_types import structured_json_type


class FactSimulationCalibration(Base):
    __tablename__ = "fact_simulation_calibration"

    id = Column(Integer, primary_key=True, index=True)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False)
    model_scope = Column(String(20), nullable=False)
    model_version = Column(String(60), nullable=False)
    distribution_family = Column(String(20), nullable=False)

    train_start_date = Column(Date, nullable=True)
    train_end_date = Column(Date, nullable=True)
    sample_size = Column(Integer, nullable=False, default=0)

    parameter_json = Column(structured_json_type(), nullable=False)
    backtest_metrics_json = Column(structured_json_type(), nullable=False)
    reliability_score = Column(Float, nullable=False, default=0.0)
    status = Column(String(20), nullable=False, default="fallback")

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    __table_args__ = (
        Index("ix_simulation_calibration_company_scope_created", "company_id", "model_scope", "created_at"),
        Index("ix_simulation_calibration_company_scope_train_end", "company_id", "model_scope", "train_end_date"),
        Index("ix_simulation_calibration_company_scope_status", "company_id", "model_scope", "status"),
    )
