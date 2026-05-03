from __future__ import annotations

import pandas as pd
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import models  # noqa: F401
from app.database import Base
from app.models.company import Company
from app.services.ingestion.connector_ingestion_service import ConnectorIngestionService
from app.services.warehouse.ingestion_service import ingest_sales_dataframe


@pytest.fixture()
def db_session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    Base.metadata.create_all(bind=engine)
    session = TestingSessionLocal()
    session.add(Company(id=1, name="Acme"))
    session.commit()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def test_shopify_payload_expands_line_items_into_row_level_sales(db_session):
    service = ConnectorIngestionService(db_session)
    rows = [
        {
            "id": 101,
            "created_at": "2026-03-01T10:00:00Z",
            "processed_at": "2026-03-01T10:05:00Z",
            "total_price": "39.98",
            "currency": "USD",
            "source_name": "web",
            "customer": {"id": "cust-1"},
            "shipping_address": {"city": "Austin"},
            "line_items": [
                {"id": 1, "sku": "SKU-ALPHA", "title": "Alpha", "quantity": 2, "price": "9.99"},
                {"id": 2, "sku": "SKU-BETA", "title": "Beta", "quantity": 1, "price": "20.00"},
            ],
        }
    ]

    df = service._rows_to_df(rows, connector_type="shopify")

    assert len(df) == 2
    assert list(df["sku"]) == ["SKU-ALPHA", "SKU-BETA"]
    assert list(df["customer.id"]) == ["cust-1", "cust-1"]
    assert list(df["shipping_address.city"]) == ["Austin", "Austin"]
    assert list(df["total_price"]) == pytest.approx([19.98, 20.0])

    result = ingest_sales_dataframe(
        db=db_session,
        company_id=1,
        df=df,
        source_type="shopify",
        source_name="shopify_source",
    )

    assert result["rows_inserted"] == 2
    assert result["rows_rejected"] == 0


def test_hubspot_payload_flattens_properties_and_ingests_without_manual_mapping(db_session):
    service = ConnectorIngestionService(db_session)
    rows = [
        {
            "id": "deal-1",
            "createdAt": "2026-03-04T12:00:00Z",
            "properties": {
                "dealname": "Platform Expansion",
                "amount": "1200",
                "associatedcompanyid": "acct-9",
                "deal_currency_code": "USD",
                "city": "Boston",
                "country": "US",
                "source": "partner",
                "closedate": "2026-03-30T00:00:00Z",
            },
        }
    ]

    df = service._rows_to_df(rows, connector_type="hubspot")

    assert len(df) == 1
    assert df.loc[0, "dealname"] == "Platform Expansion"
    assert float(df.loc[0, "amount"]) == pytest.approx(1200.0)
    assert float(df.loc[0, "quantity"]) == pytest.approx(1.0)

    result = ingest_sales_dataframe(
        db=db_session,
        company_id=1,
        df=df,
        source_type="hubspot",
        source_name="hubspot_source",
    )

    assert result["rows_inserted"] == 1
    assert result["rows_rejected"] == 0


def test_quickbooks_payload_expands_sales_lines_and_filters_non_sales_rows(db_session):
    service = ConnectorIngestionService(db_session)
    rows = [
        {
            "TxnDate": "2026-03-01",
            "CustomerRef": {"value": "cust-7"},
            "BillAddr": {"City": "Chicago"},
            "SalesTermRef": {"name": "direct"},
            "CurrencyRef": {"value": "USD"},
            "Line": [
                {
                    "DetailType": "SalesItemLineDetail",
                    "Amount": 300.0,
                    "SalesItemLineDetail": {
                        "Qty": 2,
                        "UnitPrice": 150.0,
                        "ItemRef": {"name": "SKU-PRO"},
                    },
                },
                {
                    "DetailType": "DescriptionOnly",
                    "Amount": 0.0,
                    "Description": "Memo only",
                },
                {
                    "DetailType": "SalesItemLineDetail",
                    "Amount": 80.0,
                    "SalesItemLineDetail": {
                        "Qty": 1,
                        "UnitPrice": 80.0,
                        "ItemRef": {"name": "SKU-LITE"},
                    },
                },
            ],
        }
    ]

    df = service._rows_to_df(rows, connector_type="quickbooks")

    assert len(df) == 2
    assert list(df["item_name"]) == ["SKU-PRO", "SKU-LITE"]
    assert list(df["customer_id"]) == ["cust-7", "cust-7"]
    assert list(df["line_amount"]) == pytest.approx([300.0, 80.0])

    result = ingest_sales_dataframe(
        db=db_session,
        company_id=1,
        df=df,
        source_type="quickbooks",
        source_name="quickbooks_source",
    )

    assert result["rows_inserted"] == 2
    assert result["rows_rejected"] == 0


def test_stripe_payload_converts_minor_units_and_ingests_with_default_quantity(db_session):
    service = ConnectorIngestionService(db_session)
    rows = [
        {
            "id": "ch_1",
            "created": 1772313600,
            "amount": 2599,
            "amount_captured": 2599,
            "currency": "usd",
            "customer": "cus_123",
            "description": "Starter Plan",
            "billing_details": {"address": {"city": "Denver"}},
            "payment_method_details": {"type": "card"},
        }
    ]

    df = service._rows_to_df(rows, connector_type="stripe")

    assert len(df) == 1
    assert pd.notna(df.loc[0, "created"])
    assert float(df.loc[0, "amount"]) == pytest.approx(25.99)
    assert float(df.loc[0, "quantity"]) == pytest.approx(1.0)

    result = ingest_sales_dataframe(
        db=db_session,
        company_id=1,
        df=df,
        source_type="stripe",
        source_name="stripe_source",
    )

    assert result["rows_inserted"] == 1
    assert result["rows_rejected"] == 0
