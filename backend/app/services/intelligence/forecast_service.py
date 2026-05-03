from __future__ import annotations

from datetime import date, timedelta
from typing import Dict, List, Sequence, Tuple

import numpy as np
from sqlalchemy.orm import Session

from app.models.fact_daily_revenue import FactDailyRevenue
from app.services.simulation.simulation_calibration_service import SimulationCalibrationService


def _percentile(values: Sequence[float], p: float) -> float:
    if not values:
        return 0.0
    return float(np.quantile(np.asarray(values, dtype=float), p))


def _linear_regression(y: Sequence[float]) -> Tuple[float, float]:
    n = len(y)
    if n <= 1:
        return (float(y[0]) if y else 0.0, 0.0)

    x_mean = (n - 1) / 2.0
    y_mean = sum(float(v) for v in y) / n
    numerator = sum((i - x_mean) * (float(v) - y_mean) for i, v in enumerate(y))
    denominator = sum((i - x_mean) ** 2 for i in range(n))
    slope = numerator / denominator if denominator else 0.0
    intercept = y_mean - (slope * x_mean)
    return intercept, slope


class ForecastService:
    """
    Calibration-aware 3-month forecasting service.
    """

    MODEL_VERSION = "FORECAST_v2_CAL"

    def __init__(self, db: Session):
        self.db = db
        self.calibration_service = SimulationCalibrationService(db)

    def _daily_series(
        self,
        company_id: int,
        history_days: int = 365,
        as_of_date: date | None = None,
    ) -> List[Tuple[date, float]]:
        query = self.db.query(FactDailyRevenue.date, FactDailyRevenue.total_revenue).filter(
            FactDailyRevenue.company_id == company_id
        )
        if as_of_date is not None:
            query = query.filter(FactDailyRevenue.date <= as_of_date)

        rows = query.order_by(FactDailyRevenue.date.desc()).limit(max(30, history_days)).all()
        return [
            (row.date, float(row.total_revenue or 0.0))
            for row in reversed(rows)
            if row.date is not None
        ]

    def _simulate_paths(
        self,
        *,
        calibration,
        latest_value: float,
        future_dates: List[date],
        simulations: int,
        seed: int,
    ) -> np.ndarray:
        return self.calibration_service.simulate_daily_paths(
            calibration=calibration,
            latest_value=latest_value,
            future_dates=future_dates,
            simulations=simulations,
            seed=seed,
        )

    def forecast_3m(
        self,
        company_id: int,
        horizon_days: int = 90,
        simulations: int = 400,
        as_of_date: date | None = None,
    ) -> Dict:
        series = self._daily_series(company_id=company_id, history_days=365, as_of_date=as_of_date)
        if len(series) < 30:
            return {"message": "Insufficient daily history. Need at least 30 daily revenue points."}

        dates = [d for d, _ in series]
        values = [v for _, v in series]
        latest_date = dates[-1]
        latest_value = max(0.0, values[-1])

        intercept, raw_slope = _linear_regression(values[-180:] if len(values) >= 180 else values)
        calibration = self.calibration_service.get_calibration(
            company_id=company_id,
            model_scope="forecast",
            as_of_date=as_of_date,
        )

        future_dates = [latest_date + timedelta(days=i) for i in range(1, horizon_days + 1)]
        paths = self._simulate_paths(
            calibration=calibration,
            latest_value=latest_value,
            future_dates=future_dates,
            simulations=simulations,
            seed=abs(hash((company_id, latest_date.isoformat(), horizon_days, simulations))) % (2**32),
        )

        month_keys = []
        for future_date in future_dates:
            key = (future_date.year, future_date.month)
            if key not in month_keys:
                month_keys.append(key)
            if len(month_keys) >= 3:
                break
        if len(month_keys) < 3 and month_keys:
            month_keys = month_keys + [month_keys[-1]] * (3 - len(month_keys))

        total_sims = paths.sum(axis=1)
        baseline_90d = sum(values[-90:]) if len(values) >= 90 else sum(values)
        downside_probability = float(np.mean(total_sims < baseline_90d)) if total_sims.size else 0.0

        projection = []
        for year, month in month_keys:
            month_mask = np.asarray([d.year == year and d.month == month for d in future_dates], dtype=bool)
            monthly_totals = paths[:, month_mask].sum(axis=1)
            projection.append(
                {
                    "year": int(year),
                    "month": int(month),
                    "expected_revenue": round(float(np.mean(monthly_totals)), 2),
                    "p10_revenue": round(_percentile(monthly_totals.tolist(), 0.10), 2),
                    "p90_revenue": round(_percentile(monthly_totals.tolist(), 0.90), 2),
                }
            )

        expected_total = float(np.mean(total_sims)) if total_sims.size else 0.0
        trend_strength = abs(raw_slope) / max(1.0, latest_value)
        confidence_interval_90 = [
            round(_percentile(total_sims.tolist(), 0.10), 2),
            round(_percentile(total_sims.tolist(), 0.90), 2),
        ]
        confidence_interval_95 = [
            round(_percentile(total_sims.tolist(), 0.05), 2),
            round(_percentile(total_sims.tolist(), 0.95), 2),
        ]

        reliability_score = float(calibration.reliability_score or 0.0)
        widened_interval = confidence_interval_95 if calibration.output_confidence_label == "provisional" else confidence_interval_90
        confidence_gate = dict(calibration.backtest_metrics_json.get("confidence_gate") or {})
        headline_metrics_ready = bool(confidence_gate.get("passed"))
        directional_downside_probability = round(downside_probability, 4) if headline_metrics_ready else None
        backtest_summary = {
            "mae": calibration.backtest_metrics_json.get("mae"),
            "rmse": calibration.backtest_metrics_json.get("rmse"),
            "wmape": calibration.backtest_metrics_json.get("wmape"),
            "coverage_90": calibration.backtest_metrics_json.get("coverage_90"),
            "coverage_95": calibration.backtest_metrics_json.get("coverage_95"),
            "folds": calibration.backtest_metrics_json.get("sample_size"),
            "train_window_days": calibration.backtest_metrics_json.get("train_window_days"),
            "forecast_horizon_days": calibration.backtest_metrics_json.get("forecast_horizon_days"),
            "downside_probability_calibration_error": calibration.backtest_metrics_json.get(
                "downside_probability_calibration_error"
            ),
        }

        return {
            "model_version": self.MODEL_VERSION,
            "company_id": company_id,
            "as_of_date": str(latest_date),
            "projection_horizon_days": horizon_days,
            "projection_3m": projection,
            "expected_total_revenue_3m": round(expected_total, 2),
            "confidence_interval_3m": widened_interval,
            "confidence_interval_90_3m": confidence_interval_90,
            "confidence_interval_95_3m": confidence_interval_95,
            "forecast_mean": round(expected_total, 2),
            "forecast_interval_90": confidence_interval_90,
            "forecast_interval_95": confidence_interval_95,
            "downside_probability_3m": directional_downside_probability,
            "downside_probability": directional_downside_probability,
            "directional_downside_probability_3m": directional_downside_probability,
            "headline_metrics_ready": headline_metrics_ready,
            "headline_status": "auditable" if headline_metrics_ready else "directional_only",
            "decision_use_authorized": headline_metrics_ready,
            "baseline_last_90d_revenue": round(baseline_90d, 2),
            "distribution_family": calibration.distribution_family,
            "reliability_score": round(reliability_score, 4),
            "sample_size": int(calibration.sample_size),
            "coverage_90": calibration.backtest_metrics_json.get("coverage_90"),
            "coverage_95": calibration.backtest_metrics_json.get("coverage_95"),
            "backtest": backtest_summary,
            "confidence_gate": confidence_gate,
            "output_confidence_label": calibration.output_confidence_label,
            "calibration_warning": calibration.calibration_warning,
            "signals": {
                "raw_daily_slope": round(raw_slope, 6),
                "bayesian_shrunk_slope": round(float(calibration.parameter_json.get("trend_slope") or 0.0), 6),
                "level_anchor": round(float(calibration.parameter_json.get("level_anchor") or latest_value), 4),
                "mean_reversion_strength": round(float(calibration.parameter_json.get("mean_reversion_strength") or 0.0), 6),
                "drift_shrink_factor": round(float(calibration.parameter_json.get("drift_shrink_factor") or 0.0), 6),
                "trend_strength_ratio": round(trend_strength, 6),
                "daily_return_volatility": round(float(calibration.parameter_json.get("volatility") or 0.0), 6),
                "seasonality_profile_dow": {
                    str(k): round(float(v), 4)
                    for k, v in (calibration.parameter_json.get("seasonality_factors") or {}).items()
                },
                "regression_intercept": round(intercept, 4),
            },
        }
