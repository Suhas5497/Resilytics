from sqlalchemy import (
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.sql import func

from app.database import Base


class ShopifyAppKeyBenefit(Base):
    __tablename__ = "shopify_app_key_benefit"

    id = Column(Integer, primary_key=True, index=True)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False)
    app_id = Column(Integer, ForeignKey("shopify_app.id"), nullable=False)

    title = Column(String, nullable=True)
    description = Column(Text, nullable=False)
    benefit_hash = Column(String(64), nullable=False)

    created_at = Column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        UniqueConstraint("company_id", "benefit_hash", name="uq_shopify_app_benefit_hash"),
        Index("ix_shopify_app_benefit_company_app", "company_id", "app_id"),
    )

