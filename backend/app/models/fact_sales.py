from sqlalchemy import Boolean, Column, Float, ForeignKey, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import relationship
from app.database import Base


class FactSales(Base):
    __tablename__ = "fact_sales"

    id = Column(Integer, primary_key=True, index=True)

    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False)
    product_id = Column(Integer, ForeignKey("dim_product.id"), nullable=False)
    customer_id = Column(Integer, ForeignKey("dim_customer.id"), nullable=True)
    region_id = Column(Integer, ForeignKey("dim_region.id"), nullable=True)
    time_id = Column(Integer, ForeignKey("dim_time.id"), nullable=False)

    quantity = Column(Float, nullable=False)
    price_per_unit = Column(Float, nullable=False)
    sales_amount = Column(Float, nullable=False)
    # is_return: TRUE when this row represents a product return (sales_amount <= 0).
    is_return = Column(Boolean, nullable=False, default=False, server_default="false")
    # gross_sales_amount: ABS(sales_amount) — useful for gross vs. net aggregations.
    gross_sales_amount = Column(Float, nullable=True)
    margin_amount = Column(Float, nullable=True)
    hour_of_day = Column(Integer, nullable=True)
    row_hash = Column(String(64), nullable=True)
    ingestion_run_id = Column(Integer, ForeignKey("fact_ingestion_run.id"), nullable=True)
    dataset_version_id = Column(Integer, ForeignKey("fact_dataset_version.id"), nullable=True)

    product = relationship("DimProduct")
    customer = relationship("DimCustomer")
    region = relationship("DimRegion")
    time = relationship("DimTime")
    company = relationship("Company")

    __table_args__ = (
        UniqueConstraint("company_id", "row_hash", name="uq_fact_sales_company_row_hash"),
        Index("ix_fact_sales_company_time", "company_id", "time_id"),
        Index("ix_fact_sales_company_hour", "company_id", "hour_of_day"),
        Index("ix_fact_sales_dataset_version", "company_id", "dataset_version_id"),
    )
