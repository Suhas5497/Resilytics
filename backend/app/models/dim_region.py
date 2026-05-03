from sqlalchemy import Column, Integer, String, ForeignKey, DateTime
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from app.database import Base


class DimRegion(Base):
    __tablename__ = "dim_region"

    id = Column(Integer, primary_key=True, index=True)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False)

    region_name = Column(String, nullable=False)

    created_at = Column(DateTime(timezone=True), server_default=func.now())

    company = relationship("Company")