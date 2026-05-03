from typing import Dict, List

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import get_current_user, require_admin
from app.database import get_db
from app.security import require_internal_api_key
from app.services.engines.forward_decision_engine import (
    DecisionImpact,
    ScoreComponents,
)
from app.services.feature_store.canonical_schema import (
    CANONICAL_COLUMNS,
    NUMERIC_COLUMNS,
    REQUIRED_CANONICAL_COLUMNS,
    STRING_COLUMNS,
)
from app.services.feature_store.feature_builder import (
    ColumnMappingRegistry,
    CompanySchemaAdapter,
)
from app.services.intelligence.adaptive_weight_service import AdaptiveWeightService
from app.services.intelligence.decision_evaluation_service import (
    DecisionEvaluationService,
)
from app.services.intelligence.drift_service import DriftService
from app.services.intelligence.economic_context_service import EconomicContextService
from app.services.intelligence.forecast_service import ForecastService
from app.services.intelligence.hierarchical_risk_service import HierarchicalRiskService
from app.services.intelligence.intelligence_controller import (
    ControllerConfig,
    IntelligenceController,
)
from app.services.intelligence.narrative_service import NarrativeService
from app.services.intelligence.phase11_policy_engine import (
    Phase11PolicyConfig,
    Phase11PolicyEngine,
)
from app.services.intelligence.rdi_explain_service import RdiExplainService
from app.services.intelligence.scenario_ranking_service import (
    ScenarioRankingService,
)
from app.services.kpi_engine import KPIEngine
from app.services.scoring_engine import ScoringEngine
from app.services.simulation.simulation_calibration_service import SimulationCalibrationService

router = APIRouter(prefix="/intelligence", tags=["Intelligence"])


class FeatureMappingRequest(BaseModel):
    source_type: str = Field(default="csv", min_length=2, max_length=30)
    mapping: Dict[str, List[str]] = Field(default_factory=dict)


class DecisionEvaluationRequest(BaseModel):
    min_age_days: int = Field(default=7, ge=1, le=365)
    baseline_window_days: int = Field(default=7, ge=1, le=60)
    outcome_window_days: int = Field(default=7, ge=1, le=60)
    limit: int = Field(default=100, ge=1, le=1000)


class PolicyRunRequest(BaseModel):
    risk_aversion_lambda: float = Field(default=0.6, ge=0.0, le=5.0)
    min_confidence: float = Field(default=0.65, ge=0.0, le=1.0)
    max_downside_probability: float = Field(default=0.35, ge=0.0, le=1.0)
    top_k: int = Field(default=3, ge=1, le=10)
    iterations: int = Field(default=250, ge=50, le=5000)


class ScenarioImpactInput(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    delta_growth: float = 0.0
    delta_stability: float = 0.0
    delta_concentration: float = 0.0
    delta_geo: float = 0.0
    delta_ops: float = 0.0
    delta_stress: float = 0.0
    revenue_delta_percent: float = 0.0
    margin_delta: float = 0.0
    confidence: float = Field(default=0.8, ge=0.0, le=1.0)


class ScenarioRankRequest(BaseModel):
    impacts: List[ScenarioImpactInput] = Field(min_length=1, max_length=30)
    lambda_risk: float = Field(default=0.6, ge=0.0, le=5.0)
    iterations: int = Field(default=300, ge=50, le=5000)
    top_k: int = Field(default=3, ge=1, le=10)


class ControllerRunRequest(BaseModel):
    persist_drift: bool = False
    include_policy_preview: bool = True
    risk_aversion_lambda: float = Field(default=0.6, ge=0.0, le=5.0)
    min_confidence: float = Field(default=0.65, ge=0.0, le=1.0)
    max_downside_probability: float = Field(default=0.35, ge=0.0, le=1.0)
    top_k: int = Field(default=3, ge=1, le=10)
    iterations: int = Field(default=250, ge=50, le=5000)


def _build_baseline_scores(db: Session, company_id: int) -> ScoreComponents:
    kpi = KPIEngine(db)
    scoring = ScoringEngine()

    snapshot = kpi.revenue_snapshot(company_id=company_id)
    if int(snapshot.get("total_orders", 0)) <= 0:
        raise ValueError("No sales data available for scenario ranking.")

    growth_metrics = kpi.growth_metrics(company_id=company_id)
    top_products = kpi.top_products(company_id=company_id)
    geo_data = kpi.revenue_by_city(company_id=company_id)
    hourly_data = kpi.hourly_distribution(company_id=company_id)

    growth_score = scoring.growth_score(growth_metrics)
    stability_score = scoring.stability_score(hourly_data, growth_metrics)
    concentration_score = scoring.product_diversification_score(top_products)
    geo_score = scoring.geographic_score(geo_data)
    ops_score = scoring.operational_efficiency(hourly_data)

    return ScoreComponents(
        growth=growth_score,
        stability=stability_score,
        concentration_risk=max(0.0, min(100.0, 100.0 - concentration_score)),
        geo=geo_score,
        ops=ops_score,
        stress_resistance=max(0.0, min(100.0, (stability_score + ops_score) / 2.0)),
    )


@router.get("/feature-store/schema")
def feature_store_schema(source_type: str = Query(default="csv")):
    return {
        "canonical_columns": CANONICAL_COLUMNS,
        "required_columns": REQUIRED_CANONICAL_COLUMNS,
        "numeric_columns": NUMERIC_COLUMNS,
        "string_columns": STRING_COLUMNS,
        "default_mapping": ColumnMappingRegistry.get_default_mapping(source_type),
        "source_type": source_type,
    }


@router.post("/feature-store/register-mapping")
def register_feature_mapping(
    payload: FeatureMappingRequest,
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
    _auth: None = Depends(require_internal_api_key),
):
    if not payload.mapping:
        raise HTTPException(status_code=400, detail="Mapping payload cannot be empty.")

    CompanySchemaAdapter.register(
        company_id=current_user.company_id,
        source_type=payload.source_type,
        canonical_to_raw_mapping=payload.mapping,
        db=db,
    )
    return {
        "message": "Company feature mapping registered in adapter registry.",
        "company_id": current_user.company_id,
        "source_type": payload.source_type,
        "mapped_fields": sorted(payload.mapping.keys()),
    }


@router.post("/decision-feedback/evaluate")
def evaluate_decision_feedback(
    payload: DecisionEvaluationRequest,
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
    _auth: None = Depends(require_internal_api_key),
):
    service = DecisionEvaluationService(db)
    return service.evaluate_company(
        company_id=current_user.company_id,
        min_age_days=payload.min_age_days,
        baseline_window_days=payload.baseline_window_days,
        outcome_window_days=payload.outcome_window_days,
        limit=payload.limit,
    )


@router.get("/weights/current")
def current_adaptive_weights(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    kpi = KPIEngine(db)
    service = AdaptiveWeightService(db)
    return service.get_company_weights(
        company_id=current_user.company_id,
        growth_metrics=kpi.growth_metrics(company_id=current_user.company_id),
        top_products=kpi.top_products(company_id=current_user.company_id),
        geo_data=kpi.revenue_by_city(company_id=current_user.company_id),
        hourly_data=kpi.hourly_distribution(company_id=current_user.company_id),
        persist=False,
    )


@router.post("/weights/recompute")
def recompute_adaptive_weights(
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
    _auth: None = Depends(require_internal_api_key),
):
    kpi = KPIEngine(db)
    service = AdaptiveWeightService(db)
    return service.get_company_weights(
        company_id=current_user.company_id,
        growth_metrics=kpi.growth_metrics(company_id=current_user.company_id),
        top_products=kpi.top_products(company_id=current_user.company_id),
        geo_data=kpi.revenue_by_city(company_id=current_user.company_id),
        hourly_data=kpi.hourly_distribution(company_id=current_user.company_id),
        persist=True,
    )


@router.get("/rdi/explain")
def explain_rdi(
    finite_diff_step: float = Query(default=1.0, ge=0.1, le=10.0),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    service = RdiExplainService(db)
    return service.explain(company_id=current_user.company_id, finite_diff_step=finite_diff_step)


@router.get("/risk/hierarchical")
def hierarchical_risk(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return HierarchicalRiskService(KPIEngine(db)).compute(company_id=current_user.company_id)


@router.get("/drift/detect")
def detect_drift(
    alert_threshold: float = Query(default=45.0, ge=1.0, le=100.0),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    service = DriftService(db)
    return service.detect(
        company_id=current_user.company_id,
        persist=False,
        alert_threshold=alert_threshold,
    )


@router.post("/drift/run")
def run_drift_detection(
    alert_threshold: float = Query(default=45.0, ge=1.0, le=100.0),
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
    _auth: None = Depends(require_internal_api_key),
):
    service = DriftService(db)
    return service.detect(
        company_id=current_user.company_id,
        persist=True,
        alert_threshold=alert_threshold,
    )


@router.get("/forecast/3m")
def forecast_3m(
    horizon_days: int = Query(default=90, ge=30, le=180),
    simulations: int = Query(default=400, ge=100, le=5000),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    service = ForecastService(db)
    return service.forecast_3m(
        company_id=current_user.company_id,
        horizon_days=horizon_days,
        simulations=simulations,
    )


@router.get("/economic-context")
def economic_context(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    service = EconomicContextService(db)
    return service.benchmark(company_id=current_user.company_id)


@router.get("/narrative/brief")
def narrative_brief(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    risk = HierarchicalRiskService(KPIEngine(db)).compute(company_id=current_user.company_id)
    drift = DriftService(db).detect(company_id=current_user.company_id, persist=False)
    forecast = ForecastService(db).forecast_3m(company_id=current_user.company_id)
    explain = RdiExplainService(db).explain(company_id=current_user.company_id)
    return NarrativeService.generate(risk=risk, drift=drift, forecast=forecast, explain=explain)


@router.post("/scenario/rank")
def rank_scenarios(
    payload: ScenarioRankRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    try:
        baseline = _build_baseline_scores(db, current_user.company_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    calibration = SimulationCalibrationService(db).get_calibration(
        company_id=current_user.company_id,
        model_scope="scenario",
    )
    service = ScenarioRankingService(baseline=baseline, calibration=calibration)
    impacts = [
        DecisionImpact(
            name=item.name,
            delta_growth=item.delta_growth,
            delta_stability=item.delta_stability,
            delta_concentration=item.delta_concentration,
            delta_geo=item.delta_geo,
            delta_ops=item.delta_ops,
            delta_stress=item.delta_stress,
            revenue_delta_percent=item.revenue_delta_percent,
            margin_delta=item.margin_delta,
            confidence=item.confidence,
        )
        for item in payload.impacts
    ]
    return service.rank(
        impacts=impacts,
        lambda_risk=payload.lambda_risk,
        iterations=payload.iterations,
        top_k=payload.top_k,
    )


@router.get("/controller/preview")
def controller_preview(
    include_policy_preview: bool = Query(default=True),
    risk_aversion_lambda: float = Query(default=0.6, ge=0.0, le=5.0),
    min_confidence: float = Query(default=0.65, ge=0.0, le=1.0),
    max_downside_probability: float = Query(default=0.35, ge=0.0, le=1.0),
    top_k: int = Query(default=3, ge=1, le=10),
    iterations: int = Query(default=250, ge=50, le=5000),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    controller = IntelligenceController(db)
    try:
        return controller.run(
            company_id=current_user.company_id,
            config=ControllerConfig(
                persist_drift=False,
                include_policy_preview=include_policy_preview,
                risk_aversion_lambda=risk_aversion_lambda,
                min_confidence=min_confidence,
                max_downside_probability=max_downside_probability,
                top_k=top_k,
                iterations=iterations,
            ),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/controller/run")
def controller_run(
    payload: ControllerRunRequest,
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
    _auth: None = Depends(require_internal_api_key),
):
    controller = IntelligenceController(db)
    try:
        return controller.run(
            company_id=current_user.company_id,
            config=ControllerConfig(
                persist_drift=payload.persist_drift,
                include_policy_preview=payload.include_policy_preview,
                risk_aversion_lambda=payload.risk_aversion_lambda,
                min_confidence=payload.min_confidence,
                max_downside_probability=payload.max_downside_probability,
                top_k=payload.top_k,
                iterations=payload.iterations,
            ),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/policy/preview")
def preview_policy(
    risk_aversion_lambda: float = Query(default=0.6, ge=0.0, le=5.0),
    min_confidence: float = Query(default=0.65, ge=0.0, le=1.0),
    max_downside_probability: float = Query(default=0.35, ge=0.0, le=1.0),
    top_k: int = Query(default=3, ge=1, le=10),
    iterations: int = Query(default=250, ge=50, le=5000),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    config = Phase11PolicyConfig(
        risk_aversion_lambda=risk_aversion_lambda,
        min_confidence=min_confidence,
        max_downside_probability=max_downside_probability,
        top_k=top_k,
        iterations=iterations,
    )
    engine = Phase11PolicyEngine(db=db, company_id=current_user.company_id, config=config)
    try:
        return engine.recommend(persist=False)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/policy/run")
def run_policy(
    payload: PolicyRunRequest,
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
    _auth: None = Depends(require_internal_api_key),
):
    config = Phase11PolicyConfig(
        risk_aversion_lambda=payload.risk_aversion_lambda,
        min_confidence=payload.min_confidence,
        max_downside_probability=payload.max_downside_probability,
        top_k=payload.top_k,
        iterations=payload.iterations,
    )
    engine = Phase11PolicyEngine(db=db, company_id=current_user.company_id, config=config)
    try:
        return engine.recommend(persist=True)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
