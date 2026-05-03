from sqlalchemy import (
    Column,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.sql import func

from app.database import Base


class FactExecutiveReport(Base):
    __tablename__ = "fact_executive_report"

    id = Column(Integer, primary_key=True, index=True)
    report_id = Column(String(64), nullable=False, unique=True, index=True)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False)
    generated_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)

    report_type = Column(String(40), nullable=False, default="board_pack")
    period_start = Column(Date, nullable=True)
    period_end = Column(Date, nullable=True)
    status = Column(String(20), nullable=False, default="completed")

    summary_json = Column(Text, nullable=False)
    artifact_markdown = Column(Text, nullable=True)
    model_version = Column(String(60), nullable=False, default="EXEC_REPORT_v1")

    created_at = Column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        Index("ix_executive_report_company_created", "company_id", "created_at"),
        Index("ix_executive_report_company_type", "company_id", "report_type"),
    )
