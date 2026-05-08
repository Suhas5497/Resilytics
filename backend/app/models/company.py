from sqlalchemy import Boolean, Column, Integer, String, DateTime, Text
from sqlalchemy.sql import func
from app.database import Base


class Company(Base):
    __tablename__ = "companies"

    id = Column(Integer, primary_key=True, index=True)

    # Identity
    name = Column(String, nullable=False, unique=True)
    industry = Column(String, nullable=True)
    country = Column(String, nullable=True)

    # Shopify Integration
    shopify_store_url = Column(String, nullable=True)
    shopify_credentials_encrypted = Column(Text, nullable=True)

    # Subscription
    subscription_plan = Column(String, default="free")
    subscription_status = Column(String, default="active")
    razorpay_customer_id = Column(String, nullable=True, index=True)
    razorpay_subscription_id = Column(String, nullable=True)
    ccpa_do_not_sell = Column(Boolean, nullable=False, default=False)
    privacy_contact_email = Column(String, nullable=True)
    deleted_at = Column(DateTime(timezone=True), nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now())
