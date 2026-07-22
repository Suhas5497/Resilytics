from __future__ import annotations

from datetime import date, datetime, timezone
import json
import uuid
from typing import Any, Dict, List

from sqlalchemy.orm import Session

from app.models.fact_executive_report import FactExecutiveReport
from app.models.fact_scenario_option import FactScenarioOption
from app.models.fact_scenario_run import FactScenarioRun
from app.services.intelligence.composite_intelligence_service import CompositeIntelligenceService
from app.services.intelligence.forecast_service import ForecastService
from app.services.kpi_engine import KPIEngine


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _safe_json_loads(payload: Any, default: Any) -> Any:
    if payload is None:
        return default
    if isinstance(payload, (dict, list)):
        return payload
    if not isinstance(payload, str):
        return default
    try:
        return json.loads(payload)
    except json.JSONDecodeError:
        return default


class ExecutiveReportService:
    MODEL_VERSION = "EXEC_REPORT_v1"

    def __init__(self, db: Session):
        self.db = db
        self.intelligence = CompositeIntelligenceService(db)

    def _latest_scenarios(self, *, company_id: int, limit: int = 3) -> List[Dict[str, Any]]:
        rows = (
            self.db.query(FactScenarioRun, FactScenarioOption)
            .join(FactScenarioOption, FactScenarioOption.scenario_run_fk == FactScenarioRun.id)
            .filter(FactScenarioRun.company_id == company_id)
            .order_by(FactScenarioRun.created_at.desc(), FactScenarioOption.rank.asc())
            .limit(max(1, min(limit, 10)))
            .all()
        )
        payload: List[Dict[str, Any]] = []
        for run_row, option_row in rows:
            payload.append(
                {
                    "scenario_run_id": run_row.scenario_run_id,
                    "question": run_row.question_text,
                    "option_name": option_row.option_name,
                    "rank": int(option_row.rank),
                    "strategy_score": round(_safe_float(option_row.strategy_score), 4),
                    "projected_revenue_delta_pct": round(_safe_float(option_row.projected_revenue_delta_pct), 4),
                    "projected_margin_delta_bps": round(_safe_float(option_row.projected_margin_delta_bps), 2),
                    "confidence": round(_safe_float(option_row.confidence), 4),
                    "risk_delta": _safe_json_loads(option_row.risk_delta_json, {}),
                    "recommended_mitigation": _safe_json_loads(option_row.recommended_mitigation_json, {}),
                    "created_at": str(run_row.created_at) if run_row.created_at else None,
                }
            )
        return payload

    def _evidence_blocks(
        self, *, company_id: int, as_of_date: date | None = None
    ) -> Dict[str, Any]:
        """
        Gather the supporting-evidence sections (revenue scorecard, concentration
        detail, downside forecast, watch triggers). Each source is isolated so a
        failure in one never breaks the whole report — a missing block is simply
        omitted from the PDF rather than crashing the download.
        """
        kpi = KPIEngine(self.db)

        scorecard: Dict[str, Any] = {}
        try:
            snap = kpi.revenue_snapshot(company_id, as_of_date=as_of_date) or {}
            growth = kpi.growth_metrics(company_id, as_of_date=as_of_date) or {}
            if snap:
                scorecard = {
                    "net_revenue": snap.get("net_revenue"),
                    "gross_revenue": snap.get("gross_revenue"),
                    "return_rate_pct": snap.get("return_rate_pct"),
                    "total_orders": snap.get("total_orders"),
                    "average_order_value": snap.get("average_order_value"),
                    "top_product": snap.get("top_product"),
                    "top_city": snap.get("top_city"),
                    "average_monthly_growth": growth.get("average_monthly_growth"),
                }
        except Exception:  # noqa: BLE001 - evidence is best-effort, never fatal
            scorecard = {}

        concentration: Dict[str, Any] = {}
        try:
            cust = kpi.customer_concentration(company_id, as_of_date=as_of_date) or {}
            prod = kpi.top_products(company_id, as_of_date=as_of_date) or {}
            cust_sum = cust.get("concentration_summary") or {}
            prod_sum = prod.get("concentration_summary") or {}
            if cust_sum or prod_sum:
                concentration = {
                    "customer": {
                        "top_share_pct": cust_sum.get("top_customer_share_percent"),
                        "top3_share_pct": cust_sum.get("top_3_customer_share_percent"),
                        "hhi": cust_sum.get("customer_hhi_index"),
                    },
                    "product": {
                        "top_share_pct": prod_sum.get("top_1_product_share_percent"),
                        "top3_share_pct": prod_sum.get("top_3_product_share_percent"),
                        "hhi": prod_sum.get("hhi_index"),
                    },
                    "top_customers": [
                        {
                            "name": row.get("customer"),
                            "share_pct": row.get("revenue_share_percent"),
                        }
                        for row in (cust.get("top_customers") or [])[:3]
                    ],
                }
        except Exception:  # noqa: BLE001
            concentration = {}

        forecast: Dict[str, Any] = {}
        try:
            fc = ForecastService(self.db).forecast_3m(company_id, as_of_date=as_of_date) or {}
            if not fc.get("message"):
                ci = fc.get("confidence_interval_90_3m") or fc.get("forecast_interval_90") or []
                forecast = {
                    "horizon_days": fc.get("projection_horizon_days"),
                    "expected_total": fc.get("expected_total_revenue_3m") or fc.get("forecast_mean"),
                    "p10": ci[0] if len(ci) == 2 else None,
                    "p90": ci[1] if len(ci) == 2 else None,
                    "downside_probability": fc.get("downside_probability"),
                    "ready": bool(fc.get("headline_metrics_ready")),
                }
            else:
                forecast = {"message": fc.get("message")}
        except Exception:  # noqa: BLE001
            forecast = {}

        watch = self._watch_triggers(concentration=concentration, forecast=forecast)

        return {
            "revenue_scorecard": scorecard,
            "concentration_detail": concentration,
            "downside_forecast": forecast,
            "watch_triggers": watch,
        }

    @staticmethod
    def _watch_triggers(
        *, concentration: Dict[str, Any], forecast: Dict[str, Any]
    ) -> List[Dict[str, Any]]:
        """Deterministic 'what would flip the verdict' thresholds from current values."""
        triggers: List[Dict[str, Any]] = []

        cust = (concentration.get("customer") or {}) if concentration else {}
        top_share = _safe_float(cust.get("top_share_pct"), default=-1.0)
        if top_share >= 0:
            threshold = 45.0 if top_share < 45.0 else round(top_share + 5.0, 1)
            triggers.append({
                "signal": "Top-customer revenue share",
                "current": f"{top_share:.1f}%",
                "threshold": f"{threshold:.0f}%",
                "meaning": "Structural risk escalates toward critical if a single account crosses this share.",
            })

        prod = (concentration.get("product") or {}) if concentration else {}
        top_prod = _safe_float(prod.get("top_share_pct"), default=-1.0)
        if top_prod >= 0:
            threshold = 50.0 if top_prod < 50.0 else round(top_prod + 5.0, 1)
            triggers.append({
                "signal": "Top-product revenue share",
                "current": f"{top_prod:.1f}%",
                "threshold": f"{threshold:.0f}%",
                "meaning": "Product concentration becomes the lead risk if the top SKU crosses this share.",
            })

        dprob = forecast.get("downside_probability") if forecast else None
        if dprob is not None:
            dp = _safe_float(dprob) * (100.0 if _safe_float(dprob) <= 1 else 1.0)
            triggers.append({
                "signal": "90-day downside probability",
                "current": f"{dp:.0f}%",
                "threshold": "50%",
                "meaning": "Revenue is more likely than not to fall below the trailing run-rate above this level.",
            })

        return triggers

    def build_payload(
        self,
        *,
        company_id: int,
        as_of_date: date | None = None,
    ) -> Dict[str, Any]:
        intelligence = self.intelligence.latest_with_details(company_id=company_id)
        if intelligence is None:
            intelligence = self.intelligence.compute(
                company_id=company_id,
                persist=False,
                as_of_date=as_of_date,
            )
        metrics = intelligence.get("metrics") or {}
        drivers = intelligence.get("driver_contributions") or []
        top_driver = drivers[0] if drivers else {}

        strategic_options = self._latest_scenarios(company_id=company_id, limit=3)
        if not strategic_options:
            strategic_options = [
                {
                    "option_name": "Run Scenario Strategy Lab",
                    "rank": 1,
                    "strategy_score": None,
                    "projected_revenue_delta_pct": None,
                    "projected_margin_delta_bps": None,
                    "confidence": None,
                    "risk_delta": {},
                    "recommended_mitigation": {
                        "actions": [
                            "Run baseline and stress scenarios for top revenue risks.",
                            "Rank mitigation options by strategy score and confidence.",
                        ],
                        "owner": "executive_team",
                        "window_days": 90,
                    },
                }
            ]

        recommended_option = strategic_options[0]
        problem = intelligence.get("problem")
        cause = intelligence.get("cause")
        impact = intelligence.get("impact") or {}
        expected_outcome = intelligence.get("expected_outcome") or {}
        evidence = self._evidence_blocks(company_id=company_id, as_of_date=as_of_date)

        return {
            "executive_situation_summary": {
                "snapshot_date": intelligence.get("snapshot_date"),
                "composite_intelligence_score": metrics.get("composite_intelligence_score"),
                "confidence_score": metrics.get("confidence_score"),
                "problem": problem,
            },
            "primary_structural_risk": {
                "driver_key": top_driver.get("driver_key"),
                "driver_label": top_driver.get("driver_label"),
                "severity": top_driver.get("severity"),
                "contribution_score": top_driver.get("contribution_score"),
                "evidence": top_driver.get("evidence") or {},
            },
            "root_cause_analysis": {
                "cause": cause,
                "causal_graph": intelligence.get("causal_graph") or [],
                "driver_contributions": drivers,
            },
            "strategic_options": strategic_options,
            "recommended_decision": {
                "problem": problem,
                "cause": cause,
                "impact": impact,
                "recommended_decision": recommended_option.get("option_name")
                or (intelligence.get("recommended_decision") or {}).get("primary"),
                "expected_outcome": expected_outcome,
            },
            "expected_business_impact": {
                "projected_revenue_delta_pct": recommended_option.get("projected_revenue_delta_pct"),
                "projected_margin_delta_bps": recommended_option.get("projected_margin_delta_bps"),
                "risk_changes": recommended_option.get("risk_delta") or {},
                "confidence": recommended_option.get("confidence"),
            },
            "revenue_scorecard": evidence["revenue_scorecard"],
            "concentration_detail": evidence["concentration_detail"],
            "downside_forecast": evidence["downside_forecast"],
            "watch_triggers": evidence["watch_triggers"],
            "metadata": {
                "model_versions": {
                    "intelligence": intelligence.get("model_version"),
                    "report": self.MODEL_VERSION,
                },
                "generated_at": datetime.now(timezone.utc).isoformat(),
            },
        }

    @staticmethod
    def to_markdown(payload: Dict[str, Any]) -> str:
        summary = payload.get("executive_situation_summary") or {}
        primary_risk = payload.get("primary_structural_risk") or {}
        root_cause = payload.get("root_cause_analysis") or {}
        options = payload.get("strategic_options") or []
        recommended = payload.get("recommended_decision") or {}
        expected = payload.get("expected_business_impact") or {}
        lines = [
            "# Resilytics Executive Decision Intelligence Report",
            "",
            "## 1. Executive Situation Summary",
            f"- Snapshot date: {summary.get('snapshot_date')}",
            f"- Composite Intelligence Score: {summary.get('composite_intelligence_score')}",
            f"- Confidence Score: {summary.get('confidence_score')}",
            f"- Situation: {summary.get('problem')}",
            "",
            "## 2. Primary Structural Risk",
            f"- Driver: {primary_risk.get('driver_label')} ({primary_risk.get('driver_key')})",
            f"- Severity: {primary_risk.get('severity')}",
            f"- Contribution Score: {primary_risk.get('contribution_score')}",
            "",
            "## 3. Root Cause Analysis",
            f"- Root Cause: {root_cause.get('cause')}",
            "",
            "## 4. Strategic Options",
        ]
        for idx, option in enumerate(options, start=1):
            lines.append(
                f"- Option {idx}: {option.get('option_name')} | score={option.get('strategy_score')} | "
                f"rev_delta={option.get('projected_revenue_delta_pct')}% | "
                f"margin_delta={option.get('projected_margin_delta_bps')} bps | "
                f"confidence={option.get('confidence')}"
            )
        lines.extend(
            [
                "",
                "## 5. Recommended Decision",
                f"- Problem: {recommended.get('problem')}",
                f"- Cause: {recommended.get('cause')}",
                f"- Impact: {json.dumps(recommended.get('impact') or {}, sort_keys=True)}",
                f"- Recommended Decision: {recommended.get('recommended_decision')}",
                f"- Expected Outcome: {json.dumps(recommended.get('expected_outcome') or {}, sort_keys=True)}",
                "",
                "## 6. Expected Business Impact",
                f"- Projected Revenue Change: {expected.get('projected_revenue_delta_pct')}%",
                f"- Projected Margin Change: {expected.get('projected_margin_delta_bps')} bps",
                f"- Risk Changes: {json.dumps(expected.get('risk_changes') or {}, sort_keys=True)}",
                f"- Confidence: {expected.get('confidence')}",
            ]
        )
        return "\n".join(lines)

    def generate(
        self,
        *,
        company_id: int,
        user_id: int | None,
        report_type: str = "board_pack",
        period_start: date | None = None,
        period_end: date | None = None,
        persist: bool = True,
    ) -> Dict[str, Any]:
        payload = self.build_payload(company_id=company_id, as_of_date=period_end)
        markdown = self.to_markdown(payload)
        report_id = uuid.uuid4().hex

        if persist:
            row = FactExecutiveReport(
                report_id=report_id,
                company_id=company_id,
                generated_by_user_id=user_id,
                report_type=report_type,
                period_start=period_start,
                period_end=period_end,
                status="completed",
                summary_json=json.dumps(payload, sort_keys=True),
                artifact_markdown=markdown,
                model_version=self.MODEL_VERSION,
            )
            self.db.add(row)
            self.db.commit()

        return {
            "report_id": report_id,
            "report_type": report_type,
            "period_start": str(period_start) if period_start else None,
            "period_end": str(period_end) if period_end else None,
            "status": "completed",
            "payload": payload,
            "artifact_markdown": markdown,
            "model_version": self.MODEL_VERSION,
        }

    def get(self, *, company_id: int, report_id: str) -> Dict[str, Any] | None:
        row = (
            self.db.query(FactExecutiveReport)
            .filter(
                FactExecutiveReport.company_id == company_id,
                FactExecutiveReport.report_id == report_id,
            )
            .first()
        )
        if row is None:
            return None
        return {
            "report_id": row.report_id,
            "report_type": row.report_type,
            "period_start": str(row.period_start) if row.period_start else None,
            "period_end": str(row.period_end) if row.period_end else None,
            "status": row.status,
            "payload": _safe_json_loads(row.summary_json, {}),
            "artifact_markdown": row.artifact_markdown or "",
            "model_version": row.model_version,
            "created_at": str(row.created_at) if row.created_at else None,
        }
