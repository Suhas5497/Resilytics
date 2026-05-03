from sqlalchemy import (
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.sql import func

from app.database import Base


class ShopifyAppPricingPlan(Base):
    __tablename__ = "shopify_app_pricing_plan"

    id = Column(Integer, primary_key=True, index=True)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False)
    app_id = Column(Integer, ForeignKey("shopify_app.id"), nullable=False)

    external_plan_id = Column(String, nullable=False)
    title = Column(String, nullable=True)
    price_amount = Column(Float, nullable=True)
    price_raw = Column(String, nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    __table_args__ = (
        UniqueConstraint("company_id", "external_plan_id", name="uq_shopify_app_plan_company_external"),
        Index("ix_shopify_app_plan_company_app", "company_id", "app_id"),
    )

