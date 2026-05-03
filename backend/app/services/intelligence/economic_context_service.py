from __future__ import annotations

from datetime import date
from typing import Dict, List, Tuple

from sqlalchemy import and_, func
from sqlalchemy.orm import Session

from app.models.company import Company
from app.models.fact_kpi_snapshot import FactKpiSnapshot


def _percentile(values: List[float], target: float, higher_is_better: bool = True) -> float:
    if not values:
        return 50.0

    values = [float(v) for v in values]
    target = float(target)

    if higher_is_better:
        count = sum(1 for v in values if v <= target)
    else:
        count = sum(1 for v in values if v >= target)
    return round((count / len(values)) * 100.0, 2)


class EconomicContextService:
    """
    Internal benchmark context layer.
    Uses the latest KPI snapshots across tenants as a lightweight proxy
    for external/industry context until external macro feeds are attached.
    """

    MODEL_VERSION = "ECON_CONTEXT_v1"

    def __init__(self, db: Session):
        self.db = db

    def _latest_snapshots(self) -> List[Tuple[FactKpiSnapshot, Company]]:
        subq = (
            self.db.query(
                FactKpiSnapshot.company_id.label("company_id"),
                func.max(FactKpiSnapshot.snapshot_date).label("latest_snapshot_date"),
            )
            .group_by(FactKpiSnapshot.company_id)
            .subquery()
        )

        rows = (
            self.db.query(FactKpiSnapshot, Company)
            .join(
                subq,
                and_(
                    FactKpiSnapshot.company_id == subq.c.company_id,
                    FactKpiSnapshot.snapshot_date == subq.c.latest_snapshot_date,
                ),
            )
            .join(Company, Company.id == FactKpiSnapshot.company_id)
            .all()
        )
        return rows

    @staticmethod
    def _macro_regime(peer_rdi: List[float], peer_growth: List[float], peer_stability: List[float]) -> str:
        if not peer_rdi:
            return "insufficient_context"

        med_rdi = sorted(peer_rdi)[len(peer_rdi) // 2]
        med_growth = sorted(peer_growth)[len(peer_growth) // 2] if peer_growth else 0.0
        med_stability = sorted(peer_stability)[len(peer_stability) // 2] if peer_stability else 0.0

        if med_growth >= 65 and med_stability >= 60:
            return "expansion"
        if med_stability < 50 and med_rdi < 55:
            return "stress"
        if med_growth < 50 and med_rdi >= 55:
            return "defensive"
        return "mixed"

    def benchmark(self, company_id: int) -> Dict:
        rows = self._latest_snapshots()
        if not rows:
            return {"message": "No KPI snapshots available for benchmark context."}

        target_snapshot = None
        target_company = None
        peer_rdi: List[float] = []
        peer_growth: List[float] = []
        peer_stability: List[float] = []
        peer_concentration_risk: List[float] = []

        for snapshot, company in rows:
            rdi = float(snapshot.rdi_score or 0.0)
            growth = float(snapshot.growth_score or 0.0)
            stability = float(snapshot.stability_score or 0.0)
            concentration_risk = 100.0 - float(snapshot.concentration_score or 0.0)

            peer_rdi.append(rdi)
            peer_growth.append(growth)
            peer_stability.append(stability)
            peer_concentration_risk.append(concentration_risk)

            if int(snapshot.company_id) == int(company_id):
                target_snapshot = snapshot
                target_company = company

        if target_snapshot is None:
            return {"message": "Company does not yet have any KPI snapshot for context ranking."}

        target_rdi = float(target_snapshot.rdi_score or 0.0)
        target_growth = float(target_snapshot.growth_score or 0.0)
        target_stability = float(target_snapshot.stability_score or 0.0)
        target_concentration_risk = 100.0 - float(target_snapshot.concentration_score or 0.0)

        industry = (target_company.industry or "").strip().lower() if target_company else ""
        industry_rows = [
            s
            for s, c in rows
            if industry and ((c.industry or "").strip().lower() == industry)
        ]
        industry_rdi = [float(s.rdi_score or 0.0) for s in industry_rows]

        rdi_percentile = _percentile(peer_rdi, target_rdi, higher_is_better=True)
        growth_percentile = _percentile(peer_growth, target_growth, higher_is_better=True)
        stability_percentile = _percentile(peer_stability, target_stability, higher_is_better=True)
        concentration_risk_percentile = _percentile(
            peer_concentration_risk,
            target_concentration_risk,
            higher_is_better=False,
        )

        composite_context_score = round(
            (
                (0.40 * rdi_percentile)
                + (0.25 * growth_percentile)
                + (0.20 * stability_percentile)
                + (0.15 * concentration_risk_percentile)
            ),
            2,
        )

        tier = "lagging"
        if composite_context_score >= 75:
            tier = "frontier"
        elif composite_context_score >= 55:
            tier = "competitive"
        elif composite_context_score >= 40:
            tier = "transitional"

        return {
            "model_version": self.MODEL_VERSION,
            "as_of_date": str(date.today()),
            "company_id": company_id,
            "macro_regime": self._macro_regime(peer_rdi, peer_growth, peer_stability),
            "peer_count": len(peer_rdi),
            "industry_peer_count": len(industry_rdi),
            "industry": target_company.industry if target_company else None,
            "percentiles": {
                "rdi_percentile": rdi_percentile,
                "growth_percentile": growth_percentile,
                "stability_percentile": stability_percentile,
                "concentration_risk_percentile": concentration_risk_percentile,
            },
            "benchmarks": {
                "company_rdi": round(target_rdi, 2),
                "peer_median_rdi": round(sorted(peer_rdi)[len(peer_rdi) // 2], 2),
                "industry_median_rdi": round(sorted(industry_rdi)[len(industry_rdi) // 2], 2)
                if industry_rdi
                else None,
            },
            "composite_context_score": composite_context_score,
            "competitive_tier": tier,
        }

