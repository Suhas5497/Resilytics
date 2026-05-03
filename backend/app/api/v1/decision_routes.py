from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.database import get_db
from app.services.orchestration.decision_service import DecisionOrchestrator
from app.services.engines.forward_decision_engine import ScoreComponents
from app.services.kpi_engine import KPIEngine
from app.services.scoring_engine import ScoringEngine

router = APIRouter(prefix="/decision", tags=["Decision"])


def get_baseline_scores(company_id: int, db: Session) -> ScoreComponents:
    kpi = KPIEngine(db)
    scoring = ScoringEngine()

    snapshot = kpi.revenue_snapshot(company_id=company_id)
    total_orders = int(snapshot.get("total_orders", 0))
    if total_orders <= 0:
        raise ValueError("No sales data available. Ingest data before optimization.")

    growth_metrics = kpi.growth_metrics(company_id=company_id)
    top_products = kpi.top_products(company_id=company_id)
    geo_data = kpi.revenue_by_city(company_id=company_id)
    hourly_data = kpi.hourly_distribution(company_id=company_id)

    growth_score = scoring.growth_score(growth_metrics)
    stability_score = scoring.stability_score(hourly_data, growth_metrics)
    product_score = scoring.product_diversification_score(top_products)
    geo_score = scoring.geographic_score(geo_data)
    ops_score = scoring.operational_efficiency(hourly_data)

    concentration_risk = max(0.0, min(100.0, 100.0 - product_score))
    stress_resistance = max(0.0, min(100.0, (stability_score + ops_score) / 2.0))

    return ScoreComponents(
        growth=growth_score,
        stability=stability_score,
        concentration_risk=concentration_risk,
        geo=geo_score,
        ops=ops_score,
        stress_resistance=stress_resistance,
    )


@router.get("/optimize/simple")
def simple_optimization(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    try:
        baseline = get_baseline_scores(current_user.company_id, db)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    orchestrator = DecisionOrchestrator(baseline)

    result = orchestrator.run_simple_optimization()

    return {
        "meta": {"company_id": current_user.company_id},
        "data": result,
    }


@router.get("/optimize/elite")
def elite_optimization(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    try:
        baseline = get_baseline_scores(current_user.company_id, db)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    orchestrator = DecisionOrchestrator(baseline)

    result = orchestrator.run_elite_optimization()

    return {
        "meta": {"company_id": current_user.company_id},
        "data": result,
    }
