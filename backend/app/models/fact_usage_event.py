from sqlalchemy import Column, Integer, String, DateTime, Text
from sqlalchemy.sql import func

from app.database import Base


class FactUsageEvent(Base):
    __tablename__ = "fact_usage_event"

    id = Column(Integer, primary_key=True, index=True)
    company_id = Column(Integer, nullable=False, index=True)
    event_type = Column(String(50), nullable=False)   # ai_query | shock_simulation | scenario_simulation | rows_ingested
    quantity = Column(Integer, nullable=False, default=1)
    period_month = Column(String(7), nullable=False)  # YYYY-MM
    metadata_json = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
