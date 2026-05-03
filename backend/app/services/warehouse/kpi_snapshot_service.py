from sqlalchemy.orm import Session
from datetime import date
from sqlalchemy.exc import IntegrityError

from app.models.fact_kpi_snapshot import FactKpiSnapshot
from app.services.intelligence.adaptive_weight_service import AdaptiveWeightService
from app.services.kpi_engine import KPIEngine
from app.services.scoring_engine import ScoringEngine


MODEL_VERSION = "RDI_v2_adaptive"


def generate_kpi_snapshot(db: Session, company_id: int):

    kpi_engine = KPIEngine(db)
    scoring = ScoringEngine()
    weight_service = AdaptiveWeightService(db)

    # -----------------------------
    # Gather KPI Data
    # -----------------------------
    snapshot = kpi_engine.revenue_snapshot(company_id=company_id)
    monthly_data = kpi_engine.monthly_trend(company_id=company_id)
    growth_metrics = kpi_engine.growth_metrics(company_id=company_id)
    top_products = kpi_engine.top_products(company_id=company_id)
    geo_data = kpi_engine.revenue_by_city(company_id=company_id)
    hourly_data = kpi_engine.hourly_distribution(company_id=company_id)
    adaptive_weights = weight_service.get_company_weights(
        company_id=company_id,
        growth_metrics=growth_metrics,
        top_products=top_products,
        geo_data=geo_data,
        hourly_data=hourly_data,
        persist=True,
    )

    # -----------------------------
    # Compute Component Scores
    # -----------------------------
    growth_score = scoring.growth_score(growth_metrics)
    stability_score = scoring.stability_score(hourly_data, growth_metrics)
    product_score = scoring.product_diversification_score(top_products)
    geo_score = scoring.geographic_score(geo_data)
    ops_score = scoring.operational_efficiency(hourly_data)

    # -----------------------------
    # Compute Final RDI
    # -----------------------------
    rdi_score = scoring.compute_rdi(
        growth_score,
        stability_score,
        product_score,
        geo_score,
        ops_score,
        weights=adaptive_weights,
    )

    risk_class = scoring.risk_label(rdi_score)

    # -----------------------------
    # Confidence Score (structural stability based)
    # -----------------------------
    confidence_score = round(
        (growth_score + stability_score + product_score + geo_score + ops_score) / 5,
        2
    )

    # -----------------------------
    # Upsert Snapshot (Enterprise Safe)
    # -----------------------------
    existing_snapshot = (
        db.query(FactKpiSnapshot)
        .filter(
            FactKpiSnapshot.company_id == company_id,
            FactKpiSnapshot.snapshot_date == date.today(),
            FactKpiSnapshot.model_version == MODEL_VERSION,
        )
        .first()
    )

    def _apply_scores(target: FactKpiSnapshot) -> None:
        target.rdi_score = rdi_score
        target.growth_score = growth_score
        target.stability_score = stability_score
        target.concentration_score = product_score
        target.geo_score = geo_score
        target.ops_score = ops_score
        target.risk_class = risk_class
        target.confidence_score = confidence_score
        target.model_version = MODEL_VERSION

    if existing_snapshot:
        _apply_scores(existing_snapshot)
    else:
        new_snapshot = FactKpiSnapshot(
            company_id=company_id,
            snapshot_date=date.today(),
            model_version=MODEL_VERSION,
            rdi_score=0.0,
            growth_score=0.0,
            stability_score=0.0,
            concentration_score=0.0,
            geo_score=0.0,
            ops_score=0.0,
            risk_class="Elevated Risk",
            confidence_score=0.0,
        )
        _apply_scores(new_snapshot)
        db.add(new_snapshot)

    try:
        db.commit()
    except IntegrityError:
        # Concurrency-safe fallback if another request inserted same daily snapshot.
        db.rollback()
        retry_snapshot = (
            db.query(FactKpiSnapshot)
            .filter(
                FactKpiSnapshot.company_id == company_id,
                FactKpiSnapshot.snapshot_date == date.today(),
                FactKpiSnapshot.model_version == MODEL_VERSION,
            )
            .first()
        )
        if retry_snapshot is None:
            raise
        _apply_scores(retry_snapshot)
        db.commit()

    return {
        "message": "KPI snapshot generated",
        "rdi_score": rdi_score,
        "risk_class": risk_class,
        "confidence_score": confidence_score,
        "model_version": MODEL_VERSION,
        "weights": adaptive_weights,
    }
