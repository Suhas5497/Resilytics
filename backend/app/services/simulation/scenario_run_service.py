from __future__ import annotations

from datetime import datetime, timezone
import json
import re
import uuid
from typing import Any, Dict, List

from sqlalchemy.orm import Session

from app.models.fact_scenario_option import FactScenarioOption
from app.models.fact_scenario_run import FactScenarioRun
from app.services.engines.forward_decision_engine import DecisionImpact, ScoreComponents
from app.services.intelligence.provenance_service import ProvenanceService
from app.services.intelligence.scenario_ranking_service import ScenarioRankingService
from app.services.intelligence.tenant_data_state_service import TenantDataStateService
from app.services.kpi_engine import KPIEngine
from app.services.learning.decision_memory_service import DecisionMemoryService
from app.services.scoring_engine import ScoringEngine
from app.services.simulation.simulation_calibration_service import SimulationCalibrationService
from app.services.streaming.event_stream_service import EventStreamService


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _safe_json_loads(value: Any, default: Any) -> Any:
    if value is None:
        return default
    if isinstance(value, (dict, list)):
        return value
    if not isinstance(value, str):
        return default
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return default


def _safe_json_payload(value: Any, default: Any = None) -> Any:
    if value is None:
        return default
    try:
        return json.loads(json.dumps(value, sort_keys=True))
    except (TypeError, ValueError):
        return default


class ScenarioRunService:
    MODEL_VERSION = "SCENARIO_RUN_v1"

    def __init__(self, db: Session):
        self.db = db
        self.kpi = KPIEngine(db)
        self.scoring = ScoringEngine()

    def _attach_provenance(self, *, company_id: int, payload: Dict[str, Any]) -> Dict[str, Any]:
        if self.db is None or not hasattr(self.db, "query"):
            data_state = {
                "data_state": "live_data",
                "data_origin": "derived",
                "data_state_reason": "Simulation executed without tenant datastore context.",
            }
        else:
            data_state = TenantDataStateService(self.db).evaluate(company_id=company_id, module_key="simulation")
        return ProvenanceService.attach(
            payload=payload,
            module_key="simulation",
            data_state_meta=data_state,
        )

    def _build_baseline(self, *, company_id: int) -> ScoreComponents:
        snapshot = self.kpi.revenue_snapshot(company_id=company_id)
        if int(snapshot.get("total_orders", 0)) <= 0:
            raise ValueError("No sales data available for scenario simulation.")

        growth_metrics = self.kpi.growth_metrics(company_id=company_id)
        top_products = self.kpi.top_products(company_id=company_id)
        geo_data = self.kpi.revenue_by_city(company_id=company_id)
        hourly_data = self.kpi.hourly_distribution(company_id=company_id)

        growth_score = self.scoring.growth_score(growth_metrics)
        stability_score = self.scoring.stability_score(hourly_data, growth_metrics)
        concentration_score = self.scoring.product_diversification_score(top_products)
        geo_score = self.scoring.geographic_score(geo_data)
        ops_score = self.scoring.operational_efficiency(hourly_data)

        concentration_risk = max(0.0, min(100.0, 100.0 - concentration_score))
        stress_resistance = max(0.0, min(100.0, (stability_score + ops_score) / 2.0))

        return ScoreComponents(
            growth=growth_score,
            stability=stability_score,
            concentration_risk=concentration_risk,
            geo=geo_score,
            ops=ops_score,
            stress_resistance=stress_resistance,
        )

    @staticmethod
    def _extract_revenue_decline_pct(question: str, assumptions: Dict[str, Any]) -> float:
        if assumptions:
            for key in (
                "revenue_decline_pct",
                "revenue_drop_pct",
                "revenue_delta_pct",
                "decline_pct",
            ):
                if key in assumptions:
                    return abs(_safe_float(assumptions.get(key), 0.0))

        lower = (question or "").lower()
        percent_match = re.search(r"(\d{1,2}(?:\.\d+)?)\s*%", lower)
        if percent_match and any(token in lower for token in ("decline", "drop", "down", "lose", "loss")):
            return abs(_safe_float(percent_match.group(1), 0.0))
        return 0.0

    def _candidate_impacts(self, *, question: str, assumptions: Dict[str, Any]) -> List[DecisionImpact]:
        lower = (question or "").strip().lower()
        decline_pct = max(0.0, min(60.0, self._extract_revenue_decline_pct(question, assumptions)))
        lose_top_product = "top product" in lower and any(token in lower for token in ("lose", "loss", "drop"))
        risk_fastest = "reduce" in lower and "risk" in lower and "fast" in lower

        impacts: List[DecisionImpact] = []
        if lose_top_product:
            loss_pct = decline_pct if decline_pct > 0 else 18.0
            impacts.append(
                DecisionImpact(
                    name="Shock: Loss of Top Product",
                    delta_growth=-11.0,
                    delta_stability=-6.0,
                    delta_concentration=18.0,
                    delta_geo=-2.0,
                    delta_ops=-4.0,
                    delta_stress=-8.0,
                    revenue_delta_percent=-loss_pct,
                    margin_delta=-3.5,
                    confidence=0.62,
                )
            )
        elif decline_pct > 0:
            impacts.append(
                DecisionImpact(
                    name=f"Shock: Revenue Decline {decline_pct:.0f}%",
                    delta_growth=-max(4.0, decline_pct * 0.5),
                    delta_stability=-max(3.0, decline_pct * 0.25),
                    delta_concentration=max(2.0, decline_pct * 0.15),
                    delta_geo=-1.5,
                    delta_ops=-max(2.0, decline_pct * 0.18),
                    delta_stress=-max(3.0, decline_pct * 0.22),
                    revenue_delta_percent=-decline_pct,
                    margin_delta=-max(1.5, decline_pct * 0.10),
                    confidence=0.64,
                )
            )
        else:
            impacts.append(
                DecisionImpact(
                    name="Shock: Baseline Stress Case",
                    delta_growth=-6.0,
                    delta_stability=-4.0,
                    delta_concentration=6.0,
                    delta_geo=-1.0,
                    delta_ops=-3.0,
                    delta_stress=-4.0,
                    revenue_delta_percent=-10.0,
                    margin_delta=-1.5,
                    confidence=0.66,
                )
            )

        impacts.extend(
            [
                DecisionImpact(
                    name="Mitigation: SKU Diversification Program",
                    delta_growth=3.0,
                    delta_stability=2.0,
                    delta_concentration=-12.0,
                    delta_geo=2.0,
                    delta_ops=1.0,
                    delta_stress=2.0,
                    revenue_delta_percent=2.8,
                    margin_delta=1.9,
                    confidence=0.79,
                ),
                DecisionImpact(
                    name="Mitigation: Retention + Pricing Defense",
                    delta_growth=2.0,
                    delta_stability=3.0,
                    delta_concentration=-4.0,
                    delta_geo=1.0,
                    delta_ops=3.0,
                    delta_stress=3.0,
                    revenue_delta_percent=3.2,
                    margin_delta=3.1,
                    confidence=0.82,
                ),
                DecisionImpact(
                    name="Mitigation: Operational Volatility Compression",
                    delta_growth=1.0,
                    delta_stability=6.0,
                    delta_concentration=-3.0,
                    delta_geo=0.0,
                    delta_ops=8.0,
                    delta_stress=7.0,
                    revenue_delta_percent=2.1,
                    margin_delta=3.6,
                    confidence=0.81,
                ),
            ]
        )
        if risk_fastest:
            impacts.append(
                DecisionImpact(
                    name="Mitigation: Rapid Risk Reduction Program",
                    delta_growth=0.5,
                    delta_stability=7.0,
                    delta_concentration=-10.0,
                    delta_geo=2.0,
                    delta_ops=6.0,
                    delta_stress=7.0,
                    revenue_delta_percent=1.5,
                    margin_delta=2.8,
                    confidence=0.84,
                )
            )
        return impacts

    @staticmethod
    def _mitigation_actions(name: str) -> List[str]:
        normalized = name.lower()
        if "sku" in normalized:
            return [
                "Diversify top-SKU exposure using bundle and channel mix expansion.",
                "Reduce top-product revenue share below 35% within 2 quarters.",
            ]
        if "pricing" in normalized or "retention" in normalized:
            return [
                "Deploy retention offers for top-value cohorts with margin guardrails.",
                "Apply price-floor governance to prevent contribution margin erosion.",
            ]
        if "volatility" in normalized or "operational" in normalized:
            return [
                "Stabilize fulfillment and service-level variance before growth acceleration.",
                "Track weekly volatility index and enforce operating runbooks.",
            ]
        return [
            "Prioritize concentration and volatility mitigation in next planning cycle.",
            "Re-evaluate strategy with updated confidence after execution evidence.",
        ]

    @staticmethod
    def _learning_adjustment(*, success_rate: float, sample_size: float, confidence_bias: float) -> float:
        # Stable bias bounded in [-2.5, +2.5] so data-driven priors guide but do not dominate.
        evidence_weight = max(0.0, min(1.0, sample_size / 20.0))
        normalized_success = (success_rate - 0.5) * 2.0
        normalized_confidence = (confidence_bias - 0.5) * 2.0
        return max(-2.5, min(2.5, (normalized_success * 1.8 + normalized_confidence * 0.7) * evidence_weight))

    def _apply_decision_memory_priors(
        self,
        *,
        company_id: int,
        ranked_rows: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        priors = DecisionMemoryService(self.db).strategy_priors(company_id=company_id, min_samples=3)
        if not priors:
            return ranked_rows

        adjusted: List[Dict[str, Any]] = []
        for row in ranked_rows:
            strategy_name = str(row.get("decision") or "")
            prior = priors.get(strategy_name)
            deterministic = row.get("deterministic_result") or {}
            base_score = _safe_float(row.get("strategy_score"))
            if prior is None:
                deterministic["learning_adjustment"] = 0.0
                deterministic["learned_success_rate"] = None
                deterministic["learned_sample_size"] = 0
                row["strategy_score_adjusted"] = round(base_score, 4)
                adjusted.append(row)
                continue

            adjustment = self._learning_adjustment(
                success_rate=_safe_float(prior.get("success_rate"), 0.5),
                sample_size=_safe_float(prior.get("sample_size"), 0.0),
                confidence_bias=_safe_float(prior.get("confidence_bias"), 0.5),
            )
            deterministic["learning_adjustment"] = round(adjustment, 4)
            deterministic["learned_success_rate"] = _safe_float(prior.get("success_rate"))
            deterministic["learned_sample_size"] = int(_safe_float(prior.get("sample_size")))
            row["strategy_score_adjusted"] = round(base_score + adjustment, 4)
            adjusted.append(row)

        adjusted.sort(
            key=lambda item: _safe_float(item.get("strategy_score_adjusted"), _safe_float(item.get("strategy_score"))),
            reverse=True,
        )
        return adjusted

    def run(
        self,
        *,
        company_id: int,
        user_id: int | None,
        question: str,
        assumptions: Dict[str, Any] | None = None,
        iterations: int = 10000,
        lambda_risk: float = 0.6,
        persist: bool = True,
        scenario_run_id: str | None = None,
    ) -> Dict[str, Any]:
        assumptions = assumptions or {}
        baseline = self._build_baseline(company_id=company_id)
        impacts = self._candidate_impacts(question=question, assumptions=assumptions)
        bounded_iterations = max(100, min(10000, int(iterations)))
        calibration = SimulationCalibrationService(self.db).get_calibration(
            company_id=company_id,
            model_scope="scenario",
        )
        ranking = ScenarioRankingService(baseline, calibration=calibration).rank(
            impacts=impacts,
            lambda_risk=max(0.0, min(5.0, float(lambda_risk))),
            iterations=bounded_iterations,
            top_k=len(impacts),
        )

        scenario_run_id = str(scenario_run_id or uuid.uuid4().hex)
        run_row = None
        if persist:
            run_row = (
                self.db.query(FactScenarioRun)
                .filter(
                    FactScenarioRun.company_id == company_id,
                    FactScenarioRun.scenario_run_id == scenario_run_id,
                )
                .first()
            )
            if run_row is not None and run_row.status == "completed":
                existing = self.get_run(company_id=company_id, scenario_run_id=scenario_run_id)
                if existing is not None:
                    return existing

            if run_row is not None:
                self.db.query(FactScenarioOption).filter(
                    FactScenarioOption.company_id == company_id,
                    FactScenarioOption.scenario_run_fk == run_row.id,
                ).delete(synchronize_session=False)
                run_row.requested_by_user_id = user_id
                run_row.question_text = question
                run_row.assumptions_json = _safe_json_payload(assumptions, {})
                run_row.status = "running"
                run_row.error_message = None
                run_row.model_version = self.MODEL_VERSION
                run_row.started_at = datetime.now(timezone.utc)
                run_row.completed_at = None
            else:
                run_row = FactScenarioRun(
                    scenario_run_id=scenario_run_id,
                    company_id=company_id,
                    requested_by_user_id=user_id,
                    question_text=question,
                    assumptions_json=_safe_json_payload(assumptions, {}),
                    status="running",
                    model_version=self.MODEL_VERSION,
                    started_at=datetime.now(timezone.utc),
                )
                self.db.add(run_row)
            self.db.commit()
            self.db.refresh(run_row)

        trigger_stream = EventStreamService.publish_simulation_trigger(
            company_id=company_id,
            scenario_run_id=scenario_run_id,
            question=question,
            assumptions=assumptions,
            iterations=bounded_iterations,
        )

        try:
            options: List[Dict[str, Any]] = []
            ranked = self._apply_decision_memory_priors(
                company_id=company_id,
                ranked_rows=ranking.get("ranked_strategies") or [],
            )
            for index, row in enumerate(ranked, start=1):
                deterministic = row.get("deterministic_result") or {}
                risk_profile = row.get("risk_profile") or {}
                decision_name = str(row.get("decision") or f"Option {index}")
                revenue_delta_pct = _safe_float(deterministic.get("expected_revenue_delta_percent"))
                margin_delta = _safe_float(deterministic.get("expected_margin_delta"))
                downside_prob = _safe_float(risk_profile.get("downside_probability"), 1.0)
                strategy_score = _safe_float(row.get("strategy_score_adjusted"), _safe_float(row.get("strategy_score")))
                confidence = _safe_float(deterministic.get("confidence"))
                risk_delta = {
                    "delta_rrs": round(_safe_float(deterministic.get("delta_rrs")), 4),
                    "downside_probability": round(downside_prob, 4),
                    "risk_std_dev": round(_safe_float(risk_profile.get("std_dev")), 4),
                    "expected_gain": round(_safe_float(row.get("expected_gain")), 4),
                    "revenue_ci_95": risk_profile.get("revenue_delta_ci_95"),
                    "rrs_ci_95": risk_profile.get("confidence_95_band"),
                }
                mitigation = {
                    "actions": self._mitigation_actions(decision_name),
                    "owner": "executive_team",
                    "window_days": 90,
                }
                option = {
                    "option_name": decision_name,
                    "rank": index,
                    "strategy_score": round(strategy_score, 4),
                    "base_strategy_score": round(_safe_float(row.get("strategy_score")), 4),
                    "learning_adjustment": round(_safe_float(deterministic.get("learning_adjustment")), 4),
                    "learned_success_rate": deterministic.get("learned_success_rate"),
                    "learned_sample_size": deterministic.get("learned_sample_size"),
                    "projected_revenue_delta_pct": round(revenue_delta_pct, 4),
                    "projected_margin_delta_bps": round(margin_delta * 100.0, 2),
                    "confidence": round(confidence, 4),
                    "risk_delta": risk_delta,
                    "recommended_mitigation": mitigation,
                }
                options.append(option)

                if persist and run_row is not None:
                    self.db.add(
                        FactScenarioOption(
                            scenario_run_fk=int(run_row.id),
                            company_id=company_id,
                            option_name=decision_name,
                            rank=index,
                            strategy_score=strategy_score,
                            projected_revenue_delta_pct=revenue_delta_pct,
                            projected_margin_delta_bps=margin_delta * 100.0,
                            risk_delta_json=_safe_json_payload(risk_delta, {}),
                            recommended_mitigation_json=_safe_json_payload(mitigation, {}),
                            confidence=confidence,
                        )
                    )

            top_option = options[0] if options else None
            decision_memory = {"stored_count": 0, "memory_ids": []}
            if persist and options:
                decision_memory = DecisionMemoryService(self.db).remember_strategies(
                    company_id=company_id,
                    scenario_run_id=scenario_run_id,
                    options=options,
                    context={
                        "question": question,
                        "assumptions": assumptions,
                        "iterations": bounded_iterations,
                    },
                )

            completion_stream = EventStreamService.publish_analytics_update(
                company_id=company_id,
                update_type="analytics.scenario.completed",
                payload={
                    "scenario_run_id": scenario_run_id,
                    "question": question,
                    "iterations": bounded_iterations,
                    "top_option": (top_option or {}).get("option_name"),
                },
            )

            payload = {
                "model_version": self.MODEL_VERSION,
                "scenario_run_id": scenario_run_id,
                "status": "completed",
                "question": question,
                "assumptions": assumptions,
                "iterations": bounded_iterations,
                "options": options,
                "problem": "Requested strategic shock and mitigation simulation for executive decision support.",
                "cause": "Scenario perturbation applied to baseline structural risk and resilience profile.",
                "impact": {
                    "projected_revenue_delta_pct": round(
                        _safe_float((top_option or {}).get("projected_revenue_delta_pct")),
                        4,
                    ),
                    "projected_margin_delta_bps": round(
                        _safe_float((top_option or {}).get("projected_margin_delta_bps")),
                        2,
                    ),
                    "risk_changes": (top_option or {}).get("risk_delta") or {},
                },
                "recommended_decision": (top_option or {}).get("option_name"),
                "expected_outcome": {
                    "confidence": round(_safe_float((top_option or {}).get("confidence")), 4),
                    "strategy_score": round(_safe_float((top_option or {}).get("strategy_score")), 4),
                    "mitigation": (top_option or {}).get("recommended_mitigation") or {},
                },
                "decision_memory": decision_memory,
                "stream": {
                    "trigger": trigger_stream,
                    "completion": completion_stream,
                },
            }

            if persist and run_row is not None:
                run_row.status = "completed"
                run_row.completed_at = datetime.now(timezone.utc)
                self.db.commit()
            return self._attach_provenance(company_id=company_id, payload=payload)
        except Exception as exc:  # noqa: BLE001
            self.db.rollback()
            if persist and run_row is not None:
                run_row.status = "failed"
                run_row.error_message = str(exc)
                run_row.completed_at = datetime.now(timezone.utc)
                self.db.add(run_row)
                self.db.commit()
            raise ValueError(f"Scenario run failed: {exc}")

    def get_run(self, *, company_id: int, scenario_run_id: str) -> Dict[str, Any] | None:
        run_row = (
            self.db.query(FactScenarioRun)
            .filter(
                FactScenarioRun.company_id == company_id,
                FactScenarioRun.scenario_run_id == scenario_run_id,
            )
            .first()
        )
        if run_row is None:
            return None

        option_rows = (
            self.db.query(FactScenarioOption)
            .filter(
                FactScenarioOption.company_id == company_id,
                FactScenarioOption.scenario_run_fk == run_row.id,
            )
            .order_by(FactScenarioOption.rank.asc())
            .all()
        )
        options = [
            {
                "option_name": row.option_name,
                "rank": int(row.rank),
                "strategy_score": round(_safe_float(row.strategy_score), 4),
                "projected_revenue_delta_pct": round(_safe_float(row.projected_revenue_delta_pct), 4),
                "projected_margin_delta_bps": round(_safe_float(row.projected_margin_delta_bps), 2),
                "confidence": round(_safe_float(row.confidence), 4),
                "risk_delta": _safe_json_loads(row.risk_delta_json, {}),
                "recommended_mitigation": _safe_json_loads(row.recommended_mitigation_json, {}),
            }
            for row in option_rows
        ]
        top_option = options[0] if options else None

        payload = {
            "model_version": run_row.model_version,
            "scenario_run_id": run_row.scenario_run_id,
            "status": run_row.status,
            "question": run_row.question_text,
            "assumptions": _safe_json_loads(run_row.assumptions_json, {}),
            "started_at": str(run_row.started_at) if run_row.started_at else None,
            "completed_at": str(run_row.completed_at) if run_row.completed_at else None,
            "options": options,
            "problem": "Requested strategic shock and mitigation simulation for executive decision support.",
            "cause": "Scenario perturbation applied to baseline structural risk and resilience profile.",
            "impact": {
                "projected_revenue_delta_pct": round(
                    _safe_float((top_option or {}).get("projected_revenue_delta_pct")),
                    4,
                ),
                "projected_margin_delta_bps": round(
                    _safe_float((top_option or {}).get("projected_margin_delta_bps")),
                    2,
                ),
                "risk_changes": (top_option or {}).get("risk_delta") or {},
            },
            "recommended_decision": (top_option or {}).get("option_name"),
            "expected_outcome": {
                "confidence": round(_safe_float((top_option or {}).get("confidence")), 4),
                "strategy_score": round(_safe_float((top_option or {}).get("strategy_score")), 4),
                "mitigation": (top_option or {}).get("recommended_mitigation") or {},
            },
        }
        return self._attach_provenance(company_id=company_id, payload=payload)
