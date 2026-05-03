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


class ShopifyApp(Base):
    __tablename__ = "shopify_app"

    id = Column(Integer, primary_key=True, index=True)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False)

    external_app_id = Column(String, nullable=False)
    url = Column(String, nullable=True)
    title = Column(String, nullable=False)
    developer = Column(String, nullable=True)
    developer_link = Column(String, nullable=True)
    icon = Column(String, nullable=True)

    rating = Column(Float, nullable=True)
    reviews_count = Column(Integer, nullable=True)
    description_raw = Column(Text, nullable=True)
    description = Column(Text, nullable=True)
    tagline = Column(Text, nullable=True)
    pricing_hint = Column(String, nullable=True)
    lastmod = Column(DateTime(timezone=True), nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    __table_args__ = (
        UniqueConstraint("company_id", "external_app_id", name="uq_shopify_app_company_external"),
        Index("ix_shopify_app_company_title", "company_id", "title"),
    )

