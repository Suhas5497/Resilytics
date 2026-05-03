from sqlalchemy import Column, Integer, Float, Date, ForeignKey, DateTime
from sqlalchemy.sql import func
from app.database import Base


class FactDailyRevenue(Base):
    __tablename__ = "fact_daily_revenue"

    id = Column(Integer, primary_key=True, index=True)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False)

    date = Column(Date, nullable=False)

    total_revenue = Column(Float, nullable=False)
    total_orders = Column(Integer, nullable=False)
    avg_order_value = Column(Float, nullable=False)
    volatility_index = Column(Float, nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now())