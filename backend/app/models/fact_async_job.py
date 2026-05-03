from sqlalchemy import Column, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.sql import func

from app.database import Base


class FactAsyncJob(Base):
    __tablename__ = "fact_async_job"

    id = Column(Integer, primary_key=True, index=True)
    job_id = Column(String(64), nullable=False, unique=True, index=True)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False)

    job_type = Column(String, nullable=False)
    status = Column(String, nullable=False, default="queued")
    queue_name = Column(String(32), nullable=True)
    payload_hash = Column(String(64), nullable=True)
    submitted_by = Column(String(120), nullable=True)
    attempts = Column(Integer, nullable=False, default=0)
    lock_owner = Column(String(128), nullable=True)
    lease_until = Column(DateTime(timezone=True), nullable=True)
    rq_job_id = Column(String(64), nullable=True)

    request_json = Column(Text, nullable=True)
    encrypted_request_json = Column(Text, nullable=True)
    result_json = Column(Text, nullable=True)
    result_ref = Column(Text, nullable=True)
    error_message = Column(Text, nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    started_at = Column(DateTime(timezone=True), nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    dead_lettered_at = Column(DateTime(timezone=True), nullable=True)
    cancelled_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("ix_async_job_company_created", "company_id", "created_at"),
        Index("ix_async_job_company_status", "company_id", "status"),
        Index("ix_async_job_lease", "status", "lease_until", "created_at"),
        Index("ix_async_job_company_type_payload", "company_id", "job_type", "payload_hash"),
    )
