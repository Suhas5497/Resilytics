from sqlalchemy import Column, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.sql import func

from app.database import Base


class FactPrivacyRequest(Base):
    __tablename__ = "fact_privacy_request"

    id = Column(Integer, primary_key=True, index=True)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    request_type = Column(String(30), nullable=False)  # export | delete | do_not_sell
    status = Column(String(20), nullable=False, default="completed")
    response_json = Column(Text, nullable=True)
    requested_at = Column(DateTime(timezone=True), server_default=func.now())
    completed_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("ix_privacy_request_company_requested", "company_id", "requested_at"),
        Index("ix_privacy_request_user_requested", "user_id", "requested_at"),
    )
