from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
)
from sqlalchemy.sql import func

from app.database import Base


class FactDatasetVersion(Base):
    __tablename__ = "fact_dataset_version"

    id = Column(Integer, primary_key=True, index=True)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False)
    created_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)

    version_label = Column(String(80), nullable=False)
    source_name = Column(String(255), nullable=True)
    source_format = Column(String(20), nullable=False, default="csv")
    dataset_mode = Column(String(20), nullable=False, default="replace")
    status = Column(String(20), nullable=False, default="completed")

    rows_received = Column(Integer, nullable=False, default=0)
    rows_parsed = Column(Integer, nullable=False, default=0)
    rows_canonical = Column(Integer, nullable=False, default=0)
    rows_modeled = Column(Integer, nullable=False, default=0)
    rows_rejected = Column(Integer, nullable=False, default=0)
    rows_inserted = Column(Integer, nullable=False, default=0)
    rows_skipped = Column(Integer, nullable=False, default=0)
    rejection_rate = Column(Float, nullable=True)

    quality_score = Column(Float, nullable=True)
    source_quality_score = Column(Float, nullable=True)
    modeling_coverage_score = Column(Float, nullable=True)
    trust_status = Column(String(20), nullable=True)
    decision_ready = Column(Boolean, nullable=False, default=True)
    top_rejection_reason = Column(String(80), nullable=True)
    quality_report_json = Column(Text, nullable=True)
    comparison_package_json = Column(Text, nullable=True)

    file_sha256 = Column(String(64), nullable=True)
    file_payload = Column(LargeBinary, nullable=True)

    active = Column(Boolean, nullable=False, default=False)
    activated_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        Index("ix_dataset_version_company_created", "company_id", "created_at"),
        Index("ix_dataset_version_company_active", "company_id", "active"),
    )
