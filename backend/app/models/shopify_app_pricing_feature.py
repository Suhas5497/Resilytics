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


class ShopifyAppPricingFeature(Base):
    __tablename__ = "shopify_app_pricing_feature"

    id = Column(Integer, primary_key=True, index=True)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False)
    app_id = Column(Integer, ForeignKey("shopify_app.id"), nullable=False)
    pricing_plan_id = Column(Integer, ForeignKey("shopify_app_pricing_plan.id"), nullable=False)

    feature = Column(Text, nullable=False)
    feature_hash = Column(String(64), nullable=False)

    created_at = Column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        UniqueConstraint("company_id", "feature_hash", name="uq_shopify_app_plan_feature_hash"),
        Index("ix_shopify_app_feature_company_plan", "company_id", "pricing_plan_id"),
    )

