from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Dict

from sqlalchemy.orm import Session

from app.services.intelligence.drift_service import DriftService
from app.services.intelligence.economic_context_service import EconomicContextService
from app.services.intelligence.forecast_service import ForecastService
from app.services.intelligence.hierarchical_risk_service import HierarchicalRiskService
from app.services.intelligence.narrative_service import NarrativeService
from app.services.intelligence.phase11_policy_engine import (
    Phase11PolicyConfig,
    Phase11PolicyEngine,
)
from app.services.intelligence.rdi_explain_service import RdiExplainService
from app.services.kpi_engine import KPIEngine
from app.services.scoring_engine import ScoringEngine


@dataclass
class ControllerConfig:
    persist_drift: bool = False
    include_policy_preview: bool = True
    risk_aversion_lambda: float = 0.6
    min_confidence: float = 0.65
    max_downside_probability: float = 0.35
    top_k: int = 3
    iterations: int = 250


class IntelligenceController:
    """
    Orchestration layer that composes all intelligence services into a single
    CFO-facing payload, with stage-aware policy controls.
    """

    MODEL_VERSION = "INTELLIGENCE_CTRL_v1"

    def __init__(self, db: Session):
        self.db = db
        self.kpi_engine = KPIEngine(db)
        self.scoring = ScoringEngine()

        self.risk_service = HierarchicalRiskService(self.kpi_engine)
        self.explain_service = RdiExplainService(db)
        self.drift_service = DriftService(db)
        self.forecast_service = ForecastService(db)
        self.economic_service = EconomicContextService(db)
        self.narrative_service = NarrativeService()

    def _stage_profile(self, company_id: int) -> Dict:
        growth_metrics = self.kpi_engine.growth_metrics(company_id=company_id) or {}
        top_products = self.kpi_engine.top_products(company_id=company_id) or {}
        hourly_data = self.kpi_engine.hourly_distribution(company_id=company_id) or {}

        avg_growth = float(growth_metrics.get("average_monthly_growth", 0.0))
        positive_ratio = float(growth_metrics.get("positive_growth_month_ratio_percent", 0.0))
        growth_std = float(growth_metrics.get("growth_std_dev", 0.0))
        top1 = float(top_products.get("concentration_summary", {}).get("top_1_product_share_percent", 0.0))
        volatility = float(hourly_data.get("timing_insight", {}).get("revenue_volatility_index", 0.0))

        stage = "balanced"
        if avg_growth >= 8.0 and positive_ratio >= 60.0:
            stage = "high_growth"
        elif avg_growth <= 2.0 and growth_std < 8.0:
            stage = "mature"

        mitigation_mode = top1 >= 50.0 or volatility >= 0.45
        return {
            "company_stage": stage,
            "mitigation_mode": mitigation_mode,
            "signals": {
                "average_monthly_growth": round(avg_growth, 4),
                "positive_growth_ratio": round(positive_ratio, 4),
                "growth_std_dev": round(growth_std, 4),
                "top_1_product_share_percent": round(top1, 4),
                "revenue_volatility_index": round(volatility, 4),
            },
        }

    def _regime_weights(self, stage_profile: Dict) -> Dict[str, float]:
        stage = stage_profile.get("company_stage", "balanced")
        mitigation_mode = bool(stage_profile.get("mitigation_mode", False))

        if stage == "high_growth":
            weights = {"growth": 0.34, "stability": 0.20, "concentration": 0.18, "geo": 0.16, "ops": 0.12}
        elif stage == "mature":
            weights = {"growth": 0.20, "stability": 0.31, "concentration": 0.22, "geo": 0.12, "ops": 0.15}
        else:
            weights = {"growth": 0.28, "stability": 0.25, "concentration": 0.20, "geo": 0.14, "ops": 0.13}

        if mitigation_mode:
            weights["concentration"] += 0.06
            weights["stability"] += 0.04
            weights["growth"] = max(0.10, weights["growth"] - 0.05)

        return self.scoring.normalize_weights(weights)

    def run(self, company_id: int, config: ControllerConfig | None = None) -> Dict:
        cfg = config or ControllerConfig()

        stage_profile = self._stage_profile(company_id)
        risk = self.risk_service.compute(company_id)
        explain = self.explain_service.explain(company_id)
        drift = self.drift_service.detect(company_id, persist=cfg.persist_drift)
        forecast = self.forecast_service.forecast_3m(
            company_id=company_id,
            horizon_days=90,
            simulations=max(150, cfg.iterations),
        )
        economic_context = self.economic_service.benchmark(company_id)

        regime_weights = self._regime_weights(stage_profile)
        scores = explain.get("component_scores", {})
        regime_adjusted_rdi = self.scoring.compute_rdi(
            growth_score=float(scores.get("growth", 0.0)),
            stability_score=float(scores.get("stability", 0.0)),
            product_score=float(scores.get("concentration", 0.0)),
            geo_score=float(scores.get("geo", 0.0)),
            ops_score=float(scores.get("ops", 0.0)),
            weights=regime_weights,
        )

        policy_preview = None
        if cfg.include_policy_preview:
            policy_engine = Phase11PolicyEngine(
                db=self.db,
                company_id=company_id,
                config=Phase11PolicyConfig(
                    risk_aversion_lambda=cfg.risk_aversion_lambda,
                    min_confidence=cfg.min_confidence,
                    max_downside_probability=cfg.max_downside_probability,
                    top_k=cfg.top_k,
                    iterations=cfg.iterations,
                ),
            )
            policy_preview = policy_engine.recommend(persist=False)

        narrative = self.narrative_service.generate(
            risk=risk,
            drift=drift,
            forecast=forecast,
            explain=explain,
        )

        return {
            "model_version": self.MODEL_VERSION,
            "as_of_date": str(date.today()),
            "company_id": company_id,
            "stage_profile": stage_profile,
            "regime_weights": regime_weights,
            "regime_adjusted_rdi": regime_adjusted_rdi,
            "risk_indices": risk,
            "rdi_explain": explain,
            "drift": drift,
            "forecast": forecast,
            "economic_context": economic_context,
            "policy_preview": policy_preview,
            "narrative": narrative,
        }

