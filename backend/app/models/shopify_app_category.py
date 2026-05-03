from sqlalchemy import (
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    UniqueConstraint,
)
from sqlalchemy.sql import func

from app.database import Base


class ShopifyAppCategory(Base):
    __tablename__ = "shopify_app_category"

    id = Column(Integer, primary_key=True, index=True)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False)
    app_id = Column(Integer, ForeignKey("shopify_app.id"), nullable=False)
    category_id = Column(Integer, ForeignKey("shopify_category.id"), nullable=False)

    created_at = Column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        UniqueConstraint("company_id", "app_id", "category_id", name="uq_shopify_app_category_pair"),
        Index("ix_shopify_app_category_company_app", "company_id", "app_id"),
    )

