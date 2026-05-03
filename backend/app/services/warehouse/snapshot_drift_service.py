from sqlalchemy.orm import Session
from app.models.fact_kpi_snapshot import FactKpiSnapshot


def compare_latest_snapshots(db: Session, company_id: int):

    snapshots = (
        db.query(FactKpiSnapshot)
        .filter(FactKpiSnapshot.company_id == company_id)
        .order_by(FactKpiSnapshot.snapshot_date.desc())
        .limit(2)
        .all()
    )

    if len(snapshots) < 2:
        return {"message": "Not enough snapshots to compare."}

    latest = snapshots[0]
    previous = snapshots[1]

    rdi_delta = round(latest.rdi_score - previous.rdi_score, 2)
    growth_delta = round(latest.growth_score - previous.growth_score, 2)
    stability_delta = round(latest.stability_score - previous.stability_score, 2)

    if rdi_delta > 2:
        trend = "Improving"
    elif rdi_delta < -2:
        trend = "Deteriorating"
    else:
        trend = "Stable"

    return {
        "latest_rdi": latest.rdi_score,
        "previous_rdi": previous.rdi_score,
        "rdi_delta": rdi_delta,
        "growth_delta": growth_delta,
        "stability_delta": stability_delta,
        "trend": trend
    }