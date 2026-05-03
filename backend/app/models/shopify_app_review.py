from sqlalchemy import (
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.sql import func

from app.database import Base


class ShopifyAppReview(Base):
    __tablename__ = "shopify_app_review"

    id = Column(Integer, primary_key=True, index=True)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False)
    app_id = Column(Integer, ForeignKey("shopify_app.id"), nullable=False)

    author = Column(String, nullable=True)
    rating = Column(Float, nullable=True)
    posted_at = Column(DateTime(timezone=True), nullable=True)
    body = Column(Text, nullable=True)
    helpful_count = Column(Integer, nullable=True)
    developer_reply = Column(Text, nullable=True)
    developer_reply_posted_at = Column(DateTime(timezone=True), nullable=True)

    review_hash = Column(String(64), nullable=False)

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    __table_args__ = (
        UniqueConstraint("company_id", "review_hash", name="uq_shopify_app_review_hash"),
        Index("ix_shopify_app_review_company_app", "company_id", "app_id"),
    )

