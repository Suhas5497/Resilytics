import calendar
import math
import statistics
from datetime import date, timedelta
from typing import List, Dict, Any, Optional, Tuple

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.dim_customer import DimCustomer
from app.models.dim_region import DimRegion
from app.models.dim_time import DimTime
from app.models.fact_sales import FactSales
from app.models.dim_product import DimProduct


class KPIEngine:

    def __init__(self, db: Session):
        self.db = db

    # --------------------------------------------------
    # Utilities
    # --------------------------------------------------
    @staticmethod
    def _f(value):
        return float(value or 0.0)

    @staticmethod
    def _valid_sales_filters():
        # Include all rows with valid non-null core fields.
        # Negative sales_amount = product returns — they correctly reduce net revenue via SUM.
        # Zero quantity = zero-sales days — included for operational volatility accuracy.
        return (
            FactSales.sales_amount.isnot(None),
            FactSales.quantity.isnot(None),
            FactSales.price_per_unit.isnot(None),
            FactSales.price_per_unit >= 0,
        )

    @staticmethod
    def _hhi_from_shares(shares: List[float]) -> float:
        return sum(s * s for s in shares)

    @staticmethod
    def _entropy_from_shares(shares: List[float]) -> float:
        probs = [s / 100.0 for s in shares if s > 0]
        if not probs:
            return 0.0
        return -sum(p * math.log2(p) for p in probs)

    @staticmethod
    def _as_of_filters(as_of_date: Optional[date]) -> tuple:
        if as_of_date is None:
            return ()
        return (DimTime.date <= as_of_date,)

    def _recency_window_filters(
        self, company_id: int, as_of_date: Optional[date] = None
    ) -> tuple:
        """
        Dynamic recency filter for concentration metrics.
        Multi-year blending dilutes recently-grown single-customer dependencies;
        this window ensures we measure CURRENT exposure, not a historical average.
        >= 365 days available → last 12 months
        >= 180 days available → last 6 months
        >= 90  days available → last 3 months
        <  90  days available → all data (empty tuple — no window applied)
        """
        row = (
            self.db.query(
                func.min(DimTime.date).label("min_date"),
                func.max(DimTime.date).label("max_date"),
            )
            .join(FactSales, FactSales.time_id == DimTime.id)
            .filter(
                FactSales.company_id == company_id,
                *self._valid_sales_filters(),
                *self._as_of_filters(as_of_date),
            )
            .first()
        )
        if row is None or row.min_date is None or row.max_date is None:
            return ()
        max_date = row.max_date
        available_days = (row.max_date - row.min_date).days
        if available_days >= 365:
            window_start = max_date - timedelta(days=365)
        elif available_days >= 180:
            window_start = max_date - timedelta(days=180)
        elif available_days >= 90:
            window_start = max_date - timedelta(days=90)
        else:
            return ()
        return (DimTime.date >= window_start,)

    def _customer_hhi_for_window(
        self, company_id: int, start_date: date, end_date: date
    ) -> float:
        """Raw customer HHI (0-10000 scale) for a specific date window."""
        rows = (
            self.db.query(
                FactSales.customer_id,
                func.sum(FactSales.sales_amount).label("revenue"),
            )
            .join(DimTime, FactSales.time_id == DimTime.id)
            .filter(
                FactSales.company_id == company_id,
                FactSales.customer_id.isnot(None),
                *self._valid_sales_filters(),
                DimTime.date >= start_date,
                DimTime.date <= end_date,
            )
            .group_by(FactSales.customer_id)
            .all()
        )
        if not rows:
            return 0.0
        total = sum(self._f(r.revenue) for r in rows) or 1.0
        shares = [self._f(r.revenue) / total for r in rows]
        return sum(s * s for s in shares) * 10000.0

    def _product_hhi_for_window(
        self, company_id: int, start_date: date, end_date: date
    ) -> float:
        """Raw product HHI (0-10000 scale) for a specific date window."""
        rows = (
            self.db.query(
                FactSales.product_id,
                func.sum(FactSales.sales_amount).label("revenue"),
            )
            .join(DimTime, FactSales.time_id == DimTime.id)
            .filter(
                FactSales.company_id == company_id,
                FactSales.product_id.isnot(None),
                *self._valid_sales_filters(),
                DimTime.date >= start_date,
                DimTime.date <= end_date,
            )
            .group_by(FactSales.product_id)
            .all()
        )
        if not rows:
            return 0.0
        total = sum(self._f(r.revenue) for r in rows) or 1.0
        shares = [self._f(r.revenue) / total for r in rows]
        return sum(s * s for s in shares) * 10000.0

    def _best_concentration_window(
        self,
        company_id: int,
        as_of_date: Optional[date] = None,
        metric: str = "customer",
    ) -> Tuple[Optional[date], Optional[date]]:
        """
        Returns the (window_start, window_end) that best reflects CURRENT concentration.

        Compares the trailing 12-month window (W12) against its most recent
        6 months (W6). If the two diverge by >=15% in either direction, W12
        straddles a structural transition (a customer departure deflating
        current exposure, or a newly grown dependency that W12 dilutes) and
        blends two different regimes. In that case the recent 6 months better
        represent the exposure that exists today, so W6 wins.

        This replaces the previous design, which substituted the 12-month
        window ending 6 months ago when it showed a higher HHI — reporting a
        stale pre-departure concentration peak as "current" exposure long
        after the risky customer was gone.

        Handles:
          Stable base:           W6 ~= W12          -> W12 (seasonality-robust)
          Customer departed:     W12 inflated       -> W6 (current, lower HHI)
          Dependency growing:    W12 dilutes it     -> W6 (current, higher HHI)
          No recent sales in W6: W6 HHI is 0        -> W12
          No sales in W12:       both HHIs are 0    -> all-data (None, None)

        metric selects the HHI basis: "customer" (default) or "product", so
        product concentration is windowed on the product mix rather than on
        an unrelated customer-departure heuristic.
        """
        row = (
            self.db.query(func.max(DimTime.date).label("max_date"))
            .join(FactSales, FactSales.time_id == DimTime.id)
            .filter(
                FactSales.company_id == company_id,
                *self._valid_sales_filters(),
                *self._as_of_filters(as_of_date),
            )
            .first()
        )
        if row is None or row.max_date is None:
            return None, None

        max_date = row.max_date

        w12_end = max_date
        w12_start = max_date - timedelta(days=365)
        w6_start = max_date - timedelta(days=180)

        hhi_fn = (
            self._product_hhi_for_window
            if metric == "product"
            else self._customer_hhi_for_window
        )
        hhi12 = hhi_fn(company_id, w12_start, w12_end)
        hhi6 = hhi_fn(company_id, w6_start, w12_end)

        if hhi12 == 0.0:
            return None, None

        if hhi6 > 0.0 and abs(hhi6 - hhi12) > hhi12 * 0.15:
            return w6_start, w12_end
        return w12_start, w12_end

    def _sales_query(self, company_id: int, as_of_date: Optional[date] = None):
        return (
            self.db.query(FactSales)
            .join(DimTime, FactSales.time_id == DimTime.id)
            .filter(
                FactSales.company_id == company_id,
                *self._valid_sales_filters(),
                *self._as_of_filters(as_of_date),
            )
        )

    # --------------------------------------------------
    # Revenue Snapshot
    # --------------------------------------------------
    def revenue_snapshot(self, company_id: int, as_of_date: Optional[date] = None) -> Dict[str, Any]:
        from sqlalchemy import case as _case
        base = self._sales_query(company_id=company_id, as_of_date=as_of_date)
        total_revenue = base.with_entities(func.sum(FactSales.sales_amount)).scalar()
        total_orders = base.with_entities(func.count(FactSales.id)).scalar()
        total_quantity = base.with_entities(func.sum(FactSales.quantity)).scalar()

        # Gross / return breakdown using is_return flag (falls back to sign when column absent).
        gross_revenue_scalar = base.with_entities(
            func.sum(
                _case((FactSales.is_return == False, FactSales.sales_amount), else_=0.0)  # noqa: E712
            )
        ).scalar()
        total_returns_scalar = base.with_entities(
            func.sum(
                _case((FactSales.is_return == True, func.abs(FactSales.sales_amount)), else_=0.0)  # noqa: E712
            )
        ).scalar()

        valid_order_rows = int(total_orders or 0)
        all_order_rows = self.db.query(func.count(FactSales.id)).join(
            DimTime, FactSales.time_id == DimTime.id
        ).filter(
            FactSales.company_id == company_id,
            *self._as_of_filters(as_of_date),
        ).scalar() or 0
        excluded_invalid_rows = max(0, int(all_order_rows) - valid_order_rows)

        net_revenue_f = self._f(total_revenue)
        gross_revenue_f = self._f(gross_revenue_scalar)
        total_returns_f = self._f(total_returns_scalar)
        return_rate = round((total_returns_f / gross_revenue_f * 100), 2) if gross_revenue_f > 0 else 0.0
        total_orders = total_orders or 0
        total_quantity = total_quantity or 0

        avg_order_value = net_revenue_f / total_orders if total_orders else 0
        avg_unit_value = net_revenue_f / total_quantity if total_quantity else 0

        # Top product ranked by net revenue (returns reduce a product's contribution).
        top_product = (
            self.db.query(
                DimProduct.product_name,
                func.sum(FactSales.sales_amount).label("revenue")
            )
            .join(FactSales, FactSales.product_id == DimProduct.id)
            .join(DimTime, FactSales.time_id == DimTime.id)
            .filter(
                FactSales.company_id == company_id,
                *self._valid_sales_filters(),
                *self._as_of_filters(as_of_date),
            )
            .group_by(DimProduct.product_name)
            .order_by(func.sum(FactSales.sales_amount).desc())
            .first()
        )

        # Top city ranked by net revenue.
        top_city = (
            self.db.query(
                DimRegion.region_name,
                func.sum(FactSales.sales_amount).label("revenue")
            )
            .join(FactSales, FactSales.region_id == DimRegion.id)
            .join(DimTime, FactSales.time_id == DimTime.id)
            .filter(
                FactSales.company_id == company_id,
                *self._valid_sales_filters(),
                *self._as_of_filters(as_of_date),
            )
            .group_by(DimRegion.region_name)
            .order_by(func.sum(FactSales.sales_amount).desc())
            .first()
        )

        return {
            "total_revenue": round(net_revenue_f, 2),
            "net_revenue": round(net_revenue_f, 2),
            "gross_revenue": round(gross_revenue_f, 2),
            "total_returns": round(total_returns_f, 2),
            "return_rate_pct": return_rate,
            "total_orders": int(total_orders),
            "total_quantity": int(total_quantity),
            "average_order_value": round(avg_order_value, 2),
            "average_unit_revenue": round(avg_unit_value, 2),
            "top_product": top_product[0] if top_product else None,
            "top_city": top_city[0] if top_city else None,
            "valid_order_rows": valid_order_rows,
            "excluded_invalid_rows": excluded_invalid_rows,
        }

    # --------------------------------------------------
    # Monthly Trend
    # --------------------------------------------------
    def monthly_trend(
        self,
        company_id: int,
        year: Optional[int] = None,
        as_of_date: Optional[date] = None,
    ) -> List[Dict[str, Any]]:

        rows = (
            self.db.query(
                DimTime.year,
                DimTime.month,
                func.sum(FactSales.sales_amount).label("revenue"),
                func.count(FactSales.id).label("orders"),
                func.max(DimTime.date).label("observed_through_date"),
            )
            .join(FactSales, FactSales.time_id == DimTime.id)
            .filter(
                FactSales.company_id == company_id,
                *self._valid_sales_filters(),
                *self._as_of_filters(as_of_date),
            )
            .group_by(DimTime.year, DimTime.month)
            .order_by(DimTime.year, DimTime.month)
            .all()
        )

        if year is not None:
            rows = [r for r in rows if int(r.year) == int(year)]

        trend = []
        prev = None
        trailing = []
        latest_period = None
        if rows:
            last_row = rows[-1]
            latest_period = (int(last_row.year), int(last_row.month))

        for r in rows:
            revenue = self._f(r.revenue)
            orders = r.orders or 0
            observed_through_date = getattr(r, "observed_through_date", None)
            month_days = calendar.monthrange(int(r.year), int(r.month))[1]
            is_latest_period = latest_period == (int(r.year), int(r.month))
            partial_period = bool(
                observed_through_date
                and is_latest_period
                and int(observed_through_date.day) < int(month_days)
            )
            period_days = int(observed_through_date.day) if partial_period and observed_through_date else int(month_days)
            average_daily_revenue = revenue / period_days if period_days > 0 else 0.0

            growth = None
            growth_basis = "monthly_total"
            if prev and prev.get("compare_value") not in (None, 0):
                current_compare_value = revenue
                previous_compare_value = float(prev.get("compare_value") or 0.0)
                if partial_period or bool(prev.get("partial_period")):
                    current_compare_value = average_daily_revenue
                    previous_compare_value = float(prev.get("average_daily_revenue") or 0.0)
                    growth_basis = "daily_run_rate"
                growth = ((current_compare_value - previous_compare_value) / previous_compare_value) * 100

            trailing.append(revenue)
            ma_3 = sum(trailing[-3:]) / min(3, len(trailing))

            trend.append({
                "year": int(r.year),
                "month": int(r.month),
                "revenue": round(revenue, 2),
                "orders": int(orders),
                "growth_rate": round(growth, 2) if growth is not None else None,
                "growth_basis": growth_basis if growth is not None else None,
                "moving_avg_3m": round(ma_3, 2),
                "average_daily_revenue": round(average_daily_revenue, 2),
                "period_days": int(period_days),
                "days_in_month": int(month_days),
                "partial_period": partial_period,
                "observed_through_date": observed_through_date.isoformat() if observed_through_date else None,
            })

            prev = {
                "compare_value": revenue,
                "average_daily_revenue": average_daily_revenue,
                "partial_period": partial_period,
            }

        return trend

    # --------------------------------------------------
    # Product Concentration (Pareto + HHI)
    # --------------------------------------------------
    def top_products(self, company_id: int, limit: int = 5, as_of_date: Optional[date] = None) -> Dict[str, Any]:
        w_start, w_end = self._best_concentration_window(company_id, as_of_date, metric="product")
        if w_start is not None:
            recency_filters: tuple = (DimTime.date >= w_start, DimTime.date <= w_end)
        else:
            recency_filters = ()

        rows = (
            self.db.query(
                DimProduct.product_name,
                func.sum(FactSales.sales_amount).label("revenue"),
                func.sum(FactSales.quantity).label("quantity")
            )
            .join(FactSales, FactSales.product_id == DimProduct.id)
            .join(DimTime, FactSales.time_id == DimTime.id)
            .filter(
                FactSales.company_id == company_id,
                *self._valid_sales_filters(),
                *self._as_of_filters(as_of_date),
                *recency_filters,
            )
            .group_by(DimProduct.product_name)
            .order_by(func.sum(FactSales.sales_amount).desc())
            .all()
        )

        if not rows:
            return {}

        city_count = (
            self.db.query(func.count(func.distinct(FactSales.region_id)))
            .join(DimTime, FactSales.time_id == DimTime.id)
            .filter(
                FactSales.company_id == company_id,
                FactSales.region_id.isnot(None),
                *self._valid_sales_filters(),
                *self._as_of_filters(as_of_date),
                *recency_filters,
            )
            .scalar()
            or 0
        )

        total_revenue = sum(self._f(r.revenue) for r in rows)
        shares = []
        cumulative = 0
        payload = []

        for idx, r in enumerate(rows):
            revenue = self._f(r.revenue)
            share = (revenue / total_revenue) * 100 if total_revenue else 0
            cumulative += share
            shares.append(share)

            if idx < limit:
                payload.append({
                    "product": r.product_name,
                    "revenue": round(revenue, 2),
                    "quantity": int(r.quantity or 0),
                    "revenue_share_percent": round(share, 2),
                    "cumulative_share_percent": round(cumulative, 2),
                })

        return {
            "total_revenue": round(total_revenue, 2),
            "city_count": int(city_count),
            "top_products": payload,
            "concentration_summary": {
                "top_1_product_share_percent": round(shares[0], 2),
                "top_3_product_share_percent": round(sum(shares[:3]), 2),
                "hhi_index": round(self._hhi_from_shares(shares), 2),
                "shannon_entropy": round(self._entropy_from_shares(shares), 4),
            }
        }

    # --------------------------------------------------
    # Geographic Distribution
    # --------------------------------------------------
    def revenue_by_city(self, company_id: int, as_of_date: Optional[date] = None) -> Dict[str, Any]:

        rows = (
            self.db.query(
                DimRegion.region_name,
                func.sum(FactSales.sales_amount).label("revenue")
            )
            .join(FactSales, FactSales.region_id == DimRegion.id)
            .join(DimTime, FactSales.time_id == DimTime.id)
            .filter(
                FactSales.company_id == company_id,
                *self._valid_sales_filters(),
                *self._as_of_filters(as_of_date),
            )
            .group_by(DimRegion.region_name)
            .order_by(func.sum(FactSales.sales_amount).desc())
            .all()
        )

        if not rows:
            return {}

        total_revenue = sum(self._f(r.revenue) for r in rows)
        shares = []
        cumulative = 0
        payload = []

        for r in rows:
            revenue = self._f(r.revenue)
            share = (revenue / total_revenue) * 100 if total_revenue else 0
            cumulative += share
            shares.append(share)

            payload.append({
                "city": r.region_name,
                "revenue": round(revenue, 2),
                "share_percent": round(share, 2),
                "cumulative_share_percent": round(cumulative, 2),
            })

        return {
            "total_revenue": round(total_revenue, 2),
            "cities": payload,
            "geographic_summary": {
                "top_city_share_percent": round(shares[0], 2),
                "geographic_hhi_index": round(self._hhi_from_shares(shares), 2),
            }
        }

    # --------------------------------------------------
    # Customer Concentration
    # --------------------------------------------------
    def customer_concentration(self, company_id: int, limit: int = 5, as_of_date: Optional[date] = None) -> Dict[str, Any]:
        w_start, w_end = self._best_concentration_window(company_id, as_of_date, metric="customer")
        if w_start is not None:
            recency_filters: tuple = (DimTime.date >= w_start, DimTime.date <= w_end)
        else:
            recency_filters = ()
        rows = (
            self.db.query(
                DimCustomer.external_customer_id,
                func.sum(FactSales.sales_amount).label("revenue"),
                func.count(FactSales.id).label("orders"),
            )
            .join(FactSales, FactSales.customer_id == DimCustomer.id)
            .join(DimTime, FactSales.time_id == DimTime.id)
            .filter(
                FactSales.company_id == company_id,
                FactSales.customer_id.isnot(None),
                *self._valid_sales_filters(),
                *self._as_of_filters(as_of_date),
                *recency_filters,
            )
            .group_by(DimCustomer.external_customer_id)
            .order_by(func.sum(FactSales.sales_amount).desc())
            .all()
        )

        if not rows:
            return {}

        total_revenue = sum(self._f(row.revenue) for row in rows)
        shares = []
        cumulative = 0.0
        payload = []

        for index, row in enumerate(rows):
            revenue = self._f(row.revenue)
            share = (revenue / total_revenue) * 100 if total_revenue else 0.0
            cumulative += share
            shares.append(share)
            if index < limit:
                payload.append(
                    {
                        "customer": row.external_customer_id,
                        "revenue": round(revenue, 2),
                        "orders": int(row.orders or 0),
                        "revenue_share_percent": round(share, 2),
                        "cumulative_share_percent": round(cumulative, 2),
                    }
                )

        return {
            "total_revenue": round(total_revenue, 2),
            "top_customers": payload,
            "concentration_summary": {
                "top_customer_share_percent": round(shares[0], 2),
                "top_3_customer_share_percent": round(sum(shares[:3]), 2),
                "customer_hhi_index": round(self._hhi_from_shares(shares), 2),
            },
        }

    # --------------------------------------------------
    # Hourly Distribution
    # --------------------------------------------------
    def hourly_distribution(self, company_id: int, as_of_date: Optional[date] = None) -> Dict[str, Any]:
        rows = (
            self.db.query(
                FactSales.hour_of_day.label("hour"),
                func.sum(FactSales.sales_amount).label("revenue"),
                func.count(FactSales.id).label("orders"),
            )
            .join(DimTime, FactSales.time_id == DimTime.id)
            .filter(
                FactSales.company_id == company_id,
                *self._valid_sales_filters(),
                *self._as_of_filters(as_of_date),
            )
            .group_by(FactSales.hour_of_day)
            .order_by(FactSales.hour_of_day)
            .all()
        )
        if not rows:
            return {}

        ordered_rows = [
            {
                "hour": int(row.hour) if row.hour is not None else None,
                "revenue": self._f(row.revenue),
                "orders": int(row.orders or 0),
            }
            for row in rows
        ]

        revenues = [self._f(r["revenue"]) for r in ordered_rows]
        total_revenue = sum(revenues)
        avg = sum(revenues) / len(revenues)
        std_dev = statistics.stdev(revenues) if len(revenues) > 1 else 0  # sample std (n-1), Basel III
        volatility = std_dev / avg if avg else 0

        payload = []

        for r in ordered_rows:
            revenue = self._f(r["revenue"])
            share = (revenue / total_revenue) * 100 if total_revenue else 0
            hour = int(r["hour"]) if r["hour"] is not None else -1
            payload.append({
                "hour": hour,
                "hour_label": "unknown" if hour == -1 else f"{hour:02d}:00",
                "revenue": round(revenue, 2),
                "orders": int(r["orders"] or 0),
                "share_percent": round(share, 2),
            })

        peak = max(payload, key=lambda x: x["revenue"])
        off_peak = min(payload, key=lambda x: x["revenue"])

        return {
            "peak_hour": peak["hour"],
            "off_peak_hour": off_peak["hour"],
            "hourly_data": payload,
            "timing_insight": {
                "revenue_volatility_index": round(volatility, 4),
                "hourly_std_dev": round(std_dev, 2),
                "avg_hourly_revenue": round(avg, 2),
            }
        }

    # --------------------------------------------------
    # Daily Revenue Series
    # --------------------------------------------------
    def daily_revenue_series(self, company_id: int, as_of_date: Optional[date] = None) -> List[float]:
        """
        Returns daily total revenues as a list of floats ordered by date.
        Used by HierarchicalRiskService to compute daily coefficient of variation
        and parametric VaR — both of which require real observed variance
        independent of whether timestamps carry hour data.
        """
        rows = (
            self.db.query(
                DimTime.date,
                func.sum(FactSales.sales_amount).label("revenue"),
            )
            .join(FactSales, FactSales.time_id == DimTime.id)
            .filter(
                FactSales.company_id == company_id,
                *self._valid_sales_filters(),
                *self._as_of_filters(as_of_date),
            )
            .group_by(DimTime.date)
            .order_by(DimTime.date)
            .all()
        )
        return [self._f(r.revenue) for r in rows]

    # --------------------------------------------------
    # Margin Metrics
    # --------------------------------------------------
    def margin_metrics(self, company_id: int, as_of_date: Optional[date] = None) -> Dict[str, Any]:
        """
        Returns daily margin aggregates. margin_cv (coefficient of variation %)
        is used by HierarchicalRiskService to measure margin stability.
        """
        rows = (
            self.db.query(
                DimTime.date,
                func.sum(FactSales.margin_amount).label("margin"),
            )
            .join(FactSales, FactSales.time_id == DimTime.id)
            .filter(
                FactSales.company_id == company_id,
                FactSales.margin_amount.isnot(None),
                *self._valid_sales_filters(),
                *self._as_of_filters(as_of_date),
            )
            .group_by(DimTime.date)
            .order_by(DimTime.date)
            .all()
        )
        if not rows:
            return {"avg_margin": 0.0, "margin_cv": 0.0, "margin_count": 0}

        margins = [self._f(r.margin) for r in rows]
        avg = sum(margins) / len(margins)
        std = statistics.stdev(margins) if len(margins) > 1 else 0.0  # sample std (n-1)
        cv  = (std / avg * 100) if avg > 0 else 0.0

        return {
            "avg_margin":   round(avg, 2),
            "margin_cv":    round(cv, 2),
            "margin_count": len(margins),
        }

    # --------------------------------------------------
    # Growth Metrics
    # --------------------------------------------------
    def growth_metrics(self, company_id: int, as_of_date: Optional[date] = None) -> Dict[str, Any]:

        trend = self.monthly_trend(company_id=company_id, as_of_date=as_of_date)
        if len(trend) < 2:
            return {}

        growth_rates = [m["growth_rate"] for m in trend if m["growth_rate"] is not None]

        if not growth_rates:
            return {}

        avg_growth = sum(growth_rates) / len(growth_rates)
        growth_std = statistics.stdev(growth_rates) if len(growth_rates) > 1 else 0  # sample std (n-1)
        positive_ratio = (sum(1 for g in growth_rates if g > 0) / len(growth_rates)) * 100
        latest_period_partial = bool(trend[-1].get("partial_period")) if trend else False
        comparison_modes = sorted(
            {
                str(item.get("growth_basis"))
                for item in trend
                if item.get("growth_rate") is not None and item.get("growth_basis")
            }
        )

        return {
            "average_monthly_growth": round(avg_growth, 2),
            "growth_std_dev": round(growth_std, 2),
            "positive_growth_month_ratio_percent": round(positive_ratio, 2),
            "latest_period_partial": latest_period_partial,
            "comparison_modes": comparison_modes,
        }
