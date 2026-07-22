"""
Regression tests for KPIEngine._best_concentration_window.

Locks in the fix for the design flaw where a customer departure caused the
engine to substitute the stale pre-departure 12-month window (the old HHI
peak) as "current" exposure. The corrected design compares the trailing
12 months (W12) with its most recent 6 months (W6) and uses W6 whenever the
two diverge by more than 15% — i.e. whenever W12 straddles a structural
transition in either direction.
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import models  # noqa: F401
from app.database import Base
from app.models.company import Company
from app.models.dim_customer import DimCustomer
from app.models.dim_product import DimProduct
from app.models.dim_time import DimTime
from app.models.fact_sales import FactSales
from app.services.kpi_engine import KPIEngine

COMPANY_ID = 1
# Windows are anchored to the most recent SALE date, which is the last
# monthly anchor below (2026-01-15), not a calendar month end.
MAX_DATE = date(2026, 1, 15)
W12_START = MAX_DATE - timedelta(days=365)
W6_START = MAX_DATE - timedelta(days=180)

# Monthly anchor dates. "Old" months fall inside W12 but before W6;
# "recent" months fall inside W6.
OLD_MONTHS = [date(2025, m, 15) for m in (2, 3, 4, 5, 6, 7)]
RECENT_MONTHS = [
    date(2025, 8, 15), date(2025, 9, 15), date(2025, 10, 15),
    date(2025, 11, 15), date(2025, 12, 15), date(2026, 1, 15),
]
SMALL_CUSTOMERS = [f"C_SMALL_{i}" for i in range(10)]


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
    session.add(Company(id=COMPANY_ID, name="Acme"))
    session.commit()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _seed_sales(session, rows):
    """rows: iterable of (sale_date, external_customer_id | None, product_name, amount)."""
    time_ids: dict = {}
    customer_ids: dict = {}
    product_ids: dict = {}
    for seq, (sale_date, customer, product, amount) in enumerate(rows):
        if sale_date not in time_ids:
            dim_time = DimTime(
                date=sale_date,
                year=sale_date.year,
                month=sale_date.month,
                week=sale_date.isocalendar()[1],
                day=sale_date.day,
                day_of_week=sale_date.weekday(),
            )
            session.add(dim_time)
            session.flush()
            time_ids[sale_date] = dim_time.id
        if customer is not None and customer not in customer_ids:
            dim_customer = DimCustomer(company_id=COMPANY_ID, external_customer_id=customer)
            session.add(dim_customer)
            session.flush()
            customer_ids[customer] = dim_customer.id
        if product not in product_ids:
            dim_product = DimProduct(company_id=COMPANY_ID, product_name=product)
            session.add(dim_product)
            session.flush()
            product_ids[product] = dim_product.id
        session.add(
            FactSales(
                company_id=COMPANY_ID,
                product_id=product_ids[product],
                customer_id=customer_ids.get(customer),
                region_id=None,
                time_id=time_ids[sale_date],
                quantity=1,
                price_per_unit=max(amount, 0.01),
                sales_amount=amount,
                hour_of_day=10,
                row_hash=f"row-{seq}",
            )
        )
    session.commit()


def _stable_rows():
    """10 equal customers active across all 12 months — no structural change."""
    rows = []
    for month in OLD_MONTHS + RECENT_MONTHS:
        for customer in SMALL_CUSTOMERS:
            rows.append((month, customer, "P1", 10_000.0))
    return rows


def _departure_rows():
    """Dominant customer C_BIG present only in the older half of W12."""
    rows = _stable_rows()
    for month in OLD_MONTHS:
        rows.append((month, "C_BIG", "P1", 100_000.0))
    return rows


def _growth_rows():
    """Dominant customer C_BIG appears only in the recent 6 months."""
    rows = _stable_rows()
    for month in RECENT_MONTHS:
        rows.append((month, "C_BIG", "P1", 100_000.0))
    return rows


# --------------------------------------------------------------------------
# Window selection
# --------------------------------------------------------------------------

def test_stable_base_uses_full_12_month_window(db_session):
    _seed_sales(db_session, _stable_rows())
    engine = KPIEngine(db_session)

    w_start, w_end = engine._best_concentration_window(COMPANY_ID)

    assert (w_start, w_end) == (W12_START, MAX_DATE)


def test_customer_departure_uses_recent_window_not_stale_peak(db_session):
    """The original flaw: after C_BIG departs, the engine must NOT report the
    old concentration peak as current exposure."""
    _seed_sales(db_session, _departure_rows())
    engine = KPIEngine(db_session)

    w_start, w_end = engine._best_concentration_window(COMPANY_ID)

    assert (w_start, w_end) == (W6_START, MAX_DATE)
    # The selected window must exclude every C_BIG transaction.
    assert all(month < w_start for month in OLD_MONTHS)


def test_growing_dependency_uses_recent_window(db_session):
    """A newly grown single-customer dependency must not be diluted by the
    blended 12-month view."""
    _seed_sales(db_session, _growth_rows())
    engine = KPIEngine(db_session)

    w_start, w_end = engine._best_concentration_window(COMPANY_ID)

    assert (w_start, w_end) == (W6_START, MAX_DATE)


def test_paused_business_windows_anchor_to_last_sale_date(db_session):
    """Windows anchor to the most recent sale, so a business paused for
    months still gets a valid window ending at its last transaction."""
    rows = []
    for month in OLD_MONTHS:
        for customer in SMALL_CUSTOMERS:
            rows.append((month, customer, "P1", 10_000.0))
    _seed_sales(db_session, rows)
    engine = KPIEngine(db_session)

    w_start, w_end = engine._best_concentration_window(COMPANY_ID)

    last_sale = OLD_MONTHS[-1]
    assert (w_start, w_end) == (last_sale - timedelta(days=365), last_sale)


def test_no_data_returns_none(db_session):
    engine = KPIEngine(db_session)

    assert engine._best_concentration_window(COMPANY_ID) == (None, None)


def test_customer_metric_without_customer_ids_falls_back_to_all_data(db_session):
    """Datasets without a customer column must not get a customer-HHI window."""
    rows = [(month, None, "P1", 10_000.0) for month in OLD_MONTHS + RECENT_MONTHS]
    _seed_sales(db_session, rows)
    engine = KPIEngine(db_session)

    assert engine._best_concentration_window(COMPANY_ID, metric="customer") == (None, None)
    # Product metric is independent of customer data and still windows correctly.
    w_start, w_end = engine._best_concentration_window(COMPANY_ID, metric="product")
    assert (w_start, w_end) == (W12_START, MAX_DATE)


def test_product_metric_windows_on_product_mix_shift(db_session):
    """Product concentration must be windowed on the PRODUCT mix, not the
    customer-departure heuristic."""
    rows = []
    # Old months: dominant product P_BIG plus 10 equal small products.
    for month in OLD_MONTHS:
        rows.append((month, "C1", "P_BIG", 100_000.0))
        for i in range(10):
            rows.append((month, "C1", f"P_{i}", 10_000.0))
    # Recent months: P_BIG discontinued, small products continue unchanged.
    for month in RECENT_MONTHS:
        for i in range(10):
            rows.append((month, "C1", f"P_{i}", 10_000.0))
    _seed_sales(db_session, rows)
    engine = KPIEngine(db_session)

    w_start, w_end = engine._best_concentration_window(COMPANY_ID, metric="product")

    assert (w_start, w_end) == (W6_START, MAX_DATE)


# --------------------------------------------------------------------------
# End-to-end KPI behavior
# --------------------------------------------------------------------------

def test_departed_customer_excluded_from_customer_concentration(db_session):
    _seed_sales(db_session, _departure_rows())
    engine = KPIEngine(db_session)

    result = engine.customer_concentration(COMPANY_ID)

    top_ids = [c["customer"] for c in result.get("top_customers", [])]
    assert "C_BIG" not in top_ids


def test_customer_concentration_reflects_current_base_after_departure(db_session):
    """Post-departure HHI must equal the current 10-equal-customer base
    (HHI = 1000 on the 0-10000 scale), not the blended or peak value."""
    _seed_sales(db_session, _departure_rows())
    engine = KPIEngine(db_session)

    hhi_recent = engine._customer_hhi_for_window(COMPANY_ID, W6_START, MAX_DATE)
    hhi_blended = engine._customer_hhi_for_window(COMPANY_ID, W12_START, MAX_DATE)
    assert hhi_recent == pytest.approx(1000.0, rel=0.01)
    assert hhi_blended > hhi_recent * 1.15  # sanity: divergence trigger is real

    w_start, w_end = engine._best_concentration_window(COMPANY_ID)
    selected_hhi = engine._customer_hhi_for_window(COMPANY_ID, w_start, w_end)
    assert selected_hhi == pytest.approx(hhi_recent, rel=0.001)
