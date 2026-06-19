from __future__ import annotations

from collections import defaultdict
from datetime import date
import json
import math
from typing import Dict, List, Tuple

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.dim_time import DimTime
from app.models.fact_daily_revenue import FactDailyRevenue
from app.models.fact_kpi_snapshot import FactKpiSnapshot
from app.models.fact_model_drift import FactModelDrift
from app.models.fact_sales import FactSales
from app.services.kpi_engine import KPIEngine


def _to_hist(values: List[float], bins: int = 10) -> List[float]:
    if not values:
        return [1.0 / bins] * bins
    min_v, max_v = min(values), max(values)
    if min_v == max_v:
        return [1.0 / bins] * bins

    width = (max_v - min_v) / bins
    counts = [0.0] * bins
    for value in values:
        idx = int((value - min_v) / width) if width > 0 else 0
        idx = max(0, min(bins - 1, idx))
        counts[idx] += 1.0

    total = sum(counts) or 1.0
    eps = 1e-9
    normalized = [(c / total) + eps for c in counts]
    norm_sum = sum(normalized)
    return [v / norm_sum for v in normalized]


def _js_divergence(p: List[float], q: List[float]) -> float:
    """
    Jensen-Shannon divergence: symmetric version of KL divergence.
    JSD(p||q) = (KL(p||m) + KL(q||m)) / 2  where m = (p+q)/2.
    Range: [0, ln(2)] ≈ [0, 0.693]. Values near 0 = no drift.
    Uses JSD instead of raw KL because KL(p||q) ≠ KL(q||p) — asymmetric
    detection would flag drift in one direction but not the reverse.
    """
    m = [(pi + qi) / 2.0 for pi, qi in zip(p, q)]
    kl_pm = sum(pi * math.log(pi / mi) for pi, mi in zip(p, m) if pi > 0 and mi > 0)
    kl_qm = sum(qi * math.log(qi / mi) for qi, mi in zip(q, m) if qi > 0 and mi > 0)
    return (kl_pm + kl_qm) / 2.0


class DriftService:
    def __init__(self, db: Session):
        self.db = db
        self.kpi = KPIEngine(db)

    def _latest_daily_rows(
        self,
        company_id: int,
        max_points: int = 60,
        as_of_date: date | None = None,
    ) -> List[Tuple[date, float]]:
        query = self.db.query(FactDailyRevenue.date, FactDailyRevenue.total_revenue).filter(
            FactDailyRevenue.company_id == company_id,
        )
        if as_of_date is not None:
            query = query.filter(FactDailyRevenue.date <= as_of_date)

        rows = (
            query.order_by(FactDailyRevenue.date.desc())
            .limit(max(20, max_points))
            .all()
        )
        return [
            (row.date, float(row.total_revenue or 0.0))
            for row in reversed(rows)
            if row.date is not None
        ]

    def _revenue_windows(self, company_id: int, as_of_date: date | None = None) -> Dict[str, object]:
        """
        Splits the full available revenue history at its midpoint date.
        Comparing the first half (historical baseline) against the second half
        (current state) detects slow structural shifts — customer departures,
        geographic expansion, revenue-mix changes — that a 30-day rolling
        window cannot see because both windows would be in the post-change era.
        """
        date_range = (
            self.db.query(
                func.min(FactDailyRevenue.date).label("min_d"),
                func.max(FactDailyRevenue.date).label("max_d"),
            )
            .filter(FactDailyRevenue.company_id == company_id)
            .first()
        )
        if not date_range or not date_range.min_d or not date_range.max_d:
            return {}

        data_start = date_range.min_d
        data_end   = date_range.max_d
        if as_of_date is not None:
            data_end = min(data_end, as_of_date)

        span = (data_end - data_start).days
        if span < 40:
            return {}

        from datetime import timedelta as _td
        midpoint     = data_start + _td(days=span // 2)
        prev_start   = data_start
        prev_end     = midpoint
        recent_start = midpoint + _td(days=1)
        recent_end   = data_end

        def _fetch(start, end):
            rows = (
                self.db.query(FactDailyRevenue.date, FactDailyRevenue.total_revenue)
                .filter(
                    FactDailyRevenue.company_id == company_id,
                    FactDailyRevenue.date >= start,
                    FactDailyRevenue.date <= end,
                )
                .order_by(FactDailyRevenue.date)
                .all()
            )
            return [float(r.total_revenue or 0.0) for r in rows if r.date is not None]

        prev_values   = _fetch(prev_start, prev_end)
        recent_values = _fetch(recent_start, recent_end)

        if len(prev_values) < 10 or len(recent_values) < 10:
            return {}

        return {
            "previous_values": prev_values,
            "recent_values":   recent_values,
            "previous_start":  prev_start,
            "previous_end":    prev_end,
            "recent_start":    recent_start,
            "recent_end":      recent_end,
        }

    def _hhi_by_window(self, company_id: int, start_date: date, end_date: date) -> float:
        rows = (
            self.db.query(
                FactSales.product_id,
                func.sum(FactSales.sales_amount).label("revenue"),
            )
            .join(DimTime, FactSales.time_id == DimTime.id)
            .filter(
                FactSales.company_id == company_id,
                DimTime.date >= start_date,
                DimTime.date <= end_date,
            )
            .group_by(FactSales.product_id)
            .all()
        )
        if not rows:
            return 0.0

        total = sum(float(r.revenue or 0.0) for r in rows) or 1.0
        shares = [float(r.revenue or 0.0) / total for r in rows]
        return sum(s * s for s in shares) * 10000.0

    def _customer_hhi_by_window(self, company_id: int, start_date: date, end_date: date) -> float:
        """HHI customer revenue concentration within a date window."""
        rows = (
            self.db.query(
                FactSales.customer_id,
                func.sum(FactSales.sales_amount).label("revenue"),
            )
            .join(DimTime, FactSales.time_id == DimTime.id)
            .filter(
                FactSales.company_id == company_id,
                FactSales.customer_id.isnot(None),
                DimTime.date >= start_date,
                DimTime.date <= end_date,
            )
            .group_by(FactSales.customer_id)
            .all()
        )
        if not rows:
            return 0.0
        total = sum(float(r.revenue or 0.0) for r in rows) or 1.0
        shares = [float(r.revenue or 0.0) / total for r in rows]
        return sum(s * s for s in shares) * 10000.0

    def _top_customer_annual_slope(
        self,
        company_id: int,
        as_of_date: date | None = None,
    ) -> tuple:
        """
        Linear regression slope of top-customer revenue share across fiscal years.
        Returns (slope, years_available, current_top_pct).
        Positive slope = concentration creep (top customer growing share YoY).
        Used to detect slow-moving dependency build-up that short windows miss.
        """
        query = (
            self.db.query(
                DimTime.year.label("yr"),
                FactSales.customer_id,
                func.sum(FactSales.sales_amount).label("revenue"),
            )
            .join(DimTime, FactSales.time_id == DimTime.id)
            .filter(
                FactSales.company_id == company_id,
                FactSales.customer_id.isnot(None),
                FactSales.sales_amount.isnot(None),
            )
        )
        if as_of_date is not None:
            query = query.filter(DimTime.date <= as_of_date)
        rows = query.group_by(DimTime.year, FactSales.customer_id).all()

        if not rows:
            return 0.0, 0, 0.0

        year_totals: dict = defaultdict(float)
        year_customer: dict = defaultdict(lambda: defaultdict(float))
        for r in rows:
            yr = r.yr
            cid = r.customer_id
            rev = float(r.revenue or 0.0)
            year_totals[yr] += rev
            year_customer[yr][cid] += rev

        years = sorted(year_totals.keys())

        # Exclude terminal partial year: if the last calendar year's revenue is
        # < 33% of the prior year's, it represents only a few months of data and
        # would distort both the regression slope and the current level reading.
        if len(years) >= 2:
            last_rev = year_totals[years[-1]]
            prev_rev = year_totals[years[-2]]
            if prev_rev > 0 and last_rev / prev_rev < 0.33:
                years = years[:-1]

        years_available = len(years)
        if years_available < 2:
            current_top_pct = 0.0
            if years_available == 1:
                yr = years[0]
                total = year_totals[yr] or 1.0
                current_top_pct = max(year_customer[yr].values()) / total * 100
            return 0.0, years_available, current_top_pct

        annual_top_shares = []
        for yr in years:
            total = year_totals[yr] or 1.0
            top_share = max(year_customer[yr].values()) / total * 100
            annual_top_shares.append(top_share)

        current_top_pct = annual_top_shares[-1]

        n = len(annual_top_shares)
        x_mean = (n - 1) / 2.0
        y_mean = sum(annual_top_shares) / n
        num = sum((i - x_mean) * (v - y_mean) for i, v in enumerate(annual_top_shares))
        den = sum((i - x_mean) ** 2 for i in range(n))
        slope = (num / den) if den > 0 else 0.0

        return slope, years_available, current_top_pct

    def _growth_variance_shift(self, company_id: int, as_of_date: date | None = None) -> float:
        trend = self.kpi.monthly_trend(company_id=company_id, as_of_date=as_of_date)
        growth_rates = [float(x["growth_rate"]) for x in trend if x.get("growth_rate") is not None]
        if len(growth_rates) < 6:
            return 0.0
        split = len(growth_rates) // 2
        prev = growth_rates[:split]
        recent = growth_rates[split:]

        def variance(values: List[float]) -> float:
            if len(values) <= 1:
                return 0.0
            mean = sum(values) / len(values)
            return sum((v - mean) ** 2 for v in values) / (len(values) - 1)  # sample variance (n-1)

        return variance(recent) - variance(prev)

    def _rdi_variance_shift(self, company_id: int, as_of_date: date | None = None) -> float:
        # Restrict to the most recent model_version only — comparing rdi_score
        # values across a formula change (e.g. legacy weighted-component RDI
        # vs. hierarchical RDI) would register as a fake volatility spike
        # rather than a real regime shift in the business.
        latest_version_query = self.db.query(FactKpiSnapshot.model_version).filter(
            FactKpiSnapshot.company_id == company_id,
        )
        if as_of_date is not None:
            latest_version_query = latest_version_query.filter(FactKpiSnapshot.snapshot_date <= as_of_date)
        latest_version_row = (
            latest_version_query.order_by(FactKpiSnapshot.snapshot_date.desc()).first()
        )
        if latest_version_row is None:
            return 0.0
        latest_model_version = latest_version_row[0]

        query = self.db.query(FactKpiSnapshot.rdi_score).filter(
            FactKpiSnapshot.company_id == company_id,
            FactKpiSnapshot.model_version == latest_model_version,
        )
        if as_of_date is not None:
            query = query.filter(FactKpiSnapshot.snapshot_date <= as_of_date)

        rows = (
            query.order_by(FactKpiSnapshot.snapshot_date.desc())
            .limit(60)
            .all()
        )
        values = [float(r.rdi_score or 0.0) for r in reversed(rows)]
        if len(values) < 6:
            return 0.0
        split = len(values) // 2
        prev = values[:split]
        recent = values[split:]

        def variance(v: List[float]) -> float:
            if len(v) <= 1:
                return 0.0
            m = sum(v) / len(v)
            return sum((x - m) ** 2 for x in v) / (len(v) - 1)  # sample variance (n-1)

        return variance(recent) - variance(prev)

    def detect(
        self,
        company_id: int,
        persist: bool = False,
        alert_threshold: float = 45.0,
        as_of_date: date | None = None,
    ) -> Dict:
        windows = self._revenue_windows(company_id, as_of_date=as_of_date)
        if not windows:
            return {"message": "Insufficient daily revenue history for drift detection."}

        prev_revenue = list(windows["previous_values"])
        recent_revenue = list(windows["recent_values"])
        prev_start = windows["previous_start"]
        prev_end = windows["previous_end"]
        rec_start = windows["recent_start"]
        rec_end = windows["recent_end"]

        p = _to_hist(prev_revenue, bins=10)
        q = _to_hist(recent_revenue, bins=10)
        kl = _js_divergence(p, q)

        customer_hhi_prev = self._customer_hhi_by_window(company_id, prev_start, prev_end)
        customer_hhi_recent = self._customer_hhi_by_window(company_id, rec_start, rec_end)
        customer_hhi_shift = customer_hhi_recent - customer_hhi_prev

        annual_slope, years_available, current_top_pct = self._top_customer_annual_slope(
            company_id, as_of_date=as_of_date
        )
        # Slope signal: persistent multi-year concentration creep (positive slope = growing risk)
        slope_signal = min(100.0, max(0.0, annual_slope * 10.0))
        # Level signal: current single-customer dependency above 35% threshold
        level_signal = min(100.0, max(0.0, (current_top_pct - 35.0) * 2.0))

        growth_var_shift = self._growth_variance_shift(company_id, as_of_date=as_of_date)
        rdi_var_shift = self._rdi_variance_shift(company_id, as_of_date=as_of_date)
        drift_date = rec_end

        drift_score = (
            min(100.0, kl * 100.0)
            + min(100.0, abs(customer_hhi_shift) / 12.0)
            + min(100.0, abs(growth_var_shift) * 0.8)
            + min(100.0, abs(rdi_var_shift) * 1.2)
            + slope_signal
            + level_signal
        ) / 6.0

        # Dynamic threshold: tightens as more fiscal years provide richer signal
        if years_available >= 4:
            effective_threshold = 32.0
        elif years_available >= 3:
            effective_threshold = 36.0
        elif years_available >= 2:
            effective_threshold = 40.0
        else:
            effective_threshold = alert_threshold  # caller default (45.0)

        alert_flag = "STRUCTURAL_DRIFT_ALERT" if drift_score >= effective_threshold else "NO_ALERT"
        details = {
            "previous_window": {"start": str(prev_start), "end": str(prev_end)},
            "recent_window": {"start": str(rec_start), "end": str(rec_end)},
            "customer_hhi_previous": round(customer_hhi_prev, 4),
            "customer_hhi_recent": round(customer_hhi_recent, 4),
            "annual_slope": round(annual_slope, 6),
            "years_available": years_available,
            "current_top_customer_pct": round(current_top_pct, 2),
            "distribution_reference": {"bins": 10},
        }

        payload = {
            "company_id": company_id,
            "drift_date": str(drift_date),
            "kl_divergence": round(kl, 6),
            "hhi_shift": round(customer_hhi_shift, 4),
            "growth_variance_shift": round(growth_var_shift, 4),
            "rdi_variance_shift": round(rdi_var_shift, 4),
            "drift_score": round(drift_score, 4),
            "alert_flag": alert_flag,
            "effective_threshold": effective_threshold,
            "customer_concentration_slope": round(annual_slope, 6),
            "details": details,
        }

        if persist:
            existing = (
                self.db.query(FactModelDrift)
                .filter(
                    FactModelDrift.company_id == company_id,
                    FactModelDrift.drift_date == drift_date,
                    FactModelDrift.model_version == "DRIFT_v1",
                )
                .first()
            )
            if existing:
                existing.kl_divergence = float(payload["kl_divergence"])
                existing.hhi_shift = float(payload["hhi_shift"])
                existing.growth_variance_shift = float(payload["growth_variance_shift"])
                existing.rdi_variance_shift = float(payload["rdi_variance_shift"])
                existing.drift_score = float(payload["drift_score"])
                existing.alert_flag = alert_flag
                existing.details_json = json.dumps(details, sort_keys=True)
            else:
                self.db.add(
                    FactModelDrift(
                        company_id=company_id,
                        drift_date=drift_date,
                        kl_divergence=float(payload["kl_divergence"]),
                        hhi_shift=float(payload["hhi_shift"]),
                        growth_variance_shift=float(payload["growth_variance_shift"]),
                        rdi_variance_shift=float(payload["rdi_variance_shift"]),
                        drift_score=float(payload["drift_score"]),
                        alert_flag=alert_flag,
                        details_json=json.dumps(details, sort_keys=True),
                        model_version="DRIFT_v1",
                    )
                )
            self.db.commit()

        return payload
