from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from typing import Any, Dict, Iterable, List, Optional

from sqlalchemy.orm import Session

from app.models.fact_alert_event import FactAlertEvent
from app.models.fact_alert_rule import FactAlertRule
from app.services.intelligence.drift_service import DriftService
from app.services.intelligence.forecast_service import ForecastService
from app.services.intelligence.hierarchical_risk_service import HierarchicalRiskService
from app.services.intelligence.rdi_explain_service import RdiExplainService
from app.services.kpi_engine import KPIEngine


def _compare(metric_value: float, operator: str, threshold: float) -> bool:
    if operator == ">":
        return metric_value > threshold
    if operator == ">=":
        return metric_value >= threshold
    if operator == "<":
        return metric_value < threshold
    if operator == "<=":
        return metric_value <= threshold
    if operator == "==":
        return metric_value == threshold
    if operator == "!=":
        return metric_value != threshold
    return False


class AlertService:
    def __init__(self, db: Session):
        self.db = db

    FINGERPRINT_WINDOW_HOURS = 6
    COOLDOWN_MINUTES = 180

    def list_rules(self, *, company_id: int) -> List[Dict[str, Any]]:
        rows = (
            self.db.query(FactAlertRule)
            .filter(FactAlertRule.company_id == company_id)
            .order_by(FactAlertRule.id.asc())
            .all()
        )
        return [
            {
                "id": row.id,
                "name": row.name,
                "metric_key": row.metric_key,
                "operator": row.operator,
                "threshold_value": float(row.threshold_value),
                "severity": row.severity,
                "enabled": bool(row.enabled),
                "created_at": str(row.created_at) if row.created_at else None,
                "updated_at": str(row.updated_at) if row.updated_at else None,
            }
            for row in rows
        ]

    def upsert_rule(
        self,
        *,
        company_id: int,
        user_id: int | None,
        rule_id: int | None,
        name: str,
        metric_key: str,
        operator: str,
        threshold_value: float,
        severity: str,
        enabled: bool,
    ) -> Dict[str, Any]:
        row: FactAlertRule | None = None
        if rule_id is not None:
            row = (
                self.db.query(FactAlertRule)
                .filter(FactAlertRule.company_id == company_id, FactAlertRule.id == rule_id)
                .first()
            )

        if row is None:
            row = FactAlertRule(
                company_id=company_id,
                created_by_user_id=user_id,
                name=name.strip(),
                metric_key=metric_key.strip(),
                operator=operator.strip(),
                threshold_value=float(threshold_value),
                severity=severity.strip().lower(),
                enabled=bool(enabled),
            )
            self.db.add(row)
        else:
            row.name = name.strip()
            row.metric_key = metric_key.strip()
            row.operator = operator.strip()
            row.threshold_value = float(threshold_value)
            row.severity = severity.strip().lower()
            row.enabled = bool(enabled)

        self.db.commit()
        self.db.refresh(row)
        return {
            "id": row.id,
            "name": row.name,
            "metric_key": row.metric_key,
            "operator": row.operator,
            "threshold_value": float(row.threshold_value),
            "severity": row.severity,
            "enabled": bool(row.enabled),
        }

    def ensure_default_rules(self, *, company_id: int, user_id: int | None = None) -> None:
        existing = self.list_rules(company_id=company_id)
        if existing:
            return
        defaults = [
            ("RDI below threshold", "rdi_score", "<", 45.0, "critical"),
            ("Drift exceeds threshold", "drift_score", ">=", 45.0, "critical"),
            ("Concentration risk elevated", "concentration_risk_index", ">=", 70.0, "warning"),
            ("Downside probability elevated", "downside_probability_3m", ">=", 0.35, "warning"),
        ]
        for name, metric_key, op, threshold, severity in defaults:
            self.upsert_rule(
                company_id=company_id,
                user_id=user_id,
                rule_id=None,
                name=name,
                metric_key=metric_key,
                operator=op,
                threshold_value=threshold,
                severity=severity,
                enabled=True,
            )

    def collect_metrics(self, *, company_id: int) -> Dict[str, float]:
        kpi = KPIEngine(self.db)
        risk = HierarchicalRiskService(kpi).compute(company_id=company_id)
        explain = RdiExplainService(self.db).explain(company_id=company_id)
        drift = DriftService(self.db).detect(company_id=company_id, persist=False)
        forecast = ForecastService(self.db).forecast_3m(company_id=company_id)

        metrics: Dict[str, float] = {
            "rdi_score": float(explain.get("rdi_score", 0.0) or 0.0),
            "drift_score": float(drift.get("drift_score", 0.0) or 0.0),
            "structural_risk_index": float(risk.get("structural_risk_index", 0.0) or 0.0),
            "operational_risk_index": float(risk.get("operational_risk_index", 0.0) or 0.0),
            "concentration_risk_index": float(risk.get("concentration_risk_index", 0.0) or 0.0),
            "growth_fragility_index": float(risk.get("growth_fragility_index", 0.0) or 0.0),
            "portfolio_risk_index": float(risk.get("portfolio_risk_index", 0.0) or 0.0),
        }
        if isinstance(forecast, dict) and "downside_probability_3m" in forecast:
            metrics["downside_probability_3m"] = float(forecast.get("downside_probability_3m", 0.0) or 0.0)
        return metrics

    @staticmethod
    def _safe_context(context_json: str | None) -> Dict[str, Any]:
        if not context_json:
            return {}
        try:
            payload = json.loads(context_json)
        except Exception:  # noqa: BLE001
            return {}
        return payload if isinstance(payload, dict) else {}

    @staticmethod
    def _signal_bucket(metric_value: float, threshold_value: float) -> str:
        scale = max(abs(threshold_value), 1.0)
        deviation_ratio = abs(metric_value - threshold_value) / scale
        if deviation_ratio < 0.05:
            return "near-threshold"
        if deviation_ratio < 0.20:
            return "moderate-breach"
        if deviation_ratio < 0.50:
            return "high-breach"
        return "extreme-breach"

    @staticmethod
    def _time_window_key(now_utc: datetime, *, window_hours: int) -> str:
        hours = max(1, window_hours)
        window_index = now_utc.hour // hours
        return f"{now_utc.strftime('%Y%m%d')}-w{window_index}"

    @staticmethod
    def _signal_key(metric_key: str, severity: str, bucket: str) -> str:
        return f"{metric_key.strip().lower()}|{severity.strip().lower()}|{bucket}"

    @staticmethod
    def _event_fingerprint(signal_key: str, time_window: str) -> str:
        return f"{signal_key}|{time_window}"

    def _open_event_exists_by_fingerprint(self, *, company_id: int, event_fingerprint: str) -> bool:
        rows = (
            self.db.query(FactAlertEvent.context_json)
            .filter(FactAlertEvent.company_id == company_id, FactAlertEvent.status == "open")
            .order_by(FactAlertEvent.created_at.desc(), FactAlertEvent.id.desc())
            .limit(300)
            .all()
        )
        for row in rows:
            context = self._safe_context(row.context_json)
            if str(context.get("event_fingerprint") or "").strip() == event_fingerprint:
                return True
        return False

    def _signal_recently_seen(
        self,
        *,
        company_id: int,
        metric_key: str,
        severity: str,
        signal_key: str,
        now_utc: datetime,
        cooldown_minutes: int,
    ) -> bool:
        cutoff = now_utc - timedelta(minutes=max(1, cooldown_minutes))
        rows = (
            self.db.query(FactAlertEvent.context_json)
            .filter(
                FactAlertEvent.company_id == company_id,
                FactAlertEvent.metric_key == metric_key,
                FactAlertEvent.severity == severity,
                FactAlertEvent.created_at >= cutoff,
            )
            .order_by(FactAlertEvent.created_at.desc(), FactAlertEvent.id.desc())
            .limit(200)
            .all()
        )
        for row in rows:
            context = self._safe_context(row.context_json)
            if str(context.get("signal_key") or "").strip() == signal_key:
                return True
        return False

    def _historical_signal_count(
        self,
        *,
        company_id: int,
        metric_key: str,
        severity: str,
        signal_key: str,
    ) -> int:
        rows = (
            self.db.query(FactAlertEvent.context_json)
            .filter(
                FactAlertEvent.company_id == company_id,
                FactAlertEvent.metric_key == metric_key,
                FactAlertEvent.severity == severity,
            )
            .limit(2000)
            .all()
        )
        count = 0
        for row in rows:
            context = self._safe_context(row.context_json)
            if str(context.get("signal_key") or "").strip() == signal_key:
                count += 1
        return count

    def evaluate_rules(self, *, company_id: int, user_id: int | None = None) -> Dict[str, Any]:
        self.ensure_default_rules(company_id=company_id, user_id=user_id)
        metrics = self.collect_metrics(company_id=company_id)
        rules = (
            self.db.query(FactAlertRule)
            .filter(FactAlertRule.company_id == company_id, FactAlertRule.enabled.is_(True))
            .all()
        )

        created: List[Dict[str, Any]] = []
        suppressed_open_duplicate = 0
        suppressed_cooldown = 0
        for rule in rules:
            metric_value = metrics.get(rule.metric_key)
            if metric_value is None:
                continue
            if not _compare(float(metric_value), rule.operator, float(rule.threshold_value)):
                continue

            evaluated_at = datetime.now(timezone.utc)
            signal_bucket = self._signal_bucket(float(metric_value), float(rule.threshold_value))
            signal_key = self._signal_key(rule.metric_key, rule.severity, signal_bucket)
            time_window = self._time_window_key(evaluated_at, window_hours=self.FINGERPRINT_WINDOW_HOURS)
            event_fingerprint = self._event_fingerprint(signal_key, time_window)

            if self._open_event_exists_by_fingerprint(company_id=company_id, event_fingerprint=event_fingerprint):
                suppressed_open_duplicate += 1
                continue

            if self._signal_recently_seen(
                company_id=company_id,
                metric_key=rule.metric_key,
                severity=rule.severity,
                signal_key=signal_key,
                now_utc=evaluated_at,
                cooldown_minutes=self.COOLDOWN_MINUTES,
            ):
                suppressed_cooldown += 1
                continue

            historical_count = self._historical_signal_count(
                company_id=company_id,
                metric_key=rule.metric_key,
                severity=rule.severity,
                signal_key=signal_key,
            )
            signal_state = "new" if historical_count == 0 else "persisting"
            message = (
                f"{rule.name}: {rule.metric_key} {rule.operator} {rule.threshold_value} "
                f"(current {metric_value:.4f})"
            )
            row = FactAlertEvent(
                company_id=company_id,
                rule_id=rule.id,
                status="open",
                severity=rule.severity,
                metric_key=rule.metric_key,
                metric_value=float(metric_value),
                threshold_value=float(rule.threshold_value),
                message=message,
                context_json=json.dumps(
                    {
                        "rule_name": rule.name,
                        "operator": rule.operator,
                        "evaluated_at": evaluated_at.isoformat(),
                        "signal_bucket": signal_bucket,
                        "signal_key": signal_key,
                        "signal_state": signal_state,
                        "event_fingerprint": event_fingerprint,
                        "time_window": time_window,
                        "fingerprint_window_hours": self.FINGERPRINT_WINDOW_HOURS,
                        "cooldown_minutes": self.COOLDOWN_MINUTES,
                    },
                    sort_keys=True,
                ),
            )
            self.db.add(row)
            self.db.flush()
            created.append(
                {
                    "id": row.id,
                    "rule_id": rule.id,
                    "metric_key": row.metric_key,
                    "metric_value": row.metric_value,
                    "threshold_value": row.threshold_value,
                    "severity": row.severity,
                    "message": row.message,
                    "signal_state": signal_state,
                    "event_fingerprint": event_fingerprint,
                }
            )

        if created:
            self.db.commit()
        return {
            "metrics": metrics,
            "events_created": created,
            "events_created_count": len(created),
            "events_suppressed_open_duplicate_count": suppressed_open_duplicate,
            "events_suppressed_cooldown_count": suppressed_cooldown,
            "fingerprint_window_hours": self.FINGERPRINT_WINDOW_HOURS,
            "cooldown_minutes": self.COOLDOWN_MINUTES,
        }

    def list_events(
        self,
        *,
        company_id: int,
        status: Optional[str] = None,
        limit: int = 100,
    ) -> List[Dict[str, Any]]:
        query = self.db.query(FactAlertEvent).filter(FactAlertEvent.company_id == company_id)
        if status:
            query = query.filter(FactAlertEvent.status == status.strip().lower())
        rows = query.order_by(FactAlertEvent.created_at.desc(), FactAlertEvent.id.desc()).limit(max(1, min(limit, 500))).all()
        output: List[Dict[str, Any]] = []
        for row in rows:
            context = self._safe_context(row.context_json)
            output.append(
                {
                    "id": row.id,
                    "rule_id": row.rule_id,
                    "status": row.status,
                    "severity": row.severity,
                    "metric_key": row.metric_key,
                    "metric_value": float(row.metric_value) if row.metric_value is not None else None,
                    "threshold_value": float(row.threshold_value) if row.threshold_value is not None else None,
                    "message": row.message,
                    "context": context if context else None,
                    "signal_state": context.get("signal_state"),
                    "signal_bucket": context.get("signal_bucket"),
                    "signal_key": context.get("signal_key"),
                    "event_fingerprint": context.get("event_fingerprint"),
                    "acknowledged_by_user_id": row.acknowledged_by_user_id,
                    "acknowledged_at": str(row.acknowledged_at) if row.acknowledged_at else None,
                    "created_at": str(row.created_at) if row.created_at else None,
                }
            )
        return output

    def update_event_status(
        self,
        *,
        company_id: int,
        event_id: int,
        status: str,
        user_id: int | None = None,
    ) -> Dict[str, Any] | None:
        row = (
            self.db.query(FactAlertEvent)
            .filter(FactAlertEvent.company_id == company_id, FactAlertEvent.id == event_id)
            .first()
        )
        if row is None:
            return None
        normalized_status = status.strip().lower()
        if normalized_status not in {"open", "acknowledged", "resolved"}:
            normalized_status = "acknowledged"
        row.status = normalized_status
        if normalized_status in {"acknowledged", "resolved"}:
            row.acknowledged_by_user_id = user_id
            row.acknowledged_at = datetime.now(timezone.utc)
        self.db.commit()
        self.db.refresh(row)
        return {
            "id": row.id,
            "status": row.status,
            "acknowledged_by_user_id": row.acknowledged_by_user_id,
            "acknowledged_at": str(row.acknowledged_at) if row.acknowledged_at else None,
        }
