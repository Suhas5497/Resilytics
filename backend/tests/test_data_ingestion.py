"""
test_data_ingestion.py — Data quality pipeline tests.

Core principle: warn, never block (except truly empty/unreadable files).
Every test verifies that messy real-world data proceeds to analysis
and the data_quality summary reflects what was fixed or flagged.
"""
from __future__ import annotations

from datetime import date, timedelta
from io import BytesIO

import pandas as pd
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import models  # noqa: F401 — registers all ORM models
from app.database import Base
from app.models.company import Company
from app.models.user import User
from app.services.feature_store.feature_builder import CanonicalFeatureBuilder
from app.services.onboarding.upload_workflow_service import UploadWorkflowError, UploadWorkflowService
from app.services.warehouse.ingestion_service import ingest_sales_dataframe


# ── Fixtures ─────────────────────────────────────────────────────────────────

@pytest.fixture()
def db_session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Session = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    Base.metadata.create_all(bind=engine)
    session = Session()
    session.add(Company(id=1, name="Test Co"))
    session.add(User(
        id=1, email="admin@test.local",
        password_hash="pbkdf2_sha256$120000$x$y",
        company_id=1, role="admin",
    ))
    session.commit()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _ingest(db, rows: list[dict], **kwargs) -> dict:
    """Helper: build a DataFrame and run ingest_sales_dataframe."""
    df = pd.DataFrame(rows)
    return ingest_sales_dataframe(db=db, company_id=1, df=df, **kwargs)


def _csv_bytes(df: pd.DataFrame) -> bytes:
    buf = BytesIO()
    df.to_csv(buf, index=False)
    return buf.getvalue()


def _base_row(overrides: dict | None = None) -> dict:
    row = {
        "date": "2025-06-01",
        "sku_id": "SKU-001",
        "quantity": 10,
        "price_per_unit": 100.0,
        "revenue": 1000.0,
        "region": "Mumbai",
        "customer_id": "C001",
        "channel": "online",
    }
    if overrides:
        row.update(overrides)
    return row


def _enough_rows(base_overrides: dict | None = None, n: int = 35) -> list[dict]:
    """Return enough rows to clear the 30-row threshold."""
    return [_base_row({**(base_overrides or {}), "date": f"2025-{1 + i // 28:02d}-{1 + i % 28:02d}"}) for i in range(n)]


# ── ISSUE 1: Negative revenue → treated as returns ────────────────────────────

def test_negative_revenue_handled_as_returns(db_session):
    rows = _enough_rows()
    # Add 5 return rows
    for i in range(5):
        rows.append(_base_row({"revenue": -200.0, "quantity": 2, "date": f"2025-07-{i + 1:02d}"}))

    result = _ingest(db_session, rows)
    dq = result["data_quality"]

    assert result["rows_modeled"] > 0, "Analysis must proceed with negative revenue rows present"
    assert dq["return_transactions"] == 5
    assert dq["total_returns"] == pytest.approx(1000.0)
    assert dq["net_revenue"] < dq["gross_revenue"]
    assert dq["return_rate_pct"] > 0
    assert dq["analysis_ready"] is True
    assert any("return" in w.lower() for w in dq["warnings"])


# ── ISSUE 2: Zero revenue rows → kept as zero-sales days ─────────────────────

def test_zero_revenue_days_included(db_session):
    rows = _enough_rows()
    for i in range(4):
        rows.append(_base_row({"revenue": 0.0, "quantity": 0, "date": f"2025-08-{i + 1:02d}"}))

    result = _ingest(db_session, rows)
    dq = result["data_quality"]

    assert result["rows_modeled"] > 0
    assert dq["zero_sales_days"] == 4
    # Zero rows must not appear in rejection_summary as "contract_filter"
    contract_rejections = [
        c for c in result["rejection_summary"]["categories"]
        if c["reason"] == "contract_filter"
    ]
    assert contract_rejections == [], "Zero-revenue rows must not be rejected by contract filter"


# ── ISSUE 3: Missing customer_id → WALK_IN ───────────────────────────────────

def test_missing_customer_assigned_walk_in(db_session):
    rows = _enough_rows()
    for i in range(6):
        rows.append(_base_row({"customer_id": None, "date": f"2025-09-{i + 1:02d}"}))

    result = _ingest(db_session, rows)
    assert result["rows_modeled"] > 0, "Missing customer_id must not block ingestion"

    # WALK_IN should exist in DimCustomer
    from app.models.dim_customer import DimCustomer
    walk_in = (
        db_session.query(DimCustomer)
        .filter(DimCustomer.company_id == 1, DimCustomer.external_customer_id == "WALK_IN")
        .first()
    )
    assert walk_in is not None, "WALK_IN customer entity should be created"


# ── ISSUE 4: Missing sku_id → MISC ───────────────────────────────────────────

def test_missing_sku_assigned_misc(db_session):
    rows = _enough_rows()
    for i in range(5):
        rows.append(_base_row({"sku_id": None, "date": f"2025-10-{i + 1:02d}"}))

    result = _ingest(db_session, rows)
    assert result["rows_modeled"] > 0, "Missing sku_id must not block ingestion"

    from app.models.dim_product import DimProduct
    misc = (
        db_session.query(DimProduct)
        .filter(DimProduct.company_id == 1, DimProduct.product_name == "MISC")
        .first()
    )
    assert misc is not None, "MISC product entity should be created"


# ── ISSUE 5: Inconsistent region names → title-cased ─────────────────────────

def test_region_names_normalized(db_session):
    rows = (
        [_base_row({"region": "pune", "date": f"2025-01-{i + 1:02d}"}) for i in range(12)]
        + [_base_row({"region": "PUNE", "date": f"2025-02-{i + 1:02d}"}) for i in range(12)]
        + [_base_row({"region": "Pune ", "date": f"2025-03-{i + 1:02d}"}) for i in range(12)]
    )
    result = _ingest(db_session, rows)
    assert result["rows_modeled"] > 0

    from app.models.dim_region import DimRegion
    regions = (
        db_session.query(DimRegion.region_name)
        .filter(DimRegion.company_id == 1)
        .all()
    )
    region_names = {r.region_name for r in regions}
    assert "Pune" in region_names, "All 'pune'/'PUNE' variants should normalize to 'Pune'"
    assert "pune" not in region_names
    assert "PUNE" not in region_names


# ── ISSUE 6: Inconsistent customer IDs → normalized ──────────────────────────

def test_customer_id_normalized(db_session):
    rows = (
        [_base_row({"customer_id": "C-001", "date": f"2025-01-{i + 1:02d}"}) for i in range(12)]
        + [_base_row({"customer_id": "c001", "date": f"2025-02-{i + 1:02d}"}) for i in range(12)]
        + [_base_row({"customer_id": " C001 ", "date": f"2025-03-{i + 1:02d}"}) for i in range(12)]
    )
    result = _ingest(db_session, rows)
    assert result["rows_modeled"] > 0

    from app.models.dim_customer import DimCustomer
    customers = (
        db_session.query(DimCustomer.external_customer_id)
        .filter(DimCustomer.company_id == 1)
        .all()
    )
    customer_ids = {c.external_customer_id for c in customers}
    # All variants normalize to "C001"
    assert "C001" in customer_ids
    assert "C-001" not in customer_ids
    assert "c001" not in customer_ids


# ── ISSUE 7: Duplicate rows → merged ─────────────────────────────────────────

def test_duplicate_rows_merged(db_session):
    base = _base_row()
    rows = [base] * 10 + _enough_rows({"date": "2025-07-15"})  # 10 exact duplicates + unique rows
    result = _ingest(db_session, rows)
    dq = result["data_quality"]

    assert result["rows_modeled"] > 0
    assert dq["duplicate_rows_merged"] >= 9, "At least 9 of the 10 duplicate rows should be merged"


# ── ISSUE 8: Future dates → excluded, rest proceeds ──────────────────────────

def test_future_dates_excluded(db_session):
    future_date = (date.today() + timedelta(days=365)).isoformat()
    rows = _enough_rows()
    for i in range(3):
        rows.append(_base_row({"date": future_date, "sku_id": f"FUTURE-{i}"}))

    result = _ingest(db_session, rows)
    dq = result["data_quality"]

    assert result["rows_modeled"] > 0, "Historical rows should proceed after future-date exclusion"
    assert dq["future_date_rows"] == 3
    assert any("future" in w.lower() for w in dq["warnings"])


# ── ISSUE 10: Inconsistent date formats → all parsed ─────────────────────────

def test_column_alias_detection(db_session):
    """Revenue column named 'Revenue' (not 'revenue') should be detected."""
    rows = [
        {
            "Date": f"2025-{1 + i // 28:02d}-{1 + i % 28:02d}",
            "Product": f"SKU-{i % 5}",
            "Quantity": 5,
            "Price": 50.0,
            "Revenue": 250.0,
            "Region": "Delhi",
        }
        for i in range(35)
    ]
    result = _ingest(db_session, rows)
    assert result["rows_modeled"] > 0, "'Revenue' column alias must be detected"


def test_sales_column_alias_detected(db_session):
    """Revenue column named 'Sales' (common export format) should be detected."""
    rows = [
        {
            "Order Date": f"2025-{1 + i // 28:02d}-{1 + i % 28:02d}",
            "Product": f"SKU-{i % 5}",
            "Quantity Ordered": 3,
            "Price Each": 100.0,
            "Sales": 300.0,
            "City": "Chennai",
        }
        for i in range(35)
    ]
    result = _ingest(db_session, rows)
    assert result["rows_modeled"] > 0, "'Sales' column alias must be detected"


# ── ISSUE 13: Non-numeric revenue → parsed ───────────────────────────────────

def test_non_numeric_revenue_parsed():
    """₹85,000 / 85K / 2.5L should all parse to floats."""
    builder = CanonicalFeatureBuilder()
    df = pd.DataFrame([
        {"date": "2025-01-01", "sku_id": "A", "quantity": 1, "price_per_unit": 0, "revenue": "₹85,000", "region": "Mumbai"},
        {"date": "2025-01-02", "sku_id": "B", "quantity": 1, "price_per_unit": 0, "revenue": "85K", "region": "Delhi"},
        {"date": "2025-01-03", "sku_id": "C", "quantity": 1, "price_per_unit": 0, "revenue": "2.5L", "region": "Pune"},
        {"date": "2025-01-04", "sku_id": "D", "quantity": 1, "price_per_unit": 0, "revenue": "1Cr", "region": "Bengaluru"},
    ])
    result = builder.build(company_id=99, raw_df=df, source_type="csv", strict=False)
    canon = result.canonical_df
    assert not canon.empty, "Non-numeric revenue rows should parse successfully"
    revenues = canon["revenue_amount"].tolist()
    assert 85_000.0 in revenues or any(r == pytest.approx(85_000.0) for r in revenues), "₹85,000 should parse to 85000.0"
    assert any(r == pytest.approx(85_000.0) for r in revenues), "85K should parse to 85000.0"
    assert any(r == pytest.approx(250_000.0) for r in revenues), "2.5L should parse to 250000.0"
    assert any(r == pytest.approx(10_000_000.0) for r in revenues), "1Cr should parse to 10000000.0"


# ── BLOCK 1: Empty file → blocked ────────────────────────────────────────────

def test_empty_file_blocked(db_session):
    svc = UploadWorkflowService(db_session)
    # b"" raises ValueError before even reaching UploadWorkflowError — both mean "blocked"
    with pytest.raises((UploadWorkflowError, ValueError)):
        svc.preview_upload(company_id=1, filename="empty.csv", raw_bytes=b"")


def test_empty_csv_body_blocked(db_session):
    svc = UploadWorkflowService(db_session)
    with pytest.raises(UploadWorkflowError) as exc_info:
        svc.preview_upload(company_id=1, filename="empty.csv", raw_bytes=b"\n\n\n")
    assert exc_info.value.code == "UPLOAD_EMPTY_FILE"


# ── BLOCK 3: Missing date column → analysis_ready False ──────────────────────

def test_missing_date_column_blocked(db_session):
    """No date column anywhere → ingestion must yield 0 modeled rows."""
    rows = [{"sku_id": f"P{i}", "revenue": 100.0, "quantity": 1, "region": "Delhi"} for i in range(35)]
    result = _ingest(db_session, rows)
    assert result["rows_modeled"] == 0, "No date column → no modelable rows"
    assert result["data_quality"]["analysis_ready"] is False


# ── BLOCK 5: Insufficient rows → analysis_ready False ────────────────────────

def test_insufficient_rows_blocked(db_session):
    rows = [_base_row({"date": f"2025-06-{i + 1:02d}"}) for i in range(10)]
    result = _ingest(db_session, rows)
    dq = result["data_quality"]
    assert dq["analysis_ready"] is False
    assert len(dq["blocking_errors"]) > 0
    assert "30" in dq["blocking_errors"][0]
