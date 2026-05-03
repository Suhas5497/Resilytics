from sqlalchemy import Column, Integer, Float, String, DateTime, ForeignKey, Text
from sqlalchemy.sql import func
from app.database import Base


class FactDecisionLog(Base):
    __tablename__ = "fact_decision_log"

    id = Column(Integer, primary_key=True, index=True)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False)
    decision_type = Column(String, nullable=False)
    parameters = Column(Text, nullable=True)

    predicted_delta_rrs = Column(Float, nullable=True)
    predicted_revenue_delta = Column(Float, nullable=True)
    predicted_margin_delta = Column(Float, nullable=True)
    predicted_volatility_delta = Column(Float, nullable=True)
    simulation_confidence = Column(Float, nullable=True)

    actual_revenue_delta = Column(Float, nullable=True)
    actual_margin_delta = Column(Float, nullable=True)
    actual_volatility_delta = Column(Float, nullable=True)
    prediction_error = Column(Float, nullable=True)
    error_magnitude = Column(Float, nullable=True)
    direction_accuracy = Column(Float, nullable=True)

    model_version = Column(String, nullable=False)

    decision_status = Column(String, default="pending")
    evaluation_date = Column(DateTime, nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now())
