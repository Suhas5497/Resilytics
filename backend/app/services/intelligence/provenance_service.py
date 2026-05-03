from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict


def _to_float(value: Any, default: float | None = None) -> float | None:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return default
    return parsed


def _extract_path(payload: Any, path: str) -> Any:
    current = payload
    for segment in path.split("."):
        if not isinstance(current, dict):
            return None
        current = current.get(segment)
    return current


class ProvenanceService:
    MODULE_BASIS = {
        "executive": "Composite intelligence and KPI snapshot pipeline",
        "risk": "Structural risk decomposition and drift analysis",
        "simulation": "Forecasting, scenario, and simulation engines",
        "decisions": "Strategy ranking and decision-intelligence engine",
        "executive_reports": "Executive reporting synthesis over intelligence and simulation outputs",
    }

    @classmethod
    def attach(
        cls,
        *,
        payload: Dict[str, Any],
        module_key: str,
        data_state_meta: Dict[str, Any] | None,
    ) -> Dict[str, Any]:
        enriched = dict(payload)
        enriched["provenance"] = cls.build(
            payload=payload,
            module_key=module_key,
            data_state_meta=data_state_meta or {},
        )
        return enriched

    @classmethod
    def build(
        cls,
        *,
        payload: Dict[str, Any] | None,
        module_key: str,
        data_state_meta: Dict[str, Any],
    ) -> Dict[str, Any]:
        payload = payload or {}
        data_state = str(data_state_meta.get("data_state") or "no_data")
        data_origin = str(data_state_meta.get("data_origin") or "none")
        earliest = data_state_meta.get("earliest_daily_revenue_date")
        latest_daily = data_state_meta.get("latest_daily_revenue_date")
        latest_snapshot = data_state_meta.get("latest_snapshot_date")
        data_window_end = latest_daily or latest_snapshot
        last_calculated_at = (
            payload.get("completed_at")
            or payload.get("snapshot_date")
            or payload.get("generated_at")
            or payload.get("as_of_date")
            or latest_snapshot
            or latest_daily
            or data_state_meta.get("evaluated_at")
        )
        model_version = cls._extract_model_version(payload)
        reliability_score = cls._extract_float(
            payload,
            "reliability_score",
            "forecast.reliability_score",
            "forecast_3m.reliability_score",
            "revenue_distribution.reliability_score",
        )
        sample_size = cls._extract_float(
            payload,
            "sample_size",
            "forecast.sample_size",
            "forecast_3m.sample_size",
            "revenue_distribution.sample_size",
        )
        coverage_90 = cls._extract_float(
            payload,
            "coverage_90",
            "forecast.coverage_90",
            "forecast_3m.coverage_90",
            "revenue_distribution.coverage_90",
        )
        coverage_95 = cls._extract_float(
            payload,
            "coverage_95",
            "forecast.coverage_95",
            "forecast_3m.coverage_95",
            "revenue_distribution.coverage_95",
        )
        explicit_confidence = cls._extract_string(
            payload,
            "confidence_level",
            "output_confidence_label",
            "forecast.output_confidence_label",
            "forecast_3m.output_confidence_label",
            "revenue_distribution.output_confidence_label",
        )
        calibration_warning = cls._extract_string(
            payload,
            "calibration_warning",
            "forecast.calibration_warning",
            "forecast_3m.calibration_warning",
            "revenue_distribution.calibration_warning",
        )

        confidence_level = cls._resolve_confidence_level(
            data_state=data_state,
            explicit_confidence=explicit_confidence,
            reliability_score=reliability_score,
        )
        sufficiency_label = cls._resolve_sufficiency_label(data_state=data_state)
        staleness_label = cls._resolve_staleness_label(data_state=data_state)
        requires_refresh = data_state == "stale_data"

        provenance = {
            "data_state": data_state,
            "data_origin": data_origin,
            "last_calculated_at": last_calculated_at,
            "data_window_start": earliest,
            "data_window_end": data_window_end,
            "data_coverage_days": data_state_meta.get("data_coverage_days"),
            "sample_size": int(sample_size) if sample_size is not None else None,
            "sufficiency_label": sufficiency_label,
            "reliability_score": round(reliability_score, 4) if reliability_score is not None else None,
            "confidence_level": confidence_level,
            "model_version": model_version,
            "calculation_basis": cls.MODULE_BASIS.get(module_key, "Deterministic decision-intelligence pipeline"),
            "staleness_label": staleness_label,
            "coverage_90": round(coverage_90, 4) if coverage_90 is not None else None,
            "coverage_95": round(coverage_95, 4) if coverage_95 is not None else None,
            "calibration_warning": calibration_warning,
            "requires_refresh": requires_refresh,
            "recommended_next_action": data_state_meta.get("data_state_next_action"),
            "provenance_summary": cls._summary(
                data_state=data_state,
                data_origin=data_origin,
                data_coverage_days=data_state_meta.get("data_coverage_days"),
                last_calculated_at=last_calculated_at,
                confidence_level=confidence_level,
            ),
        }
        return provenance

    @staticmethod
    def _extract_float(payload: Dict[str, Any], *paths: str) -> float | None:
        for path in paths:
            value = _extract_path(payload, path)
            parsed = _to_float(value, None)
            if parsed is not None:
                return parsed
        return None

    @staticmethod
    def _extract_string(payload: Dict[str, Any], *paths: str) -> str | None:
        for path in paths:
            value = _extract_path(payload, path)
            if value is None:
                continue
            text = str(value).strip()
            if text:
                return text
        return None

    @staticmethod
    def _extract_model_version(payload: Dict[str, Any]) -> Any:
        version = payload.get("model_version")
        if version:
            if isinstance(version, dict):
                return (
                    version.get("model")
                    or version.get("agent")
                    or version.get("planner")
                    or "deterministic_pipeline"
                )
            return str(version)
        for path in ("forecast.model_version", "forecast_3m.model_version"):
            value = _extract_path(payload, path)
            if value:
                return str(value)
        return "deterministic_pipeline"

    @staticmethod
    def _resolve_confidence_level(
        *,
        data_state: str,
        explicit_confidence: str | None,
        reliability_score: float | None,
    ) -> str:
        if data_state == "no_data":
            return "unavailable"
        if data_state == "sample_data":
            return "sample_only"
        if data_state == "insufficient_data":
            return "low"
        if explicit_confidence:
            normalized = explicit_confidence.strip().lower()
            if normalized in {"high-confidence", "high", "high_confidence"}:
                return "high"
            if normalized in {"calibrated", "medium", "moderate"}:
                return "medium"
            if normalized in {"provisional", "low", "guided", "queued", "blocked"}:
                return "low"
            return normalized
        if reliability_score is None:
            return "medium" if data_state == "live_data" else "low"
        if reliability_score >= 0.82:
            return "high"
        if reliability_score >= 0.55:
            return "medium"
        return "low"

    @staticmethod
    def _resolve_sufficiency_label(*, data_state: str) -> str:
        if data_state == "no_data":
            return "none"
        if data_state == "insufficient_data":
            return "insufficient"
        if data_state == "sample_data":
            return "sample"
        if data_state == "stale_data":
            return "stale"
        return "sufficient"

    @staticmethod
    def _resolve_staleness_label(*, data_state: str) -> str:
        if data_state == "stale_data":
            return "stale"
        if data_state in {"no_data", "insufficient_data"}:
            return "not_ready"
        return "current"

    @classmethod
    def _summary(
        cls,
        *,
        data_state: str,
        data_origin: str,
        data_coverage_days: Any,
        last_calculated_at: Any,
        confidence_level: str,
    ) -> str:
        if data_state == "no_data":
            return "No tenant dataset is available yet."
        if data_state == "insufficient_data":
            return "Available data is not yet sufficient to support reliable executive intelligence."
        if data_state == "sample_data":
            return "This view is based on the bundled sample dataset, not live company data."
        coverage = f"{int(data_coverage_days)} days of data" if data_coverage_days is not None else "available company history"
        last_calc = str(last_calculated_at or "unknown time")
        origin = "sample" if data_origin == "sample" else "live"
        return (
            f"Based on {coverage} from {origin} data, last calculated {last_calc}, "
            f"with {confidence_level} confidence."
        )
