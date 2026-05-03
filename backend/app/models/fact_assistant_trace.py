from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.sql import func

from app.database import Base
from app.models.sql_types import structured_json_type


class FactAssistantTrace(Base):
    __tablename__ = "fact_assistant_trace"

    id = Column(Integer, primary_key=True, index=True)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    conversation_id = Column(String(64), nullable=False, index=True)
    trace_id = Column(String(64), nullable=False, unique=True, index=True)

    question_text = Column(Text, nullable=False)
    detected_intent = Column(String(64), nullable=False)
    context_type = Column(String(64), nullable=True)
    context_severity = Column(String(32), nullable=True)
    llm_used = Column(Boolean, nullable=False, default=False)
    fallback_mode = Column(String(64), nullable=True)

    plan_json = Column(structured_json_type(), nullable=True)
    tool_trace_json = Column(structured_json_type(), nullable=True)
    response_signature_json = Column(structured_json_type(), nullable=True)
    result_summary_json = Column(structured_json_type(), nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (
        Index("ix_assistant_trace_company_user_created", "company_id", "user_id", "created_at"),
        Index("ix_assistant_trace_conversation_created", "conversation_id", "created_at"),
        Index("ix_assistant_trace_company_intent_created", "company_id", "detected_intent", "created_at"),
    )
