from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any, Literal, cast

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import get_current_user, require_admin
from app.database import get_db
from app.models.fact_daily_revenue import FactDailyRevenue
from app.models.fact_kpi_snapshot import FactKpiSnapshot
from app.modules.decisions.service import DecisionsModuleService
from app.modules.drift.service import DriftModuleService
from app.modules.forecasting.service import ForecastingModuleService
from app.modules.intelligence.service import IntelligenceModuleService
from app.modules.subscription.service import SubscriptionModuleService
from app.security import require_internal_api_key
from app.services.alerting.alert_service import AlertService
from app.services.intelligence.decision_evaluation_service import DecisionEvaluationService
from app.services.intelligence.phase11_policy_engine import (
    Phase11PolicyConfig,
    Phase11PolicyEngine,
)
from app.services.intelligence.provenance_service import ProvenanceService
from app.services.intelligence.tenant_data_state_service import TenantDataStateService
from app.services.kpi_engine import KPIEngine

router = APIRouter(prefix="/dashboard", tags=["Dashboard"])


class SubscriptionUpdatePayload(BaseModel):
    subscription_plan: Literal["starter", "professional", "advanced", "enterprise"]
    subscription_status: Literal["active", "trial", "paused", "cancelled"] = Field(default="active")


class PolicyRunPayload(BaseModel):
    risk_aversion_lambda: float = Field(default=0.6, ge=0.0, le=5.0)
    min_confidence: float = Field(default=0.65, ge=0.0, le=1.0)
    max_downside_probability: float = Field(default=0.35, ge=0.0, le=1.0)
    top_k: int = Field(default=3, ge=1, le=10)
    iterations: int = Field(default=250, ge=50, le=5000)


class LearningLoopEvaluatePayload(BaseModel):
    min_age_days: int = Field(default=7, ge=1, le=120)
    baseline_window_days: int = Field(default=7, ge=3, le=60)
    outcome_window_days: int = Field(default=7, ge=3, le=60)
    limit: int = Field(default=100, ge=1, le=1000)


class AlertRulePayload(BaseModel):
    id: int | None = Field(default=None, ge=1)
    name: str = Field(min_length=3, max_length=120)
    metric_key: str = Field(min_length=3, max_length=80)
    operator: str = Field(pattern="^(>|>=|<|<=|==|!=)$")
    threshold_value: float = Field()
    severity: str = Field(default="warning", pattern="^(info|warning|critical)$")
    enabled: bool = Field(default=True)


class AlertEventStatusPayload(BaseModel):
    status: str = Field(default="acknowledged", pattern="^(open|acknowledged|resolved)$")


class DecisionStatusUpdatePayload(BaseModel):
    status: str = Field(default="in_review", pattern="^(recommended|in_review|approved|rejected|implemented)$")
    note: str | None = Field(default=None, max_length=500)


class DashboardScope(BaseModel):
    scope_company: Literal["current-tenant", "portfolio-rollup", "sandbox-tenant"] = Field(default="current-tenant")
    scope_snapshot_index: int = Field(default=100, ge=0, le=100)
    scope_compare_to_last_snapshot: bool = Field(default=False)
    scope_multi_quarter_overlay: bool = Field(default=False)


DASHBOARD_CONTRACT_VERSION = "2026-03-dashboard-v3"


@dataclass
class ScopeComputationContext:
    anchor_date: date | None
    available_snapshot_count: int
    anchor_snapshot: FactKpiSnapshot | None
    latest_snapshot: FactKpiSnapshot | None
    previous_snapshot: FactKpiSnapshot | None


def parse_dashboard_scope(
    scope_company: str = Query(default="current-tenant"),
    scope_snapshot_index: int = Query(default=100, ge=0, le=100),
    scope_compare_to_last_snapshot: bool = Query(default=False),
    scope_multi_quarter_overlay: bool = Query(default=False),
) -> DashboardScope:
    normalized_company = scope_company.strip().lower()
    allowed_companies = {"current-tenant", "portfolio-rollup", "sandbox-tenant"}
    if normalized_company not in allowed_companies:
        allowed = ", ".join(sorted(allowed_companies))
        raise HTTPException(status_code=400, detail=f"scope_company must be one of: {allowed}.")

    return DashboardScope(
        scope_company=cast(Literal["current-tenant", "portfolio-rollup", "sandbox-tenant"], normalized_company),
        scope_snapshot_index=scope_snapshot_index,
        scope_compare_to_last_snapshot=scope_compare_to_last_snapshot,
        scope_multi_quarter_overlay=scope_multi_quarter_overlay,
    )


def _scope_index_to_position(length: int, scope_snapshot_index: int) -> int:
    if length <= 1:
        return 0
    ratio = max(0, min(100, int(scope_snapshot_index))) / 100.0
    return int(round((length - 1) * ratio))


def resolve_scope_context(
    db: Session,
    company_id: int,
    scope: DashboardScope,
) -> ScopeComputationContext:
    snapshots = (
        db.query(FactKpiSnapshot)
        .filter(FactKpiSnapshot.company_id == company_id)
        .order_by(FactKpiSnapshot.snapshot_date.asc(), FactKpiSnapshot.id.asc())
        .all()
    )

    anchor_snapshot: FactKpiSnapshot | None = None
    latest_snapshot: FactKpiSnapshot | None = snapshots[-1] if snapshots else None
    previous_snapshot: FactKpiSnapshot | None = snapshots[-2] if len(snapshots) >= 2 else None
    anchor_date: date | None = None

    if snapshots:
        anchor_position = _scope_index_to_position(len(snapshots), scope.scope_snapshot_index)
        anchor_snapshot = snapshots[anchor_position]
        anchor_date = anchor_snapshot.snapshot_date
    else:
        daily_dates = [
            row[0]
            for row in (
                db.query(FactDailyRevenue.date)
                .filter(FactDailyRevenue.company_id == company_id)
                .order_by(FactDailyRevenue.date.asc())
                .all()
            )
            if row and row[0] is not None
        ]
        if daily_dates:
            anchor_position = _scope_index_to_position(len(daily_dates), scope.scope_snapshot_index)
            anchor_date = daily_dates[anchor_position]

    return ScopeComputationContext(
        anchor_date=anchor_date,
        available_snapshot_count=len(snapshots),
        anchor_snapshot=anchor_snapshot,
        latest_snapshot=latest_snapshot,
        previous_snapshot=previous_snapshot,
    )


def _safe_float(value: Any) -> float:
    try:
        return float(value or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _safe_int(value: Any) -> int | None:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None
    return parsed


def _parse_iso_date(value: Any) -> date | None:
    if not isinstance(value, str):
        return None
    raw = value.strip()
    if not raw:
        return None
    if len(raw) >= 10:
        try:
            return date.fromisoformat(raw[:10])
        except ValueError:
            return None
    return None


def _quarter_key(year: int, month: int) -> str:
    quarter = ((month - 1) // 3) + 1
    return f"{year}-Q{quarter}"


def _build_snapshot_comparison(context: ScopeComputationContext) -> dict:
    anchor = context.anchor_snapshot
    latest = context.latest_snapshot
    if anchor is None or latest is None:
        return {
            "enabled": True,
            "message": "Insufficient KPI snapshots for snapshot comparison.",
        }

    if anchor.id == latest.id:
        compare = context.previous_snapshot
        mode = "latest_vs_previous"
    else:
        compare = latest
        mode = "anchor_vs_latest"

    if compare is None:
        return {
            "enabled": True,
            "message": "Need at least two KPI snapshots for comparison deltas.",
        }

    deltas = {
        "delta_growth_score": round(_safe_float(anchor.growth_score) - _safe_float(compare.growth_score), 4),
        "delta_stability_score": round(_safe_float(anchor.stability_score) - _safe_float(compare.stability_score), 4),
        "delta_concentration_score": round(
            _safe_float(anchor.concentration_score) - _safe_float(compare.concentration_score), 4
        ),
        "delta_geo_score": round(_safe_float(anchor.geo_score) - _safe_float(compare.geo_score), 4),
        "delta_ops_score": round(_safe_float(anchor.ops_score) - _safe_float(compare.ops_score), 4),
        "delta_rdi_score": round(_safe_float(anchor.rdi_score) - _safe_float(compare.rdi_score), 4),
        "delta_confidence_score": round(
            _safe_float(anchor.confidence_score) - _safe_float(compare.confidence_score), 4
        ),
    }
    return {
        "enabled": True,
        "mode": mode,
        "anchor_snapshot_date": str(anchor.snapshot_date),
        "compare_snapshot_date": str(compare.snapshot_date),
        "anchor_model_version": anchor.model_version,
        "compare_model_version": compare.model_version,
        # True when anchor and compare snapshots were computed under different
        # RDI model versions (e.g. spanning a formula change) — deltas in this
        # case reflect a methodology change, not real business movement.
        "version_mismatch": anchor.model_version != compare.model_version,
        "anchor_rdi_score": round(_safe_float(anchor.rdi_score), 4),
        "compare_rdi_score": round(_safe_float(compare.rdi_score), 4),
        "deltas": deltas,
    }


def _build_monthly_overlay(points: list[dict[str, Any]]) -> dict | None:
    quarter_totals: dict[str, dict[str, Any]] = {}
    month_profile: dict[int, dict[str, float]] = {
        1: {"revenue_total": 0.0, "orders_total": 0.0, "count": 0.0},
        2: {"revenue_total": 0.0, "orders_total": 0.0, "count": 0.0},
        3: {"revenue_total": 0.0, "orders_total": 0.0, "count": 0.0},
    }

    for row in points:
        year = _safe_int(row.get("year"))
        month = _safe_int(row.get("month"))
        if year is None or month is None or month < 1 or month > 12:
            continue

        revenue = _safe_float(row.get("revenue"))
        orders = _safe_float(row.get("orders"))
        growth_rate = row.get("growth_rate")
        month_in_quarter = ((month - 1) % 3) + 1
        quarter = _quarter_key(year, month)

        entry = quarter_totals.setdefault(
            quarter,
            {
                "quarter": quarter,
                "revenue_total": 0.0,
                "orders_total": 0.0,
                "months_covered": 0,
                "growth_sum": 0.0,
                "growth_points": 0,
            },
        )
        entry["revenue_total"] += revenue
        entry["orders_total"] += orders
        entry["months_covered"] += 1

        if isinstance(growth_rate, (int, float)):
            entry["growth_sum"] += float(growth_rate)
            entry["growth_points"] += 1

        month_profile_entry = month_profile[month_in_quarter]
        month_profile_entry["revenue_total"] += revenue
        month_profile_entry["orders_total"] += orders
        month_profile_entry["count"] += 1.0

    if not quarter_totals:
        return None

    ordered_quarters = []
    for key in sorted(quarter_totals.keys()):
        item = quarter_totals[key]
        growth_points = int(item["growth_points"])
        ordered_quarters.append(
            {
                "quarter": item["quarter"],
                "revenue_total": round(_safe_float(item["revenue_total"]), 2),
                "orders_total": round(_safe_float(item["orders_total"]), 2),
                "months_covered": int(item["months_covered"]),
                "average_growth_rate": round(item["growth_sum"] / growth_points, 4) if growth_points > 0 else None,
            }
        )

    profile = []
    for month_index in [1, 2, 3]:
        item = month_profile[month_index]
        count = _safe_float(item["count"])
        profile.append(
            {
                "month_in_quarter": month_index,
                "average_revenue": round(item["revenue_total"] / count, 2) if count > 0 else 0.0,
                "average_orders": round(item["orders_total"] / count, 2) if count > 0 else 0.0,
            }
        )

    return {
        "quarterly_totals": ordered_quarters,
        "average_month_profile": profile,
        "source_points": len(points),
    }


def _build_projection_overlay(points: list[dict[str, Any]]) -> dict | None:
    quarter_totals: dict[str, float] = {}
    for row in points:
        year = _safe_int(row.get("year"))
        month = _safe_int(row.get("month"))
        if year is None or month is None or month < 1 or month > 12:
            continue
        quarter = _quarter_key(year, month)
        quarter_totals[quarter] = quarter_totals.get(quarter, 0.0) + _safe_float(row.get("expected_revenue"))

    if not quarter_totals:
        return None

    return {
        "quarterly_expected_revenue": [
            {
                "quarter": quarter,
                "expected_revenue_total": round(_safe_float(total), 2),
            }
            for quarter, total in sorted(quarter_totals.items())
        ],
        "source_points": len(points),
    }


def _build_rdi_overlay(points: list[dict[str, Any]]) -> dict | None:
    quarter_groups: dict[str, dict[str, float]] = {}
    for row in points:
        snapshot_date = _parse_iso_date(row.get("snapshot_date"))
        if snapshot_date is None:
            continue
        quarter = _quarter_key(snapshot_date.year, snapshot_date.month)
        entry = quarter_groups.setdefault(quarter, {"sum": 0.0, "count": 0.0})
        entry["sum"] += _safe_float(row.get("rdi_score"))
        entry["count"] += 1.0

    if not quarter_groups:
        return None

    return {
        "quarterly_average_rdi": [
            {
                "quarter": quarter,
                "average_rdi_score": round(entry["sum"] / entry["count"], 4) if entry["count"] > 0 else 0.0,
                "snapshot_count": int(entry["count"]),
            }
            for quarter, entry in sorted(quarter_groups.items())
        ],
        "source_points": len(points),
    }


def _collect_overlay_sections(payload: dict[str, Any]) -> dict[str, Any]:
    overlays: dict[str, Any] = {}

    monthly_trend = payload.get("monthly_trend")
    if isinstance(monthly_trend, list):
        monthly_points = [row for row in monthly_trend if isinstance(row, dict)]
        monthly_overlay = _build_monthly_overlay(monthly_points)
        if monthly_overlay is not None:
            overlays["monthly_trend"] = monthly_overlay

    forecast_3m = payload.get("forecast_3m")
    if isinstance(forecast_3m, dict):
        projection = forecast_3m.get("projection_3m")
        if isinstance(projection, list):
            projection_points = [row for row in projection if isinstance(row, dict)]
            projection_overlay = _build_projection_overlay(projection_points)
            if projection_overlay is not None:
                overlays["forecast_projection"] = projection_overlay

    rdi_history = payload.get("rdi_history")
    if isinstance(rdi_history, list):
        rdi_points = [row for row in rdi_history if isinstance(row, dict)]
        rdi_overlay = _build_rdi_overlay(rdi_points)
        if rdi_overlay is not None:
            overlays["rdi_history"] = rdi_overlay

    executive = payload.get("executive")
    if isinstance(executive, dict):
        executive_overlays = _collect_overlay_sections(executive)
        if executive_overlays:
            overlays["executive"] = executive_overlays

    return overlays


def _apply_comparison_deltas(payload: dict[str, Any], comparison: dict[str, Any]) -> None:
    deltas = comparison.get("deltas")
    if not isinstance(deltas, dict):
        return

    def apply_to_explain(explain_payload: dict[str, Any]) -> None:
        explain_payload["snapshot_deltas"] = {
            "latest_snapshot_date": comparison.get("anchor_snapshot_date"),
            "previous_snapshot_date": comparison.get("compare_snapshot_date"),
            **deltas,
        }

    if isinstance(payload.get("explain"), dict):
        apply_to_explain(payload["explain"])
    if isinstance(payload.get("rdi_explain"), dict):
        apply_to_explain(payload["rdi_explain"])
    if isinstance(payload.get("executive"), dict) and isinstance(payload["executive"].get("explain"), dict):
        apply_to_explain(payload["executive"]["explain"])


def apply_scope_semantics(
    payload: object,
    *,
    scope: DashboardScope,
    context: ScopeComputationContext,
) -> object:
    if not isinstance(payload, dict):
        return payload

    scope_context = {
        "anchor_date": str(context.anchor_date) if context.anchor_date is not None else None,
        "snapshot_index_percent": scope.scope_snapshot_index,
        "available_snapshot_count": context.available_snapshot_count,
        "anchor_snapshot_date": (
            str(context.anchor_snapshot.snapshot_date) if context.anchor_snapshot is not None else None
        ),
        "latest_snapshot_date": (
            str(context.latest_snapshot.snapshot_date) if context.latest_snapshot is not None else None
        ),
    }
    payload["scope_context"] = scope_context

    if scope.scope_compare_to_last_snapshot:
        comparison = _build_snapshot_comparison(context)
        payload["scope_comparison"] = comparison
        _apply_comparison_deltas(payload, comparison)

    if scope.scope_multi_quarter_overlay:
        overlays = _collect_overlay_sections(payload)
        payload["scope_overlay"] = overlays or {
            "message": "No compatible monthly, projection, or snapshot series found for multi-quarter overlay."
        }

    return payload


def with_scoped_dashboard_contract(
    payload: object,
    *,
    scope: DashboardScope,
    context: ScopeComputationContext,
    data_state_meta: dict | None = None,
) -> dict:
    return with_dashboard_contract(
        apply_scope_semantics(payload, scope=scope, context=context),
        scope=scope,
        data_state_meta=data_state_meta,
    )


def with_dashboard_contract(payload: object, *, scope: DashboardScope, data_state_meta: dict | None = None) -> dict:
    base = payload if isinstance(payload, dict) else {"data": payload}
    return {
        **base,
        "contract_version": DASHBOARD_CONTRACT_VERSION,
        "scope_echo": scope.model_dump(),
        **(data_state_meta or {}),
    }


def evaluate_dashboard_data_state(db: Session, *, company_id: int, module_key: str) -> dict:
    return TenantDataStateService(db).evaluate(company_id=company_id, module_key=module_key)


def build_dashboard_response(
    *,
    db: Session,
    company_id: int,
    module_key: str,
    scope: DashboardScope,
    context: ScopeComputationContext,
    payload_factory,
) -> dict:
    data_state_meta = evaluate_dashboard_data_state(db, company_id=company_id, module_key=module_key)
    payload = {} if data_state_meta.get("is_blocking_data_state") else payload_factory()
    if isinstance(payload, dict):
        payload = ProvenanceService.attach(
            payload=payload,
            module_key=module_key,
            data_state_meta=data_state_meta,
        )
    return with_scoped_dashboard_contract(
        payload,
        scope=scope,
        context=context,
        data_state_meta=data_state_meta,
    )


@router.get("/overview")
def dashboard_overview(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    scope: DashboardScope = Depends(parse_dashboard_scope),
):
    context = resolve_scope_context(db, current_user.company_id, scope)
    return build_dashboard_response(
        db=db,
        company_id=current_user.company_id,
        module_key="executive",
        scope=scope,
        context=context,
        payload_factory=lambda: IntelligenceModuleService(db, current_user.company_id).overview(as_of_date=context.anchor_date),
    )


@router.get("/structural-risk")
def structural_risk(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    scope: DashboardScope = Depends(parse_dashboard_scope),
):
    context = resolve_scope_context(db, current_user.company_id, scope)
    return build_dashboard_response(
        db=db,
        company_id=current_user.company_id,
        module_key="risk",
        scope=scope,
        context=context,
        payload_factory=lambda: IntelligenceModuleService(db, current_user.company_id).structural_risk(as_of_date=context.anchor_date),
    )


@router.get("/growth-engine")
def growth_engine(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    scope: DashboardScope = Depends(parse_dashboard_scope),
):
    context = resolve_scope_context(db, current_user.company_id, scope)
    return build_dashboard_response(
        db=db,
        company_id=current_user.company_id,
        module_key="growth",
        scope=scope,
        context=context,
        payload_factory=lambda: ForecastingModuleService(db, current_user.company_id).growth_engine(as_of_date=context.anchor_date),
    )


@router.get("/concentration-exposure")
def concentration_exposure(
    top_n_products: int = Query(default=10, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    scope: DashboardScope = Depends(parse_dashboard_scope),
):
    context = resolve_scope_context(db, current_user.company_id, scope)
    kpi = KPIEngine(db)
    payload = {
        "products": kpi.top_products(
            company_id=current_user.company_id,
            limit=top_n_products,
            as_of_date=context.anchor_date,
        ),
        "geography": kpi.revenue_by_city(company_id=current_user.company_id, as_of_date=context.anchor_date),
    }
    return with_scoped_dashboard_contract(payload, scope=scope, context=context)


@router.get("/operational-stability")
def operational_stability(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    scope: DashboardScope = Depends(parse_dashboard_scope),
):
    context = resolve_scope_context(db, current_user.company_id, scope)
    kpi = KPIEngine(db)
    payload = {
        "hourly_distribution": kpi.hourly_distribution(
            company_id=current_user.company_id,
            as_of_date=context.anchor_date,
        ),
        "growth_metrics": kpi.growth_metrics(company_id=current_user.company_id, as_of_date=context.anchor_date),
    }
    return with_scoped_dashboard_contract(payload, scope=scope, context=context)


@router.get("/strategic-decisions")
def strategic_decisions(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    scope: DashboardScope = Depends(parse_dashboard_scope),
):
    context = resolve_scope_context(db, current_user.company_id, scope)
    return build_dashboard_response(
        db=db,
        company_id=current_user.company_id,
        module_key="decisions",
        scope=scope,
        context=context,
        payload_factory=lambda: DecisionsModuleService(db, current_user.company_id).strategic_decisions_hub(),
    )


@router.get("/decisions/approvals")
def decision_approval_queue(
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return {
        "items": DecisionsModuleService(db, current_user.company_id).approval_queue(limit=limit),
    }


@router.patch("/decisions/{decision_id}/status")
def update_decision_status(
    decision_id: int,
    payload: DecisionStatusUpdatePayload,
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
):
    try:
        return DecisionsModuleService(db, current_user.company_id).update_decision_status(
            decision_id=decision_id,
            status=payload.status,
            note=payload.note,
            actor_email=getattr(current_user, "email", None),
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/strategic-decisions/policy-run")
def strategic_decisions_policy_run(
    payload: PolicyRunPayload,
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
    _auth: None = Depends(require_internal_api_key),
    scope: DashboardScope = Depends(parse_dashboard_scope),
):
    context = resolve_scope_context(db, current_user.company_id, scope)
    engine = Phase11PolicyEngine(
        db=db,
        company_id=current_user.company_id,
        config=Phase11PolicyConfig(
            risk_aversion_lambda=payload.risk_aversion_lambda,
            min_confidence=payload.min_confidence,
            max_downside_probability=payload.max_downside_probability,
            top_k=payload.top_k,
            iterations=payload.iterations,
        ),
    )
    try:
        payload = engine.recommend(persist=True)
        return with_scoped_dashboard_contract(payload, scope=scope, context=context)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/drift-monitor")
def drift_monitor(
    alert_threshold: float = Query(default=45.0, ge=1.0, le=100.0),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    scope: DashboardScope = Depends(parse_dashboard_scope),
):
    context = resolve_scope_context(db, current_user.company_id, scope)
    return build_dashboard_response(
        db=db,
        company_id=current_user.company_id,
        module_key="drift",
        scope=scope,
        context=context,
        payload_factory=lambda: DriftModuleService(db, current_user.company_id).drift_monitor(
            alert_threshold=alert_threshold,
            as_of_date=context.anchor_date,
        ),
    )


@router.get("/forecasting")
def forecasting(
    horizon_days: int = Query(default=90, ge=30, le=180),
    simulations: int = Query(default=400, ge=100, le=5000),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    scope: DashboardScope = Depends(parse_dashboard_scope),
):
    context = resolve_scope_context(db, current_user.company_id, scope)
    return build_dashboard_response(
        db=db,
        company_id=current_user.company_id,
        module_key="simulation",
        scope=scope,
        context=context,
        payload_factory=lambda: ForecastingModuleService(db, current_user.company_id).forecasting_dashboard(
            horizon_days=horizon_days,
            simulations=simulations,
            as_of_date=context.anchor_date,
        ),
    )


@router.get("/executive-reports")
def executive_reports(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    scope: DashboardScope = Depends(parse_dashboard_scope),
):
    context = resolve_scope_context(db, current_user.company_id, scope)
    return build_dashboard_response(
        db=db,
        company_id=current_user.company_id,
        module_key="executive_reports",
        scope=scope,
        context=context,
        payload_factory=lambda: IntelligenceModuleService(db, current_user.company_id).executive_report(as_of_date=context.anchor_date),
    )


@router.get("/executive")
def executive_alias(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    scope: DashboardScope = Depends(parse_dashboard_scope),
):
    context = resolve_scope_context(db, current_user.company_id, scope)
    return build_dashboard_response(
        db=db,
        company_id=current_user.company_id,
        module_key="executive",
        scope=scope,
        context=context,
        payload_factory=lambda: IntelligenceModuleService(db, current_user.company_id).executive_report(as_of_date=context.anchor_date),
    )


@router.get("/risk")
def risk_alias(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    scope: DashboardScope = Depends(parse_dashboard_scope),
):
    context = resolve_scope_context(db, current_user.company_id, scope)
    return build_dashboard_response(
        db=db,
        company_id=current_user.company_id,
        module_key="risk",
        scope=scope,
        context=context,
        payload_factory=lambda: IntelligenceModuleService(db, current_user.company_id).structural_risk(as_of_date=context.anchor_date),
    )


@router.get("/growth")
def growth_alias(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    scope: DashboardScope = Depends(parse_dashboard_scope),
):
    context = resolve_scope_context(db, current_user.company_id, scope)
    return build_dashboard_response(
        db=db,
        company_id=current_user.company_id,
        module_key="growth",
        scope=scope,
        context=context,
        payload_factory=lambda: ForecastingModuleService(db, current_user.company_id).growth_engine(as_of_date=context.anchor_date),
    )


@router.get("/simulation")
def simulation_alias(
    horizon_days: int = Query(default=90, ge=30, le=180),
    simulations: int = Query(default=400, ge=100, le=5000),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    scope: DashboardScope = Depends(parse_dashboard_scope),
):
    context = resolve_scope_context(db, current_user.company_id, scope)
    return build_dashboard_response(
        db=db,
        company_id=current_user.company_id,
        module_key="simulation",
        scope=scope,
        context=context,
        payload_factory=lambda: ForecastingModuleService(db, current_user.company_id).forecasting_dashboard(
            horizon_days=horizon_days,
            simulations=simulations,
            as_of_date=context.anchor_date,
        ),
    )


@router.get("/drift")
def drift_alias(
    alert_threshold: float = Query(default=45.0, ge=1.0, le=100.0),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    scope: DashboardScope = Depends(parse_dashboard_scope),
):
    context = resolve_scope_context(db, current_user.company_id, scope)
    return build_dashboard_response(
        db=db,
        company_id=current_user.company_id,
        module_key="drift",
        scope=scope,
        context=context,
        payload_factory=lambda: DriftModuleService(db, current_user.company_id).drift_monitor(
            alert_threshold=alert_threshold,
            as_of_date=context.anchor_date,
        ),
    )


@router.get("/decisions")
def decisions_alias(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    scope: DashboardScope = Depends(parse_dashboard_scope),
):
    context = resolve_scope_context(db, current_user.company_id, scope)
    return build_dashboard_response(
        db=db,
        company_id=current_user.company_id,
        module_key="decisions",
        scope=scope,
        context=context,
        payload_factory=lambda: DecisionsModuleService(db, current_user.company_id).strategic_decisions_hub(),
    )


@router.post("/decisions/learning-loop/evaluate")
def decisions_learning_loop_evaluate(
    payload: LearningLoopEvaluatePayload,
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
    _auth: None = Depends(require_internal_api_key),
    scope: DashboardScope = Depends(parse_dashboard_scope),
):
    context = resolve_scope_context(db, current_user.company_id, scope)
    result = DecisionEvaluationService(db).evaluate_company(
        company_id=current_user.company_id,
        min_age_days=payload.min_age_days,
        baseline_window_days=payload.baseline_window_days,
        outcome_window_days=payload.outcome_window_days,
        limit=payload.limit,
    )
    return with_scoped_dashboard_contract(result, scope=scope, context=context)


@router.get("/subscription")
def get_subscription(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    scope: DashboardScope = Depends(parse_dashboard_scope),
):
    context = resolve_scope_context(db, current_user.company_id, scope)
    payload = SubscriptionModuleService(db, current_user.company_id).get_subscription()
    return with_scoped_dashboard_contract(payload, scope=scope, context=context)


@router.post("/subscription")
def update_subscription(
    payload: SubscriptionUpdatePayload,
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
    _auth: None = Depends(require_internal_api_key),
    scope: DashboardScope = Depends(parse_dashboard_scope),
):
    context = resolve_scope_context(db, current_user.company_id, scope)
    try:
        result = SubscriptionModuleService(db, current_user.company_id).update_subscription(
            plan=payload.subscription_plan,
            status=payload.subscription_status,
        )
        return with_scoped_dashboard_contract(result, scope=scope, context=context)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/alerts/rules")
def list_alert_rules(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    scope: DashboardScope = Depends(parse_dashboard_scope),
):
    context = resolve_scope_context(db, current_user.company_id, scope)
    payload = {
        "company_id": current_user.company_id,
        "items": AlertService(db).list_rules(company_id=current_user.company_id),
    }
    return with_scoped_dashboard_contract(payload, scope=scope, context=context)


@router.post("/alerts/rules")
def upsert_alert_rule(
    payload: AlertRulePayload,
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
    scope: DashboardScope = Depends(parse_dashboard_scope),
):
    context = resolve_scope_context(db, current_user.company_id, scope)
    item = AlertService(db).upsert_rule(
        company_id=current_user.company_id,
        user_id=current_user.id,
        rule_id=payload.id,
        name=payload.name,
        metric_key=payload.metric_key,
        operator=payload.operator,
        threshold_value=payload.threshold_value,
        severity=payload.severity,
        enabled=payload.enabled,
    )
    payload_out = {"company_id": current_user.company_id, "rule": item}
    return with_scoped_dashboard_contract(payload_out, scope=scope, context=context)


@router.post("/alerts/evaluate")
def evaluate_alerts(
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
    scope: DashboardScope = Depends(parse_dashboard_scope),
):
    context = resolve_scope_context(db, current_user.company_id, scope)
    payload = AlertService(db).evaluate_rules(company_id=current_user.company_id, user_id=current_user.id)
    return with_scoped_dashboard_contract(payload, scope=scope, context=context)


@router.get("/alerts/events")
def list_alert_events(
    status: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    scope: DashboardScope = Depends(parse_dashboard_scope),
):
    context = resolve_scope_context(db, current_user.company_id, scope)
    payload = {
        "company_id": current_user.company_id,
        "items": AlertService(db).list_events(
            company_id=current_user.company_id,
            status=status,
            limit=limit,
        ),
    }
    return with_scoped_dashboard_contract(payload, scope=scope, context=context)


@router.patch("/alerts/events/{event_id}")
def update_alert_event_status(
    event_id: int,
    payload: AlertEventStatusPayload,
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
    scope: DashboardScope = Depends(parse_dashboard_scope),
):
    context = resolve_scope_context(db, current_user.company_id, scope)
    updated = AlertService(db).update_event_status(
        company_id=current_user.company_id,
        event_id=event_id,
        status=payload.status,
        user_id=current_user.id,
    )
    if updated is None:
        raise HTTPException(status_code=404, detail="Alert event not found.")
    payload_out = {"company_id": current_user.company_id, "event": updated}
    return with_scoped_dashboard_contract(payload_out, scope=scope, context=context)


@router.get("/executive-summary")
def executive_summary(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    scope: DashboardScope = Depends(parse_dashboard_scope),
):
    context = resolve_scope_context(db, current_user.company_id, scope)
    return build_dashboard_response(
        db=db,
        company_id=current_user.company_id,
        module_key="executive_reports",
        scope=scope,
        context=context,
        payload_factory=lambda: {
            "company_id": current_user.company_id,
            "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "executive": IntelligenceModuleService(db, current_user.company_id).executive_report(as_of_date=context.anchor_date),
            "open_alerts": AlertService(db).list_events(company_id=current_user.company_id, status="open", limit=10),
        },
    )
