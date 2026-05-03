
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
import math
from typing import Any, Dict, List, Sequence

import numpy as np
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.dim_customer import DimCustomer
from app.models.fact_daily_revenue import FactDailyRevenue
from app.models.fact_sales import FactSales
from app.models.fact_simulation_calibration import FactSimulationCalibration
from app.services.kpi_engine import KPIEngine
from app.services.platform.redis_cache_service import RedisCacheService


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return default
    return numeric if math.isfinite(numeric) else default


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, float(value)))


def _quantile(values: np.ndarray, q: float) -> float:
    if values.size == 0:
        return 0.0
    return float(np.quantile(values, q))


def _trimmed_mean(values: np.ndarray, trim_ratio: float = 0.1) -> float:
    if values.size == 0:
        return 0.0
    ordered = np.sort(values)
    trim = int(len(ordered) * trim_ratio)
    if trim <= 0 or (len(ordered) - (2 * trim)) <= 0:
        return float(np.mean(ordered))
    return float(np.mean(ordered[trim:-trim]))


def _median_absolute_deviation(values: np.ndarray) -> float:
    if values.size == 0:
        return 0.0
    median = float(np.median(values))
    return float(np.median(np.abs(values - median)))


def _skewness(values: np.ndarray) -> float:
    if values.size < 3:
        return 0.0
    centered = values - float(np.mean(values))
    std = float(np.std(centered))
    if std <= 1e-12:
        return 0.0
    return float(np.mean((centered / std) ** 3))


def _excess_kurtosis(values: np.ndarray) -> float:
    if values.size < 4:
        return 0.0
    centered = values - float(np.mean(values))
    std = float(np.std(centered))
    if std <= 1e-12:
        return 0.0
    return float(np.mean((centered / std) ** 4) - 3.0)


def _linear_regression(y: Sequence[float]) -> tuple[float, float]:
    n = len(y)
    if n <= 1:
        return (float(y[0]) if y else 0.0, 0.0)

    x_mean = (n - 1) / 2.0
    y_mean = sum(float(value) for value in y) / n
    numerator = sum((idx - x_mean) * (float(value) - y_mean) for idx, value in enumerate(y))
    denominator = sum((idx - x_mean) ** 2 for idx in range(n))
    slope = numerator / denominator if denominator else 0.0
    intercept = y_mean - (slope * x_mean)
    return intercept, slope


def _coerce_json(value: Any) -> Any:
    if isinstance(value, np.generic):
        return value.item()
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, dict):
        return {str(key): _coerce_json(val) for key, val in value.items()}
    if isinstance(value, list):
        return [_coerce_json(item) for item in value]
    if isinstance(value, tuple):
        return [_coerce_json(item) for item in value]
    return value


@dataclass
class CalibrationArtifact:
    company_id: int
    model_scope: str
    model_version: str
    distribution_family: str
    train_start_date: date | None
    train_end_date: date | None
    sample_size: int
    reliability_score: float
    output_confidence_label: str
    status: str
    parameter_json: Dict[str, Any]
    backtest_metrics_json: Dict[str, Any]

    @property
    def mean_return(self) -> float:
        return _safe_float(self.parameter_json.get("mean_return"))

    @property
    def trimmed_mean_return(self) -> float:
        return _safe_float(self.parameter_json.get("trimmed_mean_return"))

    @property
    def volatility(self) -> float:
        return _safe_float(self.parameter_json.get("volatility"), 0.08)

    @property
    def seasonality_factors(self) -> Dict[int, float]:
        raw = self.parameter_json.get("seasonality_factors") or {}
        return {int(key): _safe_float(value, 1.0) for key, value in raw.items()}

    @property
    def calibration_warning(self) -> str | None:
        return self.backtest_metrics_json.get("calibration_warning")

    def to_payload(self) -> Dict[str, Any]:
        return {
            "company_id": self.company_id,
            "model_scope": self.model_scope,
            "model_version": self.model_version,
            "distribution_family": self.distribution_family,
            "train_start_date": self.train_start_date.isoformat() if self.train_start_date else None,
            "train_end_date": self.train_end_date.isoformat() if self.train_end_date else None,
            "sample_size": self.sample_size,
            "reliability_score": round(self.reliability_score, 4),
            "output_confidence_label": self.output_confidence_label,
            "status": self.status,
            "parameter_json": _coerce_json(self.parameter_json),
            "backtest_metrics_json": _coerce_json(self.backtest_metrics_json),
        }

    @classmethod
    def from_payload(cls, payload: Dict[str, Any]) -> "CalibrationArtifact":
        start_date = payload.get("train_start_date")
        end_date = payload.get("train_end_date")
        return cls(
            company_id=int(payload.get("company_id") or 0),
            model_scope=str(payload.get("model_scope") or "forecast"),
            model_version=str(payload.get("model_version") or SimulationCalibrationService.MODEL_VERSION),
            distribution_family=str(payload.get("distribution_family") or "normal"),
            train_start_date=date.fromisoformat(start_date) if start_date else None,
            train_end_date=date.fromisoformat(end_date) if end_date else None,
            sample_size=int(payload.get("sample_size") or 0),
            reliability_score=_safe_float(payload.get("reliability_score")),
            output_confidence_label=str(payload.get("output_confidence_label") or "provisional"),
            status=str(payload.get("status") or "fallback"),
            parameter_json=dict(payload.get("parameter_json") or {}),
            backtest_metrics_json=dict(payload.get("backtest_metrics_json") or {}),
        )

    @classmethod
    def fallback(cls, *, company_id: int, model_scope: str) -> "CalibrationArtifact":
        parameter_json = {
            "mean_return": 0.0,
            "trimmed_mean_return": 0.0,
            "volatility": 0.08,
            "robust_volatility": 0.08,
            "skewness": 0.0,
            "kurtosis": 0.0,
            "downside_tail_probability": 0.18,
            "seasonality_factors": {str(idx): 1.0 for idx in range(7)},
            "distribution_parameters": {
                "normal": {"loc": 0.0, "scale": 0.08},
                "student_t": {"df": 8.0, "loc": 0.0, "scale": 0.069282},
                "lognormal": {"mu": -0.0032, "sigma": 0.08},
            },
            "trend_intercept": 0.0,
            "trend_slope": 0.0,
            "level_anchor": 1.0,
            "mean_reversion_strength": 0.45,
            "drift_shrink_factor": 0.15,
            "return_clip_low": -0.2,
            "return_clip_high": 0.2,
            "auxiliary_sensitivity": {},
        }
        backtest_metrics = {
            "mae": None,
            "rmse": None,
            "wmape": None,
            "coverage_90": 0.0,
            "coverage_95": 0.0,
            "downside_probability_calibration_error": None,
            "sample_size": 0,
            "train_window_days": SimulationCalibrationService.BACKTEST_TRAIN_WINDOW_DAYS,
            "forecast_horizon_days": SimulationCalibrationService.BACKTEST_HORIZON_DAYS,
            "calibration_warning": "Historical data is sparse; conservative fallback priors were used.",
            "confidence_gate": {
                "passed": False,
                "reason": "Backtest gate failed because historical coverage is insufficient.",
                "coverage_ready": False,
                "folds_ready": False,
                "accuracy_ready": False,
            },
            "output_confidence_label": "provisional",
        }
        return cls(
            company_id=company_id,
            model_scope=model_scope,
            model_version=SimulationCalibrationService.MODEL_VERSION,
            distribution_family="normal",
            train_start_date=None,
            train_end_date=None,
            sample_size=0,
            reliability_score=0.2,
            output_confidence_label="provisional",
            status="fallback",
            parameter_json=parameter_json,
            backtest_metrics_json=backtest_metrics,
        )


class SimulationCalibrationService:
    MODEL_VERSION = "SIM_CAL_v1"
    CACHE_TTL_SECONDS = 1800
    FULL_HISTORY_THRESHOLD = 60
    PARTIAL_HISTORY_THRESHOLD = 30
    HEAVY_TAIL_THRESHOLD = 1.5
    BACKTEST_TRAIN_WINDOW_DAYS = 120
    BACKTEST_HORIZON_DAYS = 30
    BACKTEST_MIN_FOLDS = 3
    BACKTEST_MIN_COVERAGE_90 = 0.75
    BACKTEST_MIN_COVERAGE_95 = 0.85
    BACKTEST_SIMULATIONS = 1500

    def __init__(self, db: Session):
        self.db = db
        self.kpi = KPIEngine(db) if db is not None else None

    @staticmethod
    def _normalized_scope(model_scope: str) -> str:
        scope = str(model_scope or "forecast").strip().lower()
        if scope not in {"forecast", "scenario", "shock"}:
            return "forecast"
        return scope

    @classmethod
    def _cache_key(cls, company_id: int, model_scope: str, as_of_date: date | None) -> str:
        anchor = as_of_date.isoformat() if as_of_date else "latest"
        return f"resilytics:simulation-calibration:c{int(company_id)}:{model_scope}:{anchor}"

    @classmethod
    def invalidate_company_cache(cls, company_id: int) -> int:
        return RedisCacheService.delete_prefix(f"resilytics:simulation-calibration:c{int(company_id)}:")

    def get_calibration(
        self,
        company_id: int,
        model_scope: str,
        *,
        as_of_date: date | None = None,
        force_refresh: bool = False,
    ) -> CalibrationArtifact:
        scope = self._normalized_scope(model_scope)
        if self.db is None:
            return CalibrationArtifact.fallback(company_id=company_id, model_scope=scope)
        cache_key = self._cache_key(company_id, scope, as_of_date)

        if not force_refresh:
            cached = RedisCacheService.get_json(cache_key)
            if isinstance(cached, dict):
                return CalibrationArtifact.from_payload(cached)

            persisted = self._latest_persisted(company_id=company_id, model_scope=scope, as_of_date=as_of_date)
            if persisted is not None:
                RedisCacheService.set_json(cache_key, persisted.to_payload(), ttl_seconds=self.CACHE_TTL_SECONDS)
                return persisted

        series = self._daily_series(company_id=company_id, as_of_date=as_of_date)
        artifact = self._estimate_artifact(company_id=company_id, model_scope=scope, series=series)
        self._persist(artifact)
        RedisCacheService.set_json(cache_key, artifact.to_payload(), ttl_seconds=self.CACHE_TTL_SECONDS)
        return artifact

    def _latest_persisted(
        self,
        *,
        company_id: int,
        model_scope: str,
        as_of_date: date | None,
    ) -> CalibrationArtifact | None:
        query = self.db.query(FactSimulationCalibration).filter(
            FactSimulationCalibration.company_id == company_id,
            FactSimulationCalibration.model_scope == model_scope,
            FactSimulationCalibration.model_version == self.MODEL_VERSION,
        )
        if as_of_date is not None:
            query = query.filter(
                func.coalesce(FactSimulationCalibration.train_end_date, as_of_date) <= as_of_date
            )
        row = (
            query.order_by(
                FactSimulationCalibration.train_end_date.desc().nullslast(),
                FactSimulationCalibration.created_at.desc(),
            )
            .first()
        )
        if row is None:
            return None
        return self._artifact_from_row(row)

    @staticmethod
    def _artifact_from_row(row: FactSimulationCalibration) -> CalibrationArtifact:
        return CalibrationArtifact(
            company_id=int(row.company_id),
            model_scope=str(row.model_scope),
            model_version=str(row.model_version),
            distribution_family=str(row.distribution_family),
            train_start_date=row.train_start_date,
            train_end_date=row.train_end_date,
            sample_size=int(row.sample_size or 0),
            reliability_score=_safe_float(row.reliability_score),
            output_confidence_label=str((row.backtest_metrics_json or {}).get("output_confidence_label") or "provisional"),
            status=str(row.status or "fallback"),
            parameter_json=dict(row.parameter_json or {}),
            backtest_metrics_json=dict(row.backtest_metrics_json or {}),
        )

    def _persist(self, artifact: CalibrationArtifact) -> None:
        row = FactSimulationCalibration(
            company_id=artifact.company_id,
            model_scope=artifact.model_scope,
            model_version=artifact.model_version,
            distribution_family=artifact.distribution_family,
            train_start_date=artifact.train_start_date,
            train_end_date=artifact.train_end_date,
            sample_size=artifact.sample_size,
            parameter_json=_coerce_json(artifact.parameter_json),
            backtest_metrics_json=_coerce_json(artifact.backtest_metrics_json),
            reliability_score=artifact.reliability_score,
            status=artifact.status,
            updated_at=datetime.now(timezone.utc),
        )
        self.db.add(row)
        self.db.commit()

    def _daily_series(self, *, company_id: int, as_of_date: date | None) -> List[tuple[date, float]]:
        query = self.db.query(FactDailyRevenue.date, FactDailyRevenue.total_revenue).filter(
            FactDailyRevenue.company_id == company_id
        )
        if as_of_date is not None:
            query = query.filter(FactDailyRevenue.date <= as_of_date)
        rows = query.order_by(FactDailyRevenue.date.asc()).all()
        return [
            (row.date, _safe_float(row.total_revenue))
            for row in rows
            if row.date is not None and _safe_float(row.total_revenue) >= 0.0
        ]

    def _estimate_artifact(
        self,
        *,
        company_id: int,
        model_scope: str,
        series: List[tuple[date, float]],
    ) -> CalibrationArtifact:
        if len(series) < self.PARTIAL_HISTORY_THRESHOLD:
            return CalibrationArtifact.fallback(company_id=company_id, model_scope=model_scope)

        dates = [row[0] for row in series]
        values = np.asarray([max(0.0, row[1]) for row in series], dtype=float)
        returns = self._return_series(values)
        if returns.size == 0:
            return CalibrationArtifact.fallback(company_id=company_id, model_scope=model_scope)

        sample_size = int(values.size)
        trimmed_mean = _trimmed_mean(returns)
        mean_return = float(np.mean(returns))
        volatility = max(0.01, min(0.45, float(np.std(returns))))
        robust_vol = max(0.01, min(0.45, 1.4826 * _median_absolute_deviation(returns)))
        skewness = _skewness(returns)
        kurtosis = _excess_kurtosis(returns)
        downside_tail = float(np.mean(returns < -0.05)) if returns.size else 0.0
        seasonal = self._seasonality_profile(series)
        intercept, slope = _linear_regression(values[-min(len(values), 180):].tolist())
        level_anchor = float(np.mean(values[-min(len(values), 14):])) if values.size else 1.0
        slope_cap = max(1.0, level_anchor * 0.01)
        shrunk_slope = _clamp(slope, -slope_cap, slope_cap)
        drift_shrink_factor = _clamp(0.12 + min(sample_size, 180) / 900.0, 0.12, 0.32)
        mean_reversion_strength = _clamp(0.32 + robust_vol * 0.8, 0.32, 0.65)
        return_clip_low = float(np.clip(np.quantile(returns, 0.05) if returns.size else -0.2, -0.35, -0.02))
        return_clip_high = float(np.clip(np.quantile(returns, 0.95) if returns.size else 0.2, 0.02, 0.35))
        distribution_family = self._select_distribution_family(
            model_scope=model_scope,
            kurtosis=kurtosis,
            strictly_positive=True,
        )
        auxiliary = self._auxiliary_sensitivity(company_id=company_id, returns=returns)
        parameters = self._build_parameters(
            distribution_family=distribution_family,
            mean_return=mean_return,
            trimmed_mean_return=trimmed_mean,
            volatility=volatility,
            robust_volatility=robust_vol,
            skewness=skewness,
            kurtosis=kurtosis,
            downside_tail_probability=downside_tail,
            seasonality=seasonal,
            intercept=intercept,
            slope=shrunk_slope,
            level_anchor=level_anchor,
            mean_reversion_strength=mean_reversion_strength,
            drift_shrink_factor=drift_shrink_factor,
            return_clip_low=return_clip_low,
            return_clip_high=return_clip_high,
            auxiliary=auxiliary,
            values=values,
        )
        backtest = self._rolling_backtest(series=series, distribution_family=distribution_family)
        reliability = self._reliability_score(
            sample_size=sample_size,
            wmape=_safe_float(backtest.get("wmape"), 1.0),
            coverage_90=_safe_float(backtest.get("coverage_90"), 0.0),
            coverage_95=_safe_float(backtest.get("coverage_95"), 0.0),
            fallback_used=False,
            robust_volatility=robust_vol,
            volatility=volatility,
        )
        status = "calibrated" if sample_size >= self.FULL_HISTORY_THRESHOLD else "partial"
        confidence_label = self._confidence_label(reliability, sample_size=sample_size)
        confidence_gate = self._confidence_gate(backtest=backtest, sample_size=sample_size, reliability_score=reliability)
        if not confidence_gate["passed"]:
            confidence_label = "provisional"
            backtest["calibration_warning"] = (
                str(backtest.get("calibration_warning") or "").strip()
                or str(confidence_gate.get("reason") or "Calibration gate failed.")
            )
        if sample_size < self.FULL_HISTORY_THRESHOLD:
            backtest["calibration_warning"] = "Calibration uses partial history and should be treated as directional."

        backtest["confidence_gate"] = confidence_gate
        backtest["output_confidence_label"] = confidence_label

        return CalibrationArtifact(
            company_id=company_id,
            model_scope=model_scope,
            model_version=self.MODEL_VERSION,
            distribution_family=distribution_family,
            train_start_date=dates[0],
            train_end_date=dates[-1],
            sample_size=sample_size,
            reliability_score=reliability,
            output_confidence_label=confidence_label,
            status=status,
            parameter_json=parameters,
            backtest_metrics_json=backtest,
        )

    @staticmethod
    def _return_series(values: np.ndarray) -> np.ndarray:
        if values.size < 2:
            return np.asarray([], dtype=float)
        prev = values[:-1]
        curr = values[1:]
        mask = prev > 0
        if not np.any(mask):
            return np.asarray([], dtype=float)
        returns = (curr[mask] - prev[mask]) / prev[mask]
        return returns[np.isfinite(returns)]

    @staticmethod
    def _seasonality_profile(series: List[tuple[date, float]]) -> Dict[str, float]:
        if not series:
            return {str(idx): 1.0 for idx in range(7)}
        values = np.asarray([max(0.0, row[1]) for row in series], dtype=float)
        global_avg = float(np.mean(values)) if values.size else 0.0
        if global_avg <= 0.0:
            return {str(idx): 1.0 for idx in range(7)}
        buckets: Dict[int, List[float]] = {idx: [] for idx in range(7)}
        for row_date, revenue in series:
            buckets[row_date.weekday()].append(float(revenue))
        return {
            str(idx): round(_clamp((sum(bucket) / len(bucket)) / global_avg if bucket else 1.0, 0.6, 1.4), 6)
            for idx, bucket in buckets.items()
        }

    def _auxiliary_sensitivity(self, *, company_id: int, returns: np.ndarray) -> Dict[str, float]:
        sensitivity: Dict[str, float] = {}
        try:
            top_products = self.kpi.top_products(company_id=company_id, limit=3) if self.kpi is not None else {}
            top_products = top_products or {}
            concentration = top_products.get("concentration_summary") or {}
            top_3_share = _safe_float(concentration.get("top_3_product_share_percent"))
            if top_3_share <= 0.0:
                top_3_share = sum(
                    _safe_float(row.get("revenue_share_percent"))
                    for row in (top_products.get("top_products") or [])[:3]
                )
            sensitivity["product_concentration_share"] = round(top_3_share / 100.0, 6)
        except Exception:
            sensitivity["product_concentration_share"] = 0.0

        try:
            customer_rows = (
                self.db.query(func.sum(FactSales.sales_amount).label("revenue"))
                .join(DimCustomer, FactSales.customer_id == DimCustomer.id, isouter=True)
                .filter(FactSales.company_id == company_id)
                .group_by(FactSales.customer_id)
                .order_by(func.sum(FactSales.sales_amount).desc())
                .limit(3)
                .all()
            )
            total_customer_revenue = sum(_safe_float(row.revenue) for row in customer_rows)
            top_customer_share = (_safe_float(customer_rows[0].revenue) / total_customer_revenue) if total_customer_revenue and customer_rows else 0.0
            sensitivity["customer_concentration_share"] = round(_clamp(top_customer_share, 0.0, 1.0), 6)
        except Exception:
            sensitivity["customer_concentration_share"] = 0.0

        volatility = max(0.01, float(np.std(returns))) if returns.size else 0.08
        sensitivity["churn_volatility"] = round(_clamp(volatility * (1.0 + sensitivity["customer_concentration_share"]), 0.01, 0.5), 6)
        sensitivity["product_demand_volatility"] = round(_clamp(volatility * (1.0 + sensitivity["product_concentration_share"]), 0.01, 0.5), 6)
        return sensitivity

    def _build_parameters(
        self,
        *,
        distribution_family: str,
        mean_return: float,
        trimmed_mean_return: float,
        volatility: float,
        robust_volatility: float,
        skewness: float,
        kurtosis: float,
        downside_tail_probability: float,
        seasonality: Dict[str, float],
        intercept: float,
        slope: float,
        level_anchor: float,
        mean_reversion_strength: float,
        drift_shrink_factor: float,
        return_clip_low: float,
        return_clip_high: float,
        auxiliary: Dict[str, float],
        values: np.ndarray,
    ) -> Dict[str, Any]:
        loc = float(trimmed_mean_return * drift_shrink_factor)
        scale = max(0.01, float(robust_volatility or volatility))
        log_returns = np.diff(np.log(np.clip(values, 1.0, None)))
        log_mu = float(np.mean(log_returns) * drift_shrink_factor) if log_returns.size else 0.0
        log_sigma = max(0.01, float(np.std(log_returns))) if log_returns.size else 0.08
        df = float(_clamp(10.0 - max(0.0, kurtosis), 4.0, 12.0))

        return {
            "mean_return": round(mean_return, 8),
            "trimmed_mean_return": round(trimmed_mean_return, 8),
            "volatility": round(volatility, 8),
            "robust_volatility": round(robust_volatility, 8),
            "skewness": round(skewness, 8),
            "kurtosis": round(kurtosis, 8),
            "downside_tail_probability": round(downside_tail_probability, 8),
            "seasonality_factors": seasonality,
            "trend_intercept": round(intercept, 8),
            "trend_slope": round(slope, 8),
            "level_anchor": round(level_anchor, 8),
            "mean_reversion_strength": round(mean_reversion_strength, 8),
            "drift_shrink_factor": round(drift_shrink_factor, 8),
            "return_clip_low": round(return_clip_low, 8),
            "return_clip_high": round(return_clip_high, 8),
            "heavy_tail_threshold": self.HEAVY_TAIL_THRESHOLD,
            "distribution_parameters": {
                "normal": {"loc": round(loc, 8), "scale": round(scale, 8)},
                "student_t": {"df": round(df, 8), "loc": round(loc, 8), "scale": round(scale, 8)},
                "lognormal": {"mu": round(log_mu, 8), "sigma": round(log_sigma, 8)},
            },
            "selected_distribution": distribution_family,
            "auxiliary_sensitivity": auxiliary,
        }

    def _select_distribution_family(self, *, model_scope: str, kurtosis: float, strictly_positive: bool) -> str:
        if kurtosis > self.HEAVY_TAIL_THRESHOLD:
            return "student_t"
        if strictly_positive and model_scope == "forecast":
            return "lognormal"
        return "normal"

    def _rolling_backtest(self, *, series: List[tuple[date, float]], distribution_family: str) -> Dict[str, Any]:
        if len(series) < (self.BACKTEST_TRAIN_WINDOW_DAYS + self.BACKTEST_HORIZON_DAYS + self.BACKTEST_MIN_FOLDS):
            return {
                "mae": None,
                "rmse": None,
                "wmape": None,
                "coverage_90": 0.0,
                "coverage_95": 0.0,
                "downside_probability_calibration_error": None,
                "sample_size": 0,
                "train_window_days": self.BACKTEST_TRAIN_WINDOW_DAYS,
                "forecast_horizon_days": self.BACKTEST_HORIZON_DAYS,
            }

        values = np.asarray([max(0.0, row[1]) for row in series], dtype=float)
        abs_errors: List[float] = []
        sq_errors: List[float] = []
        actual_totals: List[float] = []
        coverage_90_hits = 0
        coverage_95_hits = 0
        prob_errors: List[float] = []
        folds = 0

        max_start = len(values) - self.BACKTEST_HORIZON_DAYS
        for train_end in range(self.BACKTEST_TRAIN_WINDOW_DAYS, max_start + 1, self.BACKTEST_HORIZON_DAYS):
            train = values[train_end - self.BACKTEST_TRAIN_WINDOW_DAYS:train_end]
            actual = float(np.sum(values[train_end:train_end + self.BACKTEST_HORIZON_DAYS]))
            if train.size < self.PARTIAL_HISTORY_THRESHOLD:
                continue
            params = self._estimate_backtest_parameters(train, distribution_family=distribution_family)
            distribution = self._simulate_total_distribution(
                baseline=float(train[-1]),
                horizon_days=self.BACKTEST_HORIZON_DAYS,
                distribution_family=distribution_family,
                parameters=params,
                seasonality={str(idx): 1.0 for idx in range(7)},
                seed=train_end,
                simulations=self.BACKTEST_SIMULATIONS,
            )
            mean_value = _safe_float(distribution.get("expected_value"))
            abs_errors.append(abs(mean_value - actual))
            sq_errors.append((mean_value - actual) ** 2)
            actual_totals.append(actual)
            p05 = _safe_float(distribution.get("p05"))
            p95 = _safe_float(distribution.get("p95"))
            p10 = _safe_float(distribution.get("p10"))
            p90 = _safe_float(distribution.get("p90"))
            if p10 <= actual <= p90:
                coverage_90_hits += 1
            if p05 <= actual <= p95:
                coverage_95_hits += 1
            predicted_downside = _safe_float(distribution.get("downside_probability"))
            baseline_total = float(train[-self.BACKTEST_HORIZON_DAYS:].sum()) if train.size >= self.BACKTEST_HORIZON_DAYS else float(train.sum())
            actual_downside = 1.0 if actual < baseline_total else 0.0
            prob_errors.append(abs(predicted_downside - actual_downside))
            folds += 1

        if folds < self.BACKTEST_MIN_FOLDS:
            return {
                "mae": None,
                "rmse": None,
                "wmape": None,
                "coverage_90": 0.0,
                "coverage_95": 0.0,
                "downside_probability_calibration_error": None,
                "sample_size": folds,
                "train_window_days": self.BACKTEST_TRAIN_WINDOW_DAYS,
                "forecast_horizon_days": self.BACKTEST_HORIZON_DAYS,
            }

        return {
            "mae": round(float(np.mean(abs_errors)), 6),
            "rmse": round(float(np.sqrt(np.mean(sq_errors))), 6),
            "wmape": round(float(np.sum(abs_errors) / max(np.sum(np.abs(actual_totals)), 1.0)), 6),
            "coverage_90": round(coverage_90_hits / folds, 6),
            "coverage_95": round(coverage_95_hits / folds, 6),
            "downside_probability_calibration_error": round(float(np.mean(prob_errors)), 6),
            "sample_size": folds,
            "train_window_days": self.BACKTEST_TRAIN_WINDOW_DAYS,
            "forecast_horizon_days": self.BACKTEST_HORIZON_DAYS,
        }

    def _estimate_backtest_parameters(self, values: np.ndarray, *, distribution_family: str) -> Dict[str, Any]:
        returns = self._return_series(values)
        mean_return = float(np.mean(returns)) if returns.size else 0.0
        trimmed_mean = _trimmed_mean(returns) if returns.size else 0.0
        volatility = max(0.01, float(np.std(returns))) if returns.size else 0.08
        robust_vol = max(0.01, 1.4826 * _median_absolute_deviation(returns)) if returns.size else 0.08
        intercept, slope = _linear_regression(values[-min(len(values), 180):].tolist())
        level_anchor = float(np.mean(values[-min(len(values), 14):])) if values.size else 1.0
        slope_cap = max(1.0, level_anchor * 0.01)
        shrunk_slope = _clamp(slope, -slope_cap, slope_cap)
        drift_shrink_factor = _clamp(0.12 + min(len(values), 180) / 900.0, 0.12, 0.32)
        mean_reversion_strength = _clamp(0.32 + robust_vol * 0.8, 0.32, 0.65)
        return_clip_low = float(np.clip(np.quantile(returns, 0.05) if returns.size else -0.2, -0.35, -0.02))
        return_clip_high = float(np.clip(np.quantile(returns, 0.95) if returns.size else 0.2, 0.02, 0.35))
        log_returns = np.diff(np.log(np.clip(values, 1.0, None)))
        return {
            "mean_return": mean_return,
            "trimmed_mean_return": trimmed_mean,
            "volatility": volatility,
            "robust_volatility": robust_vol,
            "distribution_parameters": {
                "normal": {"loc": trimmed_mean * drift_shrink_factor, "scale": robust_vol},
                "student_t": {"df": 8.0, "loc": trimmed_mean * drift_shrink_factor, "scale": robust_vol},
                "lognormal": {
                    "mu": (float(np.mean(log_returns)) * drift_shrink_factor) if log_returns.size else 0.0,
                    "sigma": max(0.01, float(np.std(log_returns))) if log_returns.size else 0.08,
                },
            },
            "trend_intercept": intercept,
            "trend_slope": shrunk_slope,
            "level_anchor": level_anchor,
            "mean_reversion_strength": mean_reversion_strength,
            "drift_shrink_factor": drift_shrink_factor,
            "return_clip_low": return_clip_low,
            "return_clip_high": return_clip_high,
            "selected_distribution": distribution_family,
        }

    @staticmethod
    def _draw_return_matrix(
        *,
        distribution_family: str,
        parameters: Dict[str, Any],
        horizon_days: int,
        count: int,
        seed: int,
    ) -> np.ndarray:
        rng = np.random.default_rng(int(seed))
        scale = max(0.01, _safe_float(parameters.get("robust_volatility"), _safe_float(parameters.get("volatility"), 0.08)))
        distribution_parameters = dict(parameters.get("distribution_parameters") or {})
        if distribution_family == "student_t":
            config = distribution_parameters.get("student_t") or {}
            draws = rng.standard_t(df=max(2.5, _safe_float(config.get("df"), 8.0)), size=(count, horizon_days))
            returns = _safe_float(config.get("loc"), _safe_float(parameters.get("trimmed_mean_return"))) + draws * max(
                0.005,
                _safe_float(config.get("scale"), scale),
            )
        elif distribution_family == "lognormal":
            config = distribution_parameters.get("lognormal") or {}
            log_returns = rng.normal(
                loc=_safe_float(config.get("mu"), 0.0),
                scale=max(0.005, _safe_float(config.get("sigma"), scale)),
                size=(count, horizon_days),
            )
            returns = np.exp(log_returns) - 1.0
        else:
            config = distribution_parameters.get("normal") or {}
            returns = rng.normal(
                loc=_safe_float(config.get("loc"), _safe_float(parameters.get("trimmed_mean_return"))),
                scale=max(0.005, _safe_float(config.get("scale"), scale)),
                size=(count, horizon_days),
            )
        return np.asarray(returns, dtype=float)

    @staticmethod
    def _simulate_path_matrix(
        *,
        baseline: float,
        horizon_days: int,
        parameters: Dict[str, Any],
        seasonality_vector: np.ndarray,
        returns: np.ndarray,
    ) -> np.ndarray:
        count = int(returns.shape[0]) if returns.ndim == 2 else 0
        if count <= 0 or horizon_days <= 0:
            return np.zeros((0, max(0, horizon_days)), dtype=float)

        mean_reversion = _clamp(_safe_float(parameters.get("mean_reversion_strength"), 0.45), 0.1, 0.9)
        drift_shrink = _clamp(_safe_float(parameters.get("drift_shrink_factor"), 0.18), 0.05, 0.4)
        drift = _safe_float(parameters.get("trimmed_mean_return")) * drift_shrink
        trend_slope = _safe_float(parameters.get("trend_slope"), 0.0)
        level_anchor = max(1.0, _safe_float(parameters.get("level_anchor"), baseline))
        clip_low = _safe_float(parameters.get("return_clip_low"), -0.2)
        clip_high = _safe_float(parameters.get("return_clip_high"), 0.2)
        clipped_returns = np.clip(np.asarray(returns, dtype=float), clip_low, clip_high)

        paths = np.zeros((count, horizon_days), dtype=float)
        previous = np.full(count, max(1.0, float(baseline)), dtype=float)
        for day_idx in range(horizon_days):
            target_level = max(1.0, level_anchor + (trend_slope * float(day_idx + 1))) * float(seasonality_vector[day_idx])
            drifted_previous = np.maximum(0.0, previous * (1.0 + drift))
            blended_base = ((1.0 - mean_reversion) * drifted_previous) + (mean_reversion * target_level)
            next_values = np.maximum(0.0, blended_base * (1.0 + clipped_returns[:, day_idx]))
            paths[:, day_idx] = next_values
            previous = next_values
        return paths

    def simulate_daily_paths(
        self,
        *,
        calibration: CalibrationArtifact,
        latest_value: float,
        future_dates: Sequence[date],
        simulations: int,
        seed: int,
    ) -> np.ndarray:
        horizon_days = len(future_dates)
        count = max(200, int(simulations))
        parameters = dict(calibration.parameter_json or {})
        family = str(calibration.distribution_family or "normal")
        seasonality = {
            int(key): _safe_float(value, 1.0)
            for key, value in (parameters.get("seasonality_factors") or {}).items()
        }
        seasonality_vector = np.asarray(
            [max(0.5, min(1.5, seasonality.get(future_date.weekday(), 1.0))) for future_date in future_dates],
            dtype=float,
        )
        returns = self._draw_return_matrix(
            distribution_family=family,
            parameters=parameters,
            horizon_days=horizon_days,
            count=count,
            seed=seed,
        )
        return self._simulate_path_matrix(
            baseline=max(1.0, latest_value),
            horizon_days=horizon_days,
            parameters=parameters,
            seasonality_vector=seasonality_vector,
            returns=returns,
        )

    def _simulate_total_distribution(
        self,
        *,
        baseline: float,
        horizon_days: int,
        distribution_family: str,
        parameters: Dict[str, Any],
        seasonality: Dict[str, float],
        seed: int,
        simulations: int,
    ) -> Dict[str, Any]:
        count = max(200, int(simulations))
        returns = self._draw_return_matrix(
            distribution_family=distribution_family,
            parameters=parameters,
            horizon_days=horizon_days,
            count=count,
            seed=seed,
        )
        seasonality_vector = np.asarray(
            [max(0.5, _safe_float(seasonality.get(str(idx % 7)), 1.0)) for idx in range(horizon_days)],
            dtype=float,
        )
        simulated = self._simulate_path_matrix(
            baseline=max(1.0, baseline),
            horizon_days=horizon_days,
            parameters=parameters,
            seasonality_vector=seasonality_vector,
            returns=returns,
        )
        totals = simulated.sum(axis=1)
        level_anchor = max(1.0, _safe_float(parameters.get("level_anchor"), baseline))
        trend = np.maximum(1.0, level_anchor + (_safe_float(parameters.get("trend_slope")) * np.arange(1, horizon_days + 1)))
        baseline_total = float(np.sum(trend * seasonality_vector))
        return {
            "expected_value": round(float(np.mean(totals)), 6),
            "median": round(float(np.median(totals)), 6),
            "std_dev": round(float(np.std(totals)), 6),
            "p05": round(_quantile(totals, 0.05), 6),
            "p10": round(_quantile(totals, 0.10), 6),
            "p50": round(_quantile(totals, 0.50), 6),
            "p90": round(_quantile(totals, 0.90), 6),
            "p95": round(_quantile(totals, 0.95), 6),
            "downside_probability": round(float(np.mean(totals < baseline_total)), 6),
        }

    @staticmethod
    def _reliability_score(
        *,
        sample_size: int,
        wmape: float,
        coverage_90: float,
        coverage_95: float,
        fallback_used: bool,
        robust_volatility: float,
        volatility: float,
    ) -> float:
        sample_component = _clamp(sample_size / 120.0, 0.0, 1.0)
        accuracy_component = _clamp(1.0 - (max(0.0, wmape) / 0.6), 0.0, 1.0)
        coverage_component = _clamp(
            1.0 - ((abs(coverage_90 - 0.9) + abs(coverage_95 - 0.95)) / 0.5),
            0.0,
            1.0,
        )
        stability_component = _clamp(
            1.0 - abs(robust_volatility - volatility) / max(volatility, 0.01),
            0.0,
            1.0,
        )
        score = 0.30 * sample_component + 0.25 * accuracy_component + 0.25 * coverage_component + 0.20 * stability_component
        if fallback_used:
            score *= 0.45
        return round(_clamp(score, 0.05, 0.98), 4)

    @staticmethod
    def _confidence_label(reliability_score: float, *, sample_size: int) -> str:
        if sample_size < SimulationCalibrationService.FULL_HISTORY_THRESHOLD or reliability_score < 0.55:
            return "provisional"
        if reliability_score >= 0.82:
            return "high-confidence"
        return "calibrated"

    @classmethod
    def _confidence_gate(
        cls,
        *,
        backtest: Dict[str, Any],
        sample_size: int,
        reliability_score: float,
    ) -> Dict[str, Any]:
        coverage_90 = _safe_float(backtest.get("coverage_90"), 0.0)
        coverage_95 = _safe_float(backtest.get("coverage_95"), 0.0)
        wmape = backtest.get("wmape")
        folds = int(backtest.get("sample_size") or 0)
        coverage_ready = (
            coverage_90 >= cls.BACKTEST_MIN_COVERAGE_90
            and coverage_95 >= cls.BACKTEST_MIN_COVERAGE_95
        )
        folds_ready = folds >= cls.BACKTEST_MIN_FOLDS
        accuracy_ready = wmape is not None and _safe_float(wmape, 1.0) <= 0.35
        reliability_ready = reliability_score >= 0.55 and sample_size >= cls.FULL_HISTORY_THRESHOLD
        passed = coverage_ready and folds_ready and accuracy_ready and reliability_ready

        if passed:
            reason = "Backtest coverage and historical depth are sufficient for an auditable confidence label."
        elif not coverage_ready:
            reason = (
                "Backtest interval coverage is below the auditable threshold, "
                "so confidence must stay provisional."
            )
        elif not folds_ready:
            reason = "Backtest fold count is below the minimum threshold for auditable confidence."
        elif not accuracy_ready:
            reason = "Backtest forecast error is still too high for an auditable confidence label."
        else:
            reason = "Historical depth or reliability score is below the executive confidence threshold."

        return {
            "passed": passed,
            "reason": reason,
            "coverage_ready": coverage_ready,
            "folds_ready": folds_ready,
            "accuracy_ready": accuracy_ready,
            "reliability_ready": reliability_ready,
            "folds": folds,
        }
