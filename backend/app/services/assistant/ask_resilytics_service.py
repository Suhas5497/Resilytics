from __future__ import annotations

import math
import re
from typing import Any, Dict, List

from sqlalchemy.orm import Session

from app.services.assistant.hybrid_agent_service import HybridAgentService
from app.services.assistant.contracts.async_response import (
    LanguageSafety,
    ScenarioTrigger,
    causal_bridge_sentence,
    failed_key_finding,
    failed_recommended_decision,
    failed_strategic_insight,
    filter_structural_drivers,
    queued_main_drivers,
    resolve_result_state,
    state_follow_ups,
)
from app.services.kpi_engine import KPIEngine
from app.services.intelligence.provenance_service import ProvenanceService
from app.services.intelligence.strategy_playbook_service import StrategyPlaybookService
from app.services.intelligence.tenant_data_state_service import TenantDataStateService


class AskResilyticsService:
    """
    Executive assistant facade backed by the shared hybrid agent core.
    """

    def __init__(self, db: Session):
        self.db = db
        self.hybrid = HybridAgentService(db)
        self.data_state_service = TenantDataStateService(db)

    def ask(
        self,
        *,
        company_id: int,
        user_id: int | None,
        user_role: str = "",
        question: str,
        assumptions: Dict[str, Any] | None = None,
        iterations: int = 10000,
        history: List[Dict[str, str]] | None = None,
        conversation_id: str | None = None,
    ) -> Dict[str, Any]:
        assumptions = assumptions or {}
        data_state = self.data_state_service.evaluate(company_id=company_id, module_key="decisions")

        if data_state["data_state"] in {"no_data", "insufficient_data"}:
            return self._build_guided_response(
                company_id=company_id,
                user_id=user_id,
                question=question,
                assumptions=assumptions,
                data_state=data_state,
            )

        response = self.hybrid.respond(
            company_id=company_id,
            user_id=user_id,
            user_role=user_role,
            question=question,
            assumptions=assumptions,
            iterations=iterations,
            response_style="balanced",
            history=history,
            conversation_id=conversation_id,
        )
        response["question"] = question
        return self._decorate_response(
            question=question,
            response=response,
            data_state=data_state,
            history=history,
        )

    def _decorate_response(
        self,
        *,
        question: str,
        response: Dict[str, Any],
        data_state: Dict[str, Any],
        history: List[Dict[str, str]] | None = None,
    ) -> Dict[str, Any]:
        state = str(data_state.get("data_state") or "").strip().lower()
        response["data_state"] = state
        response["data_state_reason"] = data_state.get("data_state_reason")
        response["data_state_next_action"] = data_state.get("data_state_next_action")
        response["assistant_mode"] = self._mode_for_state(state=state, response=response)
        response["starter_prompts"] = self._starter_prompts_for_state(state=state)
        response["navigation_actions"] = self._navigation_actions_for_state(
            state=state,
            intent_name=str((response.get("intent") or {}).get("name") or ""),
        )
        response.setdefault("response_signature", self.hybrid.version_signature())
        response.setdefault("model_version", self.hybrid.version_signature())
        response.setdefault("supporting_metrics", {})
        response.setdefault("assumptions", {})
        response.setdefault("confidence_level", "guided")
        llm_narrative = str(response.get("narrative") or "").strip()
        if state == "sample_data":
            response["sample_notice"] = "Sample Dataset"
            response["demo_intelligence"] = True
            sample_note = (
                "This answer is based on the bundled sample dataset. "
                "Upload your company data to replace demo intelligence with live analysis."
            )
            response["data_state_reason"] = sample_note
            if not response.get("problem"):
                response["problem"] = sample_note
        provenance = ProvenanceService.build(
            payload=response,
            module_key="decisions",
            data_state_meta=data_state,
        )
        response["provenance"] = provenance
        response["question"] = question
        # Stamp the canonical queued / completed / failed marker before the
        # contract layer runs so every decoration helper can branch on it.
        # The existing legacy ``confidence_level == "queued"`` alias is kept
        # for one release; TODO(v2): remove that alias.
        response["result_state"] = resolve_result_state(response)
        self._attach_decision_copilot_contract(response=response)
        if response.get("result_state") == "failed":
            self._apply_failed_contract(response=response, question=question)
        self._apply_intent_contract(response=response)
        self._apply_follow_up_mode_contract(response=response)
        self._refresh_active_result_snapshot(response=response)
        final_narrative, wrapper_llm = self._final_narrative(
            question=question,
            response=response,
            llm_narrative=llm_narrative,
            history=history,
        )
        response["narrative"] = final_narrative
        if wrapper_llm:
            existing_llm = dict(response.get("llm") or {})
            existing_llm.update(wrapper_llm)
            response["llm"] = existing_llm
            response["llm_used"] = bool(existing_llm.get("used"))
            response["mode"] = "llm_narrated"
        if state == "sample_data":
            sample_note = str(response.get("data_state_reason") or "").strip()
            response["narrative"] = f"{sample_note}\n\n{response['narrative']}".strip()
        self._sanitize_public_response_contract(response=response)
        _ = question
        return response

    def _build_guided_response(
        self,
        *,
        company_id: int,
        user_id: int | None,
        question: str,
        assumptions: Dict[str, Any],
        data_state: Dict[str, Any],
    ) -> Dict[str, Any]:
        state = str(data_state.get("data_state") or "no_data").strip().lower()
        reason = str(data_state.get("data_state_reason") or "Company data is not ready yet.").strip()
        next_action = str(
            data_state.get("data_state_next_action")
            or "Upload a dataset, connect a source, or explore the sample dataset before asking for company-specific analysis."
        ).strip()
        mode = self._mode_for_state(state=state, response={})
        response = {
            "problem": reason,
            "cause": self._cause_for_state(state),
            "impact": {
                "data_state": state,
                "dataset_version_count": data_state.get("dataset_version_count", 0),
                "sales_row_count": data_state.get("sales_row_count", 0),
                "daily_revenue_points": data_state.get("daily_revenue_points", 0),
            },
            "strategic_insight": "Data readiness is the current bottleneck, so the next step is to complete onboarding before asking for company-specific strategy.",
            "recommended_decision": next_action,
            "expected_outcome": {
                "status": "guidance_only",
                "next_best_step": "open_onboarding",
            },
            "confidence_level": "guided",
            "decision_priority": "Medium - executive analysis is blocked until the tenant has enough deterministic data.",
            "confidence_interpretation": "Guided only because the system does not yet have enough company data for full business confidence.",
            "supporting_metrics": {
                "dataset_version_count": data_state.get("dataset_version_count", 0),
                "daily_revenue_points": data_state.get("daily_revenue_points", 0),
                "minimum_required_daily_points": data_state.get("minimum_required_daily_points", 0),
            },
            "assumptions": assumptions,
            "tool_trace": [],
            "llm_used": False,
            "mode": "deterministic_fallback",
            "assistant_mode": mode,
            "data_state": state,
            "data_state_reason": reason,
            "data_state_next_action": next_action,
            "starter_prompts": self._starter_prompts_for_state(state=state),
            "navigation_actions": self._navigation_actions_for_state(state=state, intent_name=""),
            "narrative": (
                "Ask Resilytics can guide you through the platform, but it will not generate company-specific "
                "intelligence until the tenant has enough underlying data."
            ),
            "response_signature": self.hybrid.version_signature(),
            "model_version": self.hybrid.version_signature(),
            "question": question,
            "meta": {
                "company_id": company_id,
                "user_id": user_id,
                "question": question,
            },
        }
        provenance = ProvenanceService.build(
            payload=response,
            module_key="decisions",
            data_state_meta=data_state,
        )
        response["provenance"] = provenance
        self._attach_decision_copilot_contract(response=response)
        self._sanitize_public_response_contract(response=response)
        return response

    def _final_narrative(
        self,
        *,
        question: str,
        response: Dict[str, Any],
        llm_narrative: str,
        history: List[Dict[str, str]] | None = None,
    ) -> tuple[str, Dict[str, Any] | None]:
        narration_source = self._narration_source(response)
        follow_up_mode = self._follow_up_mode(response)
        answer_contract = self._current_answer_contract(response)
        prefer_contract_narrative = (
            follow_up_mode in {"next_step_recommendation", "artifact_creation", "explain_strategy_option"}
            or answer_contract in {
                "named_strategy_execution",
                "strategy_comparison",
                "async_scenario",
                "single_decision",
                "forecast_trust",
                "forecast_risk_diagnosis",
                "weekly_monitoring",
                "executive_ceo_brief",
                "executive_board_brief",
                "executive_plain_english",
            }
            or self._uses_risk_diagnosis_contract(response)
            or self._uses_forecast_contract(response)
        )
        fallback = (
            self._build_executive_narrative(response=narration_source)
            if prefer_contract_narrative or not (bool(response.get("llm_used")) and llm_narrative)
            else llm_narrative
        )
        artifact_spec = self._artifact_spec(question=question, response=response)
        if artifact_spec:
            return self._sanitize_final_narrative(self._render_artifact_narrative(spec=artifact_spec, response=response)), None
        llm_adapter = getattr(self.hybrid, "llm_adapter", None)
        if not llm_adapter or not bool(getattr(llm_adapter, "enabled", False)):
            return self._sanitize_final_narrative(fallback), None
        if not self._should_use_wrapper_llm(question=question, response=response, llm_narrative=llm_narrative):
            return self._sanitize_final_narrative(fallback), None

        llm_policy = self._llm_policy(question=question, response=response)

        llm_result = llm_adapter.narrate_response(
            question=question,
            response_style="balanced",
            structured_payload={
                "intent": str((narration_source.get("intent") or {}).get("name") or "executive_response"),
                "question": question,
                "key_finding": narration_source.get("key_finding"),
                "main_drivers": narration_source.get("main_drivers"),
                "potential_impact": narration_source.get("potential_impact"),
                "strategic_insight": narration_source.get("strategic_insight"),
                "decision_priority": narration_source.get("decision_priority"),
                "confidence_level": narration_source.get("confidence_level"),
                "confidence_interpretation": narration_source.get("confidence_interpretation"),
                "recommended_next_step": self._sanitized_next_step_for_llm(narration_source.get("recommended_next_step")),
                "cause": narration_source.get("cause"),
                "recommended_decision": narration_source.get("recommended_decision"),
                "expected_outcome": narration_source.get("expected_outcome"),
                "follow_up_questions": narration_source.get("follow_up_questions"),
                "data_coverage": narration_source.get("data_coverage"),
                "navigation_actions": self._sanitized_navigation_actions_for_llm(narration_source.get("navigation_actions")),
                "active_recommendation": llm_policy.get("active_recommendation"),
                "active_driver": llm_policy.get("active_driver"),
                "focused_strategy_context": self._focused_strategy_context(response=response),
                "artifact_spec": artifact_spec,
                "llm_policy": llm_policy,
                "supporting_metrics": narration_source.get("supporting_metrics"),
                "tool_trace": narration_source.get("tool_trace"),
            },
            history=list(history or [])[-6:],
        )
        if llm_result.used and llm_result.text:
            return (
                self._sanitize_final_narrative(llm_result.text.strip()),
                {
                    "used": True,
                    "provider": llm_result.provider,
                    "model": llm_result.model,
                    "error": llm_result.error,
                    "stage": "ask_resilytics_final_contract",
                    "circuit": llm_adapter.circuit_state(),
                },
            )
        return self._sanitize_final_narrative(fallback), None

    def _should_use_wrapper_llm(self, *, question: str, response: Dict[str, Any], llm_narrative: str) -> bool:
        normalized = re.sub(r"\s+", " ", str(question or "").strip().lower())
        follow_up_mode = self._follow_up_mode(response)
        result_state = self._result_state(response)
        artifact_requested = bool(self._artifact_request(question)["requested"])
        if self._uses_risk_diagnosis_contract(response) or self._uses_forecast_contract(response) or self._current_answer_contract(response) in {
            "named_strategy_execution",
            "single_decision",
            "forecast_trust",
            "forecast_risk_diagnosis",
            "weekly_monitoring",
            "executive_ceo_brief",
            "executive_board_brief",
            "executive_plain_english",
        }:
            return False
        if follow_up_mode in {"next_step_recommendation", "explain_strategy_option"} or artifact_requested:
            return False
        high_value_turn = bool(follow_up_mode) or artifact_requested or result_state in {"queued", "failed"} or any(
            token in normalized
            for token in (
                "what do you suggest",
                "what should i do",
                "why",
                "how",
                "compare",
                "safer",
                "prioritize",
                "second best",
                "alternative",
                "graph",
                "chart",
                "table",
                "slide",
                "plot",
                "monitor",
            )
        )
        if bool(response.get("llm_used")) and not high_value_turn:
            return False
        if llm_narrative and not high_value_turn and len(str(llm_narrative).split()) <= 120:
            return False
        return high_value_turn or not bool(str(llm_narrative).strip())

    def _llm_policy(self, *, question: str, response: Dict[str, Any]) -> Dict[str, Any]:
        artifact = self._artifact_request(question)
        return {
            "prompt_mode": "premium_copilot_narration",
            "follow_up_mode": self._follow_up_mode(response) or None,
            "result_state": self._result_state(response),
            "artifact_requested": artifact["requested"],
            "artifact_type": artifact["type"] or None,
            "active_recommendation": self._active_recommendation(response) or None,
            "active_driver": self._dominant_driver_label(response) or None,
            "focused_strategy": self._resolve_strategy_name(response=response) or None,
            "section_minimization": True,
            "direct_answer_required": True,
        }

    def _narration_source(self, response: Dict[str, Any]) -> Dict[str, Any]:
        mode = self._follow_up_mode(response)
        if mode in {"next_step_recommendation", "artifact_creation"}:
            return self._artifact_source(response)
        return response

    def _focused_strategy_context(self, *, response: Dict[str, Any]) -> Dict[str, Any] | None:
        strategy_name = self._resolve_strategy_name(response=response)
        if not strategy_name:
            return None
        option = self._strategy_option(response=response, strategy_name=strategy_name)
        playbook = self._strategy_playbook(response=response, strategy_name=strategy_name)
        top_option = (self._ranked_strategies(response) or [{}])[0]
        top_name = self._humanize_text(str(top_option.get("strategy_name") or "").strip())
        rank = self._as_int(option.get("rank")) if option else None
        return {
            "strategy_name": strategy_name,
            "current_rank": rank,
            "is_current_top_strategy": bool(rank == 1) if rank is not None else bool(top_name and StrategyPlaybookService.same_strategy(strategy_name, top_name)),
            "current_lead_strategy": top_name or None,
            "summary": playbook.get("summary"),
            "when_to_use": playbook.get("when_to_use"),
            "primary_actions": list(playbook.get("primary_actions") or []),
            "success_metrics": list(playbook.get("success_metrics") or []),
            "watchouts": playbook.get("watchouts"),
            "deterministic_rationale": playbook.get("deterministic_rationale"),
            "expected_revenue_impact_pct": option.get("expected_revenue_impact_pct") if option else None,
            "expected_margin_impact_pct": option.get("expected_margin_impact_pct") if option else None,
            "risk_reduction_score": option.get("risk_reduction_score") if option else None,
            "probability_of_success": option.get("probability_of_success") if option else None,
        }

    @staticmethod
    def _artifact_request(question: str) -> Dict[str, Any]:
        normalized = re.sub(r"\s+", " ", str(question or "").strip().lower())
        if any(
            token in normalized
            for token in (
                "what would you tell the ceo",
                "ceo in one paragraph",
                "one paragraph",
                "board-ready summary",
                "board ready summary",
                "five lines",
                "5 lines",
                "plain executive language",
            )
        ):
            return {"requested": False, "type": ""}
        artifact_type = ""
        if any(token in normalized for token in ("graph", "chart", "plot", "visual")):
            artifact_type = "graph"
        elif "table" in normalized or "matrix" in normalized:
            artifact_type = "table"
        elif any(token in normalized for token in ("report", "manager", "memo")):
            artifact_type = "report"
        elif "summary" in normalized or "brief" in normalized:
            artifact_type = "report" if "manager" in normalized else ""
        elif "slide" in normalized or "deck" in normalized:
            artifact_type = "slide"
        return {
            "requested": bool(artifact_type),
            "type": artifact_type,
        }

    @staticmethod
    def _is_monthly_revenue_trend_request(question: str) -> bool:
        normalized = re.sub(r"\s+", " ", str(question or "").strip().lower())
        if not any(token in normalized for token in ("graph", "chart", "plot", "bar", "line", "trend")):
            return False
        if "monthly" not in normalized and "month by month" not in normalized and "by month" not in normalized:
            return False
        return any(token in normalized for token in ("revenue", "sales", "growth", "orders", "trend"))

    def _monthly_revenue_trend_spec(self, *, question: str, response: Dict[str, Any]) -> Dict[str, Any] | None:
        company_id = self._as_int(((response.get("meta") or {}) if isinstance(response.get("meta"), dict) else {}).get("company_id"))
        next_step = ""
        if isinstance(response.get("recommended_next_step"), dict):
            next_step = self._business_next_step_text(str((response.get("recommended_next_step") or {}).get("reason") or "").strip())
        if company_id is None:
            return {
                "type": "graph",
                "chart_type": "unavailable",
                "title": "Monthly Revenue Trend",
                "interpretation": "Monthly revenue trend data is not available in the current assistant context.",
                "next_step": next_step,
            }

        try:
            trend = KPIEngine(self.db).monthly_trend(company_id=company_id)
        except Exception:  # noqa: BLE001
            trend = []
        if not isinstance(trend, list) or not trend:
            return {
                "type": "graph",
                "chart_type": "unavailable",
                "title": "Monthly Revenue Trend",
                "interpretation": "Monthly revenue trend data is not available in the current dataset.",
                "next_step": next_step,
            }

        data: List[Dict[str, Any]] = []
        for row in trend[-12:]:
            if not isinstance(row, dict):
                continue
            year = self._as_int(row.get("year"))
            month = self._as_int(row.get("month"))
            revenue = self._as_float(row.get("revenue"))
            if year is None or month is None or revenue is None:
                continue
            data.append(
                {
                    "label": f"{year}-{month:02d}",
                    "revenue": round(revenue, 2),
                    "orders": self._as_int(row.get("orders")),
                    "growth_rate": self._as_float(row.get("growth_rate")),
                }
            )

        if not data:
            return {
                "type": "graph",
                "chart_type": "unavailable",
                "title": "Monthly Revenue Trend",
                "interpretation": "Monthly revenue trend data is not available in a graph-ready form.",
                "next_step": next_step,
            }

        first_revenue = self._as_float(data[0].get("revenue"))
        last_revenue = self._as_float(data[-1].get("revenue"))
        avg_revenue = sum(self._as_float(item.get("revenue")) or 0.0 for item in data) / max(1, len(data))
        revenue_values = [self._as_float(item.get("revenue")) or 0.0 for item in data]
        variance = sum((value - avg_revenue) ** 2 for value in revenue_values) / max(1, len(revenue_values))
        std_dev = math.sqrt(variance)
        coeff_var = (std_dev / avg_revenue) if avg_revenue else 0.0
        opening_avg = sum(revenue_values[:3]) / min(3, len(revenue_values))
        closing_avg = sum(revenue_values[-3:]) / min(3, len(revenue_values))

        if coeff_var >= 0.15 and closing_avg < opening_avg * 0.95:
            trend_summary = "Monthly revenue is volatile with a weaker finish into the latest quarter."
        elif coeff_var >= 0.15:
            trend_summary = "Monthly revenue is volatile rather than steadily trending in one direction."
        elif closing_avg > opening_avg * 1.05:
            trend_summary = "Monthly revenue is improving across the displayed period."
        elif closing_avg < opening_avg * 0.95:
            trend_summary = "Monthly revenue finishes the period below the earlier run rate."
        else:
            trend_summary = "Monthly revenue is relatively stable across the displayed period."

        interpretation = (
            f"{trend_summary} "
            f"The latest month is {self._format_currency(last_revenue or 0.0)} against an average of {self._format_currency(avg_revenue)} across the displayed period."
        )
        return {
            "type": "graph",
            "answer_contract": "artifact_chart",
            "chart_type": "monthly_revenue_bar",
            "title": "Monthly Revenue Trend",
            "data": data,
            "interpretation": interpretation,
            "next_step": next_step,
        }

    @staticmethod
    def _artifact_prefers_strategy_tradeoffs(*, question: str, source: Dict[str, Any]) -> bool:
        normalized = re.sub(r"\s+", " ", str(question or "").strip().lower())
        source_question = re.sub(r"\s+", " ", str(source.get("question") or "").strip().lower())
        combined = f"{normalized} {source_question}".strip()
        return any(
            token in combined
            for token in (
                "compare the top strategies",
                "compare strategies",
                "strategy tradeoff",
                "tradeoff",
                "side by side",
                "highest upside",
                "safest option",
                "which strategy",
                "top strategy",
            )
        )

    def _artifact_report_summary(self, *, source: Dict[str, Any]) -> Dict[str, str]:
        key_finding = self._humanize_text(
            str(source.get("key_finding") or self._derive_key_finding(source) or source.get("problem") or "").strip()
        )
        if key_finding.lower().startswith("the best current strategy is") or key_finding.lower().startswith("the single most important decision is"):
            dominant_driver_key = self._dominant_driver_key(source)
            impact = source.get("impact") or {}
            supporting_metrics = source.get("supporting_metrics") or {}
            top_sku_share = self._as_float(
                impact.get("top1_sku_share_percent"),
                supporting_metrics.get("top1_sku_share_percent"),
                self._driver_evidence_value(response=source, driver_keys=("sku_dependency_risk", "revenue_fragility_index"), evidence_keys=("top1_share",)),
            )
            top_customer_share = self._as_float(impact.get("top_customer_share_percent"), supporting_metrics.get("top_customer_share_percent"))
            top_city_share = self._as_float(impact.get("top_city_share_percent"), supporting_metrics.get("top_city_share_percent"))
            key_finding = self._risk_diagnosis_key_finding(
                dominant_driver_key=dominant_driver_key,
                dominant_driver=self._dominant_driver_label(source),
                top_sku_share=top_sku_share,
                top_customer_share=top_customer_share,
                top_city_share=top_city_share,
            )
        cause = self._humanize_text(
            str(source.get("cause") or self._derive_business_cause(source) or "").strip()
        )
        recommended_decision = self._humanize_text(str(source.get("recommended_decision") or "").strip())
        expected_outcome = dict(source.get("expected_outcome") or {}) if isinstance(source.get("expected_outcome"), dict) else {}
        modeled_effect = self._artifact_modeled_effect(source=source)
        potential_impact = modeled_effect or self._humanize_text(
            str(expected_outcome.get("expected_outcome_summary") or source.get("potential_impact") or "").strip()
        )
        next_step = self._business_next_step_text(
            str((source.get("recommended_next_step") or {}).get("reason") or "").strip()
            if isinstance(source.get("recommended_next_step"), dict)
            else ""
        )
        return {
            "key_finding": key_finding,
            "cause": cause,
            "recommended_decision": recommended_decision,
            "potential_impact": potential_impact,
            "next_step": next_step,
        }

    def _artifact_modeled_effect(self, *, source: Dict[str, Any]) -> str:
        expected_outcome = dict(source.get("expected_outcome") or {}) if isinstance(source.get("expected_outcome"), dict) else {}
        option = self._strategy_option(response=source, strategy_name=str(source.get("recommended_decision") or "").strip())
        revenue = self._as_float(
            expected_outcome.get("expected_revenue_impact_pct"),
            expected_outcome.get("projected_revenue_recovery_pct"),
            expected_outcome.get("projected_revenue_delta_pct"),
            option.get("expected_revenue_impact_pct") if isinstance(option, dict) else None,
        )
        margin_pct = self._as_float(
            expected_outcome.get("expected_margin_impact_pct"),
            option.get("expected_margin_impact_pct") if isinstance(option, dict) else None,
        )
        margin_bps = self._as_float(
            expected_outcome.get("expected_margin_recovery_bps"),
            expected_outcome.get("projected_margin_delta_bps"),
        )
        downside = self._as_float(expected_outcome.get("projected_downside_reduction_pct"))
        parts: List[str] = []
        if revenue is not None:
            parts.append(f"{self._format_percent(revenue, 1)} modeled revenue improvement")
        if margin_pct is not None:
            parts.append(f"{self._format_percent(margin_pct, 1)} modeled margin improvement")
        elif margin_bps is not None:
            parts.append(f"{round(margin_bps):.0f} BPS modeled margin improvement")
        if downside is not None:
            parts.append(f"about {self._format_percent(downside, 1)} modeled downside improvement")
        if not parts:
            return ""
        if len(parts) == 1:
            return f"Current modeling suggests {parts[0]} if execution holds."
        return f"Current modeling suggests {', '.join(parts[:-1])}, and {parts[-1]} if execution holds."

    @staticmethod
    def _business_next_step_text(text: str) -> str:
        cleaned = str(text or "").strip()
        if not cleaned:
            return cleaned
        replacements = (
            ("Open Decision Scenarios to ", ""),
            ("Use Decision Scenarios to ", ""),
            ("Open Risk Drivers to ", ""),
            ("Use Business Health to ", ""),
            ("Review the forecast context in Business Health, then ", "Review the forecast context, then "),
            ("in Business Health", ""),
            ("in Risk Drivers", ""),
            ("in Shock Simulator", ""),
            ("in Decision Scenarios", ""),
        )
        for src, dst in replacements:
            cleaned = cleaned.replace(src, dst)
        cleaned = re.sub(r"\s{2,}", " ", cleaned).strip()
        return cleaned[:1].upper() + cleaned[1:] if cleaned else cleaned

    def _public_action_label(self, *, label: str, reason: str) -> str:
        normalized = str(label or "").strip().lower()
        cleaned_reason = self._business_next_step_text(reason)
        if "onboarding" in normalized:
            return "Complete onboarding"
        if "risk drivers" in normalized:
            return "Review structural driver"
        if "business health" in normalized:
            return "Review forecast context"
        if "shock simulator" in normalized:
            return "Track queued simulation"
        if "decision scenarios" in normalized:
            if "queued" in cleaned_reason.lower() or "wait for the deterministic result" in cleaned_reason.lower():
                return "Compare options when ready"
            if "pressure-test" in cleaned_reason.lower() or "pressure test" in cleaned_reason.lower():
                return "Validate next move"
            return "Compare deterministic options"
        cleaned_label = re.sub(r"^(open|use)\s+", "", str(label or "").strip(), flags=re.IGNORECASE).strip()
        if cleaned_label:
            return self._humanize_text(cleaned_label)
        if cleaned_reason:
            short_reason = re.split(r"[,.]| then ", cleaned_reason, maxsplit=1, flags=re.IGNORECASE)[0].strip()
            return self._humanize_text(short_reason) if short_reason else "Validate next move"
        return "Validate next move"

    def _sanitize_public_action(self, value: Any) -> Dict[str, str] | None:
        if not isinstance(value, dict):
            return None
        label = self._public_action_label(
            label=str(value.get("label") or "").strip(),
            reason=str(value.get("reason") or "").strip(),
        )
        reason = self._business_next_step_text(str(value.get("reason") or "").strip())
        sanitized = {
            "label": label,
            "reason": reason,
        }
        compact = {key: entry for key, entry in sanitized.items() if str(entry or "").strip()}
        return compact or None

    def _sanitize_public_main_drivers(self, value: Any) -> List[str] | None:
        drivers = value if isinstance(value, list) else []
        sanitized: List[str] = []
        seen: set[str] = set()
        for item in drivers:
            text = self._humanize_text(str(item or "").strip())
            if not text:
                continue
            lowered = text.lower()
            if "offers the strongest deterministic improvement path" in lowered:
                continue
            if "requested strategic shock" in lowered or "scenario perturbation" in lowered:
                continue
            if lowered in seen:
                continue
            seen.add(lowered)
            sanitized.append(text)
        return sanitized or None

    def _sanitize_public_supporting_metrics(self, *, response: Dict[str, Any], value: Any) -> Dict[str, Any] | None:
        if not isinstance(value, dict):
            return None
        sanitized = dict(value)
        answer_contract = self._current_answer_contract(response)
        if answer_contract not in {"strategy_comparison", "artifact_chart"}:
            sanitized.pop("ranked_strategies", None)
        return sanitized or None

    def _sanitize_public_response_contract(self, *, response: Dict[str, Any]) -> None:
        next_step = self._sanitize_public_action(response.get("recommended_next_step"))
        if next_step:
            response["recommended_next_step"] = next_step
        elif "recommended_next_step" in response:
            response.pop("recommended_next_step", None)

        for internal_key in ("tool_trace", "tool_plan", "tool_results", "answer"):
            response.pop(internal_key, None)
        response["navigation_actions"] = []

        main_drivers = self._sanitize_public_main_drivers(response.get("main_drivers"))
        if main_drivers is not None:
            response["main_drivers"] = main_drivers

        supporting_metrics = self._sanitize_public_supporting_metrics(
            response=response,
            value=response.get("supporting_metrics"),
        )
        if supporting_metrics is not None:
            response["supporting_metrics"] = supporting_metrics

        expected_outcome = dict(response.get("expected_outcome") or {}) if isinstance(response.get("expected_outcome"), dict) else None
        if expected_outcome is not None:
            if self._current_answer_contract(response) == "named_strategy_execution":
                expected_outcome.pop("current_lead_strategy", None)
            response["expected_outcome"] = expected_outcome

        assumptions = response.get("assumptions")
        if not isinstance(assumptions, dict):
            return
        snapshot = assumptions.get("active_result_snapshot")
        if not isinstance(snapshot, dict):
            return
        sanitized_snapshot = dict(snapshot)
        snapshot_drivers = self._sanitize_public_main_drivers(sanitized_snapshot.get("main_drivers"))
        if snapshot_drivers is not None:
            sanitized_snapshot["main_drivers"] = snapshot_drivers
        else:
            sanitized_snapshot.pop("main_drivers", None)
        next_step_snapshot = self._sanitize_public_action(sanitized_snapshot.get("recommended_next_step"))
        if next_step_snapshot:
            sanitized_snapshot["recommended_next_step"] = next_step_snapshot
        else:
            sanitized_snapshot.pop("recommended_next_step", None)
        sanitized_snapshot.pop("navigation_actions", None)
        snapshot_metrics = self._sanitize_public_supporting_metrics(
            response=response,
            value=sanitized_snapshot.get("supporting_metrics"),
        )
        if snapshot_metrics is not None:
            sanitized_snapshot["supporting_metrics"] = snapshot_metrics
        else:
            sanitized_snapshot.pop("supporting_metrics", None)
        snapshot_outcome = (
            dict(sanitized_snapshot.get("expected_outcome") or {})
            if isinstance(sanitized_snapshot.get("expected_outcome"), dict)
            else None
        )
        if snapshot_outcome is not None and self._current_answer_contract(response) == "named_strategy_execution":
            snapshot_outcome.pop("current_lead_strategy", None)
            sanitized_snapshot["expected_outcome"] = snapshot_outcome
        assumptions["active_result_snapshot"] = sanitized_snapshot

    def _artifact_spec(self, *, question: str, response: Dict[str, Any]) -> Dict[str, Any] | None:
        artifact_request = self._artifact_request(question)
        if not artifact_request["requested"]:
            return None

        source = self._artifact_source(response)
        if artifact_request["type"] == "graph" and self._is_monthly_revenue_trend_request(question):
            monthly_trend_spec = self._monthly_revenue_trend_spec(question=question, response=source)
            if monthly_trend_spec:
                return monthly_trend_spec
        ranked = self._ranked_strategies(source)
        supporting_metrics = source.get("supporting_metrics") or {}
        impact = source.get("impact") or {}
        expected_outcome = source.get("expected_outcome") or {}
        next_step = self._business_next_step_text(
            str((source.get("recommended_next_step") or {}).get("reason") or "").strip()
            if isinstance(source.get("recommended_next_step"), dict)
            else ""
        )
        top_sku_share = self._as_float(impact.get("top1_sku_share_percent"), supporting_metrics.get("top1_sku_share_percent"))
        top_three_share = self._as_float(
            impact.get("top3_sku_share_percent"),
            supporting_metrics.get("top3_sku_share_percent"),
        )
        fragility = self._as_float(impact.get("revenue_fragility_index"), supporting_metrics.get("revenue_fragility_index"))
        health = self._as_float(impact.get("business_health_score"), supporting_metrics.get("business_health_score"))
        downside_probability = self._as_percent_value(
            impact.get("downside_probability_3m"),
            impact.get("downside_probability"),
            expected_outcome.get("downside_probability_3m"),
            supporting_metrics.get("downside_probability_3m"),
        )
        revenue_recovery = self._as_percent_value(
            impact.get("projected_revenue_delta_pct"),
            expected_outcome.get("expected_revenue_recovery_pct"),
            expected_outcome.get("expected_revenue_impact_pct"),
            supporting_metrics.get("expected_revenue_impact_pct"),
        )
        margin_recovery_bps = self._as_float(
            impact.get("projected_margin_delta_bps"),
            expected_outcome.get("expected_margin_recovery_bps"),
            supporting_metrics.get("expected_margin_recovery_bps"),
        )

        if artifact_request["type"] == "report":
            return {
                "type": "report",
                "answer_contract": "artifact_report",
                "title": "Manager Brief",
                "summary": self._artifact_report_summary(source=source),
            }

        if ranked and artifact_request["type"] in {"graph", "table"} and self._artifact_prefers_strategy_tradeoffs(question=question, source=source):
            rows = []
            for option in ranked[:3]:
                rows.append(
                    {
                        "strategy": self._humanize_text(str(option.get("strategy_name") or "").strip()),
                        "revenue_impact_pct": self._format_percent(self._as_float(option.get("expected_revenue_impact_pct")), 2)
                        if self._as_float(option.get("expected_revenue_impact_pct")) is not None
                        else None,
                        "risk_reduction_score": f"{self._as_float(option.get('risk_reduction_score')):.2f}"
                        if self._as_float(option.get("risk_reduction_score")) is not None
                        else None,
                        "probability_of_success": self._format_percent(
                            (self._as_float(option.get("probability_of_success")) or 0.0) * 100.0
                            if self._as_float(option.get("probability_of_success")) is not None
                            and self._as_float(option.get("probability_of_success")) <= 1.0
                            else self._as_float(option.get("probability_of_success")),
                            1,
                        )
                        if self._as_float(option.get("probability_of_success")) is not None
                        else None,
                    }
                )
            return {
                "type": artifact_request["type"],
                "answer_contract": "artifact_chart",
                "chart_type": "comparison_table" if artifact_request["type"] == "table" else "grouped_bar",
                "title": "Top Strategy Tradeoffs",
                "data": rows,
                "interpretation": "This artifact compares the top deterministic strategies on upside, risk reduction, and success probability.",
                "next_step": next_step,
            }

        outcome_percent_series = []
        if downside_probability is not None:
            outcome_percent_series.append({"metric": "Downside Probability", "value": round(downside_probability, 2), "unit": "%"})
        if revenue_recovery is not None:
            outcome_percent_series.append({"metric": "Revenue Recovery", "value": round(revenue_recovery, 2), "unit": "%"})

        concentration_breakdown = []
        if top_sku_share is not None:
            concentration_breakdown.append({"segment": "Top SKU", "value": round(top_sku_share, 2)})
            if top_three_share is not None and top_three_share > top_sku_share:
                concentration_breakdown.append({"segment": "Next 2 SKUs", "value": round(max(0.0, top_three_share - top_sku_share), 2)})
                concentration_breakdown.append({"segment": "Remaining SKU Mix", "value": round(max(0.0, 100.0 - top_three_share), 2)})
            else:
                concentration_breakdown.append({"segment": "Remaining SKU Mix", "value": round(max(0.0, 100.0 - top_sku_share), 2)})

        supporting_table = []
        if top_sku_share is not None:
            supporting_table.append({"metric": "Top SKU Share", "value": self._format_percent(top_sku_share, 2)})
        if top_three_share is not None:
            supporting_table.append({"metric": "Top 3 SKU Share", "value": self._format_percent(top_three_share, 2)})
        if margin_recovery_bps is not None:
            supporting_table.append({"metric": "Margin Recovery", "value": f"{round(margin_recovery_bps):.0f} BPS"})
        if fragility is not None:
            supporting_table.append({"metric": "Revenue Fragility Index", "value": f"{fragility:.1f}"})
        if health is not None:
            supporting_table.append({"metric": "Business Health Score", "value": f"{health:.1f}"})

        if not outcome_percent_series and not concentration_breakdown and not supporting_table:
            return None

        return {
            "type": artifact_request["type"],
            "answer_contract": "artifact_chart",
            "chart_type": "executive_metrics",
            "title": "Revenue Concentration Snapshot" if concentration_breakdown else self._humanize_text(str(source.get("question") or question or "Executive Risk Snapshot").strip()),
            "outcome_percent_series": outcome_percent_series,
            "concentration_breakdown": concentration_breakdown,
            "supporting_table": supporting_table,
            "interpretation": self._humanize_text(
                str(source.get("strategic_insight") or source.get("potential_impact") or "This artifact shows the key drivers behind the current decision.").strip()
            ),
            "next_step": next_step,
        }

    def _artifact_source(self, response: Dict[str, Any]) -> Dict[str, Any]:
        snapshot = self._active_result_snapshot(response)
        if not snapshot:
            return response

        merged = dict(response)
        for key in (
            "question",
            "key_finding",
            "cause",
            "potential_impact",
            "strategic_insight",
            "recommended_decision",
        ):
            if snapshot.get(key):
                merged[key] = snapshot.get(key)
        if isinstance(snapshot.get("main_drivers"), list):
            merged["main_drivers"] = list(snapshot.get("main_drivers") or [])
        if isinstance(snapshot.get("recommended_next_step"), dict):
            merged["recommended_next_step"] = dict(snapshot.get("recommended_next_step") or {})
        if isinstance(snapshot.get("expected_outcome"), dict):
            merged["expected_outcome"] = dict(snapshot.get("expected_outcome") or {})
        if isinstance(snapshot.get("impact"), dict):
            merged["impact"] = dict(snapshot.get("impact") or {})
        if isinstance(snapshot.get("supporting_metrics"), dict):
            merged["supporting_metrics"] = dict(snapshot.get("supporting_metrics") or {})
        return merged

    def _render_artifact_narrative(self, *, spec: Dict[str, Any], response: Dict[str, Any]) -> str:
        artifact_type = str(spec.get("type") or "").strip().lower()
        if artifact_type == "report":
            summary = dict(spec.get("summary") or {})
            lines = [
                "**Manager Brief**",
                f"- **Revenue risk:** {summary.get('key_finding')}",
                f"- **Why now:** {summary.get('cause')}",
                f"- **Recommended action:** {summary.get('recommended_decision')}",
                f"- **Expected effect:** {summary.get('potential_impact')}",
            ]
            next_step = str(summary.get("next_step") or "").strip()
            if next_step:
                lines.append(f"- **Immediate next step:** {next_step}")
            return "\n".join(line for line in lines if line and not line.endswith(": "))

        if artifact_type == "graph":
            if str(spec.get("chart_type") or "").strip().lower() == "unavailable":
                lines = ["**Graph-ready artifact**", ""]
                lines.append(str(spec.get("interpretation") or "The requested chart data is not available.").strip())
                next_step = str(spec.get("next_step") or "").strip()
                if next_step:
                    lines.extend(["", f"**Next step:** {next_step}"])
                return "\n".join(lines)

            if str(spec.get("chart_type") or "").strip().lower() == "monthly_revenue_bar":
                rows = spec.get("data") if isinstance(spec.get("data"), list) else []
                labels = ", ".join(f"\"{str(item.get('label') or '')}\"" for item in rows)
                values = ", ".join(str(round(self._as_float(item.get("revenue")) or 0.0, 2)) for item in rows)
                axis_max = max((self._as_float(item.get("revenue")) or 0.0) for item in rows) if rows else 0.0
                axis_max = max(10, int(math.ceil(axis_max / 1000.0) * 1000))
                lines = [
                    "**Graph-ready artifact**",
                    "",
                    "```mermaid",
                    "xychart-beta",
                    f"    title \"{spec.get('title') or 'Monthly Revenue Trend'}\"",
                    f"    x-axis [{labels}]",
                    f"    y-axis \"Revenue\" 0 --> {axis_max}",
                    f"    bar [{values}]",
                    "```",
                    "",
                    "| Month | Revenue |",
                    "|---|---:|",
                ]
                for item in rows:
                    lines.append(f"| {item.get('label') or 'N/A'} | {self._format_currency(self._as_float(item.get('revenue')) or 0.0)} |")
                interpretation = str(spec.get("interpretation") or "").strip()
                if interpretation:
                    lines.extend(["", f"**Short read:** {interpretation}"])
                next_step = str(spec.get("next_step") or "").strip()
                if next_step:
                    lines.extend(["", f"**Next step:** {next_step}"])
                return "\n".join(lines)

            ranked = spec.get("data") if isinstance(spec.get("data"), list) else []
            if ranked and isinstance(ranked[0], dict) and "strategy" in ranked[0]:
                strategies = ranked[:3]
                x_labels = ", ".join(f"\"{str(item.get('strategy') or '')[:18]}\"" for item in strategies)
                bar_values = ", ".join(
                    str(round(self._as_float(str(item.get("revenue_impact_pct") or "").replace("%", "")) or 0.0, 2))
                    for item in strategies
                )
                lines = [
                    "```mermaid",
                    "xychart-beta",
                    f"    title \"{spec.get('title') or 'Top Strategy Revenue Impact'}\"",
                    f"    x-axis [{x_labels}]",
                    "    y-axis \"Revenue Impact %\" 0 --> 5",
                    f"    bar [{bar_values}]",
                    "```",
                    "",
                    "| Strategy | Revenue Impact | Risk Reduction | Probability of Success |",
                    "|---|---:|---:|---:|",
                ]
                for item in strategies:
                    lines.append(
                        f"| {item.get('strategy') or 'N/A'} | {item.get('revenue_impact_pct') or 'N/A'} | "
                        f"{item.get('risk_reduction_score') or 'N/A'} | {item.get('probability_of_success') or 'N/A'} |"
                    )
                interpretation = str(spec.get("interpretation") or "").strip()
                if interpretation:
                    lines.extend(["", f"**Short read:** {interpretation}"])
                next_step = str(spec.get("next_step") or "").strip()
                if next_step:
                    lines.extend(["", f"**Next step:** {next_step}"])
                return "\n".join(lines)

            outcome_series = spec.get("outcome_percent_series") if isinstance(spec.get("outcome_percent_series"), list) else []
            concentration_breakdown = spec.get("concentration_breakdown") if isinstance(spec.get("concentration_breakdown"), list) else []
            supporting_table = spec.get("supporting_table") if isinstance(spec.get("supporting_table"), list) else []
            lines = ["**Graph-ready artifact**", ""]
            if outcome_series:
                axis_max = max((self._as_float(item.get("value")) or 0.0) for item in outcome_series)
                axis_max = max(10, int(math.ceil(axis_max / 10.0) * 10))
                labels = ", ".join(f"\"{str(item.get('metric') or '')}\"" for item in outcome_series)
                values = ", ".join(str(round(self._as_float(item.get("value")) or 0.0, 2)) for item in outcome_series)
                lines.extend(
                    [
                        "```mermaid",
                        "xychart-beta",
                        f"    title \"{spec.get('title') or 'Scenario Outcome Metrics'}\"",
                        f"    x-axis [{labels}]",
                        f"    y-axis \"%\" 0 --> {axis_max}",
                        f"    bar [{values}]",
                        "```",
                        "",
                    ]
                )
            if concentration_breakdown:
                lines.extend(
                    [
                        "```mermaid",
                        "pie title Revenue Concentration",
                    ]
                )
                for item in concentration_breakdown:
                    lines.append(f"    \"{item.get('segment')}\" : {round(self._as_float(item.get('value')) or 0.0, 2)}")
                lines.extend(["```", ""])
            if supporting_table:
                lines.extend(
                    [
                        "| Metric | Value |",
                        "|---|---:|",
                    ]
                )
                for item in supporting_table:
                    lines.append(f"| {item.get('metric') or 'Metric'} | {item.get('value') or 'N/A'} |")
            interpretation = str(spec.get("interpretation") or "").strip()
            if interpretation:
                lines.extend(["", f"**Short read:** {interpretation}"])
            next_step = str(spec.get("next_step") or "").strip()
            if next_step:
                lines.extend(["", f"**Next step:** {next_step}"])
            return "\n".join(lines)

        if artifact_type == "table":
            data = spec.get("data") if isinstance(spec.get("data"), list) else []
            if data and isinstance(data[0], dict) and "strategy" in data[0]:
                lines = [
                    f"**{spec.get('title') or 'Top Strategy Tradeoffs'}**",
                    "",
                    "| Strategy | Revenue Impact | Risk Reduction | Probability of Success |",
                    "|---|---:|---:|---:|",
                ]
                for item in data[:3]:
                    lines.append(
                        f"| {item.get('strategy') or 'N/A'} | {item.get('revenue_impact_pct') or 'N/A'} | "
                        f"{item.get('risk_reduction_score') or 'N/A'} | {item.get('probability_of_success') or 'N/A'} |"
                    )
                return "\n".join(lines)
        return self._build_executive_narrative(response=response)

    def _result_state(self, response: Dict[str, Any]) -> str:
        if self._is_pending_simulation(response):
            return "queued"
        status = str(response.get("job_status") or (response.get("impact") or {}).get("job_status") or "").strip().lower()
        if status in {"failed", "error"}:
            return "failed"
        if str(response.get("confidence_level") or "").strip().lower() == "blocked":
            return "failed"
        return "completed"

    def _attach_decision_copilot_contract(self, *, response: Dict[str, Any]) -> None:
        provenance = response.get("provenance") or {}
        is_pending = self._is_pending_simulation(response)
        response["cause"] = self._derive_business_cause(response)
        response["strategic_insight"] = (
            self._derive_pending_strategic_insight(response) if is_pending else self._derive_strategic_insight(response)
        )
        response["key_finding"] = self._derive_pending_key_finding(response) if is_pending else self._derive_key_finding(response)
        response["main_drivers"] = self._extract_pending_drivers(response) if is_pending else self._extract_main_drivers(response)
        response["potential_impact"] = (
            self._summarize_pending_impact(response) if is_pending else self._summarize_potential_impact(response)
        )
        response["decision_priority"] = self._derive_decision_priority(response)
        response["confidence"] = {
            "label": response.get("confidence_level") or provenance.get("confidence_level") or "guided",
            "reliability_score": provenance.get("reliability_score"),
            "staleness_label": provenance.get("staleness_label"),
            "requires_refresh": bool(provenance.get("requires_refresh")),
        }
        # Reconcile answer-level confidence with provenance-level confidence
        # so the executive surface never reads as "Confidence: high" while
        # Data Coverage flags low data trust.
        self._reconcile_confidence_with_provenance(response=response, provenance=provenance)
        response["confidence_interpretation"] = self._confidence_interpretation(response)
        response["data_coverage"] = {
            "window_start": provenance.get("data_window_start"),
            "window_end": provenance.get("data_window_end"),
            "days": provenance.get("data_coverage_days"),
            "last_calculated_at": provenance.get("last_calculated_at"),
            "provenance_summary": self._provenance_summary_without_confidence(provenance),
        }
        response["recommended_next_step"] = self._recommended_next_step(response)
        response["expected_outcome"] = self._normalize_expected_outcome(response)
        if is_pending:
            response["follow_up_questions"] = self._pending_follow_up_questions(response)
        else:
            # Completed answers must use the post-result follow-up set, not
            # whatever queued prompts the hybrid agent emitted before the
            # async run finished. Failed responses are re-shaped later in
            # ``_apply_failed_contract`` and override these again.
            response["follow_up_questions"] = self._completed_follow_up_questions(response)
        # Strip / rewrite low-risk wording from completed-state narratives
        # whenever the deterministic downside is above the safety threshold.
        if not is_pending:
            self._apply_language_safety_to_completed(response=response)
            self._apply_completed_causal_bridge(response=response)
        response["navigation_actions"] = self._merge_navigation_actions(
            primary=response["recommended_next_step"],
            actions=list(response.get("navigation_actions") or []),
        )

    # --- result-state contract helpers ----------------------------------------

    def _scenario_trigger(self, response: Dict[str, Any]) -> ScenarioTrigger:
        """Build the shared ``ScenarioTrigger`` from the response context."""

        question = str(
            response.get("question")
            or ((response.get("meta") or {}).get("question") if isinstance(response.get("meta"), dict) else "")
            or ""
        )
        assumptions = response.get("assumptions") or {}
        return ScenarioTrigger.from_question(
            question,
            active_recommendation=str(assumptions.get("active_recommendation") or "").strip() or None,
            follow_up_mode=str(assumptions.get("follow_up_mode") or "").strip() or None,
        )

    def _completed_follow_up_questions(self, response: Dict[str, Any]) -> List[str]:
        """Return the post-result follow-up set for completed states."""

        existing = response.get("follow_up_questions") or []
        joined = " ".join(str(item) for item in existing).lower()
        # Keep existing only when they already look like post-result questions
        # (contain "compare", "another", or "prioritize") and don't look like
        # queued-state placeholders.
        queued_markers = ("while the run completes", "queued", "completes")
        completed_markers = ("compare", "another", "prioritize")
        looks_queued = any(m in joined for m in queued_markers) if existing else False
        looks_completed = any(m in joined for m in completed_markers) if existing else False
        if existing and looks_completed and not looks_queued:
            return list(existing)
        trigger = self._scenario_trigger(response)
        return state_follow_ups("completed", trigger)

    def _failed_follow_up_questions(self, response: Dict[str, Any]) -> List[str]:
        trigger = self._scenario_trigger(response)
        return state_follow_ups("failed", trigger)

    def _apply_completed_causal_bridge(self, *, response: Dict[str, Any]) -> None:
        """Inject the explicit churn → driver causal bridge sentence when the
        scenario trigger and dominant deterministic driver disagree.

        The bridge is appended (not replacing) the existing strategic insight
        and cause sentences so the deterministic narrative remains visible.
        """

        trigger = self._scenario_trigger(response)
        dominant_driver = self._dominant_driver_label(response)
        bridge = causal_bridge_sentence(trigger, dominant_driver)
        if not bridge:
            return

        def _merge(existing: str | None, sentence: str) -> str:
            base = str(existing or "").strip()
            if not base:
                return sentence
            if sentence.lower() in base.lower():
                return base
            return f"{base} {sentence}".strip()

        response["strategic_insight"] = _merge(response.get("strategic_insight"), bridge)
        response["cause"] = _merge(response.get("cause"), bridge)

    def _apply_language_safety_to_completed(self, *, response: Dict[str, Any]) -> None:
        """Drop low-risk wording from completed narratives when the deterministic
        downside probability is actually elevated.

        The threshold lives in :class:`LanguageSafety` and is the single place
        that decides whether ``"contained"`` / ``"manageable downside"`` /
        ``"remains low"`` are acceptable.
        """

        impact = response.get("impact") or {}
        supporting_metrics = response.get("supporting_metrics") or {}
        expected_outcome = response.get("expected_outcome") or {}
        downside = self._as_float(
            impact.get("downside_probability_3m"),
            supporting_metrics.get("downside_probability_3m"),
            expected_outcome.get("downside_probability_3m"),
        )
        if downside is None or LanguageSafety.is_low_risk_downside(downside):
            return
        for field in ("strategic_insight", "potential_impact", "key_finding", "cause", "confidence_interpretation"):
            value = response.get(field)
            if isinstance(value, str) and value:
                response[field] = LanguageSafety.forbid_containment_language(value, downside)

    def _reconcile_confidence_with_provenance(
        self,
        *,
        response: Dict[str, Any],
        provenance: Dict[str, Any],
    ) -> None:
        """Downgrade the answer-level confidence label when provenance flags
        low data trust.

        The previous behaviour allowed responses such as
        ``"Confidence: high"`` to render alongside a Data Coverage block that
        called confidence low — a contradiction the spec explicitly forbids.
        """

        provenance_label = str(provenance.get("confidence_level") or "").strip().lower()
        if provenance_label not in {"low", "guarded"}:
            return
        confidence = response.get("confidence") or {}
        answer_label = str(confidence.get("label") or response.get("confidence_level") or "").strip().lower()
        if answer_label in {"high", "medium"}:
            confidence["label"] = "guarded"
            response["confidence"] = confidence
            response["confidence_level"] = "guarded"

    def _apply_failed_contract(self, *, response: Dict[str, Any], question: str) -> None:
        """Reshape the response when the underlying simulation did not complete.

        Failed responses must:
          * State the simulation did not complete.
          * Avoid pretending a deterministic result exists.
          * Recommend the safest retry / review action.
          * Use the failed-state follow-up set (retry / inspect / baseline).
        """

        _ = question  # passed for symmetry with other contract appliers
        trigger = self._scenario_trigger(response)
        response["result_state"] = "failed"

        finding = failed_key_finding(trigger)
        response["problem"] = finding
        response["key_finding"] = finding
        response["cause"] = (
            "The deterministic engine did not return a usable result for the requested run, "
            "so no executive recommendation has been issued."
        )
        response["strategic_insight"] = failed_strategic_insight(trigger)
        response["potential_impact"] = (
            "No deterministic downside or revenue figure is available for the failed run. "
            "Treat the queued narrative as setup context only."
        )
        response["recommended_decision"] = failed_recommended_decision(trigger)
        response["decision_priority"] = (
            "Medium - the simulation must complete cleanly before any mitigation decision can be locked in."
        )
        response["confidence"] = {
            "label": "failed",
            "reliability_score": None,
            "staleness_label": (response.get("confidence") or {}).get("staleness_label"),
            "requires_refresh": True,
        }
        response["confidence_level"] = "failed"
        response["confidence_interpretation"] = (
            "No deterministic confidence is available because the requested simulation did not complete."
        )
        # Drop fabricated downside / revenue numbers that the queued template
        # may have populated before we knew the run had failed.
        impact = dict(response.get("impact") or {})
        for key in ("downside_probability_3m", "expected_total_revenue_3m", "projected_revenue_delta_pct"):
            if key in impact:
                impact[key] = None
        impact["job_status"] = "failed"
        response["impact"] = impact
        response["follow_up_questions"] = self._failed_follow_up_questions(response)
        response["main_drivers"] = filter_structural_drivers(
            queued_main_drivers(
                trigger,
                dominant_driver=None,
                concentration_drivers=None,
            )
        ) or [trigger.descriptor.title() + " — simulation did not complete"]
        response["recommended_next_step"] = {
            "label": "Open Decision Scenarios"
            if trigger.module_phrase == "scenario"
            else "Open Shock Simulator",
            "path": "/dashboard/decision-scenarios"
            if trigger.module_phrase == "scenario"
            else "/dashboard/shock-simulator",
            "reason": (
                f"The {trigger.label} simulation did not complete. Review the setup and inputs "
                "before retrying the run."
            ),
        }

    def _apply_follow_up_mode_contract(self, *, response: Dict[str, Any]) -> None:
        if self._answer_contract_locks_follow_up(response):
            return
        mode = self._follow_up_mode(response)
        if not mode or self._is_pending_simulation(response) and mode != "simulate_recommendation":
            return

        if mode == "next_step_recommendation":
            self._apply_next_step_recommendation_contract(response=response)
            return
        if mode == "compare_strategies":
            self._apply_compare_strategies_contract(response=response)
            return
        if mode == "prioritize_objective":
            self._apply_prioritize_objective_contract(response=response)
            return
        if mode == "ask_for_alternative":
            self._apply_alternative_strategy_contract(response=response)
            return
        if mode == "explain_strategy_option":
            self._apply_explain_strategy_option_contract(response=response)
            return
        if mode == "explain_recommendation":
            self._apply_explain_recommendation_contract(response=response)
            return
        if mode == "artifact_creation":
            self._apply_artifact_creation_contract(response=response)

    @staticmethod
    def _follow_up_mode(response: Dict[str, Any]) -> str:
        intent = response.get("intent") or {}
        entities = intent.get("entities") or {}
        if isinstance(entities, dict):
            mode = str(entities.get("follow_up_mode") or "").strip()
            if mode:
                return mode
        assumptions = response.get("assumptions") or {}
        return str(assumptions.get("follow_up_mode") or "").strip()

    @staticmethod
    def _current_answer_contract(response: Dict[str, Any]) -> str:
        expected_outcome = response.get("expected_outcome") or {}
        if not isinstance(expected_outcome, dict):
            return ""
        return str(expected_outcome.get("answer_contract") or "").strip()

    def _answer_contract_locks_follow_up(self, response: Dict[str, Any]) -> bool:
        return self._current_answer_contract(response) in {
            "named_strategy_execution",
            "strategy_comparison",
            "async_scenario",
            "single_decision",
            "forecast_trust",
            "forecast_risk_diagnosis",
            "weekly_monitoring",
            "executive_ceo_brief",
            "executive_board_brief",
            "executive_plain_english",
        }

    @staticmethod
    def _normalized_question(response: Dict[str, Any]) -> str:
        return re.sub(
            r"\s+",
            " ",
            str(
                response.get("question")
                or ((response.get("meta") or {}) if isinstance(response.get("meta"), dict) else {}).get("question")
                or ""
            ).strip().lower(),
        )

    def _requested_strategy_name(self, response: Dict[str, Any]) -> str:
        assumptions = response.get("assumptions") or {}
        requested = str(assumptions.get("requested_strategy") or "").strip()
        if requested:
            matched = StrategyPlaybookService.match_strategy_name(requested, candidates=self._strategy_candidates(response))
            if matched:
                return self._humanize_text(matched)
        matched = StrategyPlaybookService.match_strategy_name(
            self._normalized_question(response),
            candidates=self._strategy_candidates(response),
        )
        return self._humanize_text(matched)

    def _apply_intent_contract(self, *, response: Dict[str, Any]) -> None:
        if self._uses_named_strategy_execution_contract(response):
            self._apply_named_strategy_execution_contract(response=response)
            return
        if self._uses_forecast_trust_contract(response):
            self._apply_forecast_trust_contract(response=response)
            return
        if self._uses_single_decision_contract(response):
            self._apply_single_decision_contract(response=response)
            return
        if self._uses_next_quarter_revenue_risk_contract(response):
            self._apply_next_quarter_revenue_risk_contract(response=response)
            return
        if self._uses_weekly_monitoring_contract(response):
            self._apply_weekly_monitoring_contract(response=response)
            return
        if self._uses_async_scenario_contract(response):
            self._apply_async_scenario_contract(response=response)
            return
        if self._uses_executive_ceo_brief_contract(response):
            self._apply_executive_ceo_brief_contract(response=response)
            return
        if self._uses_executive_board_brief_contract(response):
            self._apply_executive_board_brief_contract(response=response)
            return
        if self._uses_executive_plain_english_contract(response):
            self._apply_executive_plain_english_contract(response=response)
            return
        if self._uses_risk_diagnosis_contract(response):
            self._apply_risk_diagnosis_contract(response=response)
            return
        if self._uses_forecast_contract(response):
            self._apply_forecast_contract(response=response)

    def _uses_named_strategy_execution_contract(self, response: Dict[str, Any]) -> bool:
        normalized = self._normalized_question(response)
        if not normalized:
            return False
        if not any(
            token in normalized
            for token in ("how do we execute", "how do we implement", "how do we solve", "how to execute", "how to solve")
        ):
            return False
        return bool(self._requested_strategy_name(response))

    def _uses_forecast_trust_contract(self, response: Dict[str, Any]) -> bool:
        normalized = self._normalized_question(response)
        return any(
            token in normalized
            for token in ("should we trust this forecast", "trust this forecast enough to act", "can we trust this forecast")
        )

    def _uses_single_decision_contract(self, response: Dict[str, Any]) -> bool:
        normalized = self._normalized_question(response)
        return any(
            token in normalized
            for token in ("single most important decision", "only do one thing this quarter")
        )

    def _uses_next_quarter_revenue_risk_contract(self, response: Dict[str, Any]) -> bool:
        normalized = self._normalized_question(response)
        return (
            "revenue" in normalized
            and any(token in normalized for token in ("biggest risk", "largest risk", "main risk", "risk to"))
            and any(token in normalized for token in ("next quarter", "next-quarter", "next 90 days", "near term", "near-term"))
        )

    def _uses_weekly_monitoring_contract(self, response: Dict[str, Any]) -> bool:
        normalized = self._normalized_question(response)
        return any(
            token in normalized
            for token in ("monitor every week", "monitor weekly", "what should i monitor every week", "what should we monitor every week")
        )

    def _uses_async_scenario_contract(self, response: Dict[str, Any]) -> bool:
        if self._is_pending_simulation(response):
            return False
        expected_outcome = response.get("expected_outcome") or {}
        if not isinstance(expected_outcome, dict):
            return False
        has_async_result = bool(
            response.get("shock_run_id")
            or response.get("scenario_run_id")
            or expected_outcome.get("shock_run_id")
            or expected_outcome.get("scenario_run_id")
        )
        if not has_async_result:
            return False
        return any(
            expected_outcome.get(key) not in (None, "", [], {})
            for key in (
                "expected_revenue_recovery_pct",
                "expected_margin_recovery_bps",
                "downside_probability_post_mitigation",
            )
        )

    def _uses_executive_ceo_brief_contract(self, response: Dict[str, Any]) -> bool:
        normalized = self._normalized_question(response)
        return ("ceo" in normalized and "one paragraph" in normalized) or "what would you tell the ceo" in normalized

    def _uses_executive_board_brief_contract(self, response: Dict[str, Any]) -> bool:
        normalized = self._normalized_question(response)
        return (
            "board-ready summary" in normalized
            or "board ready summary" in normalized
            or ("board" in normalized and any(token in normalized for token in ("5 lines", "five lines")))
        )

    def _uses_executive_plain_english_contract(self, response: Dict[str, Any]) -> bool:
        normalized = self._normalized_question(response)
        return any(
            token in normalized
            for token in (
                "plain executive language",
                "plain english",
                "why is the business currently fragile",
                "explain the current business problem",
            )
        )

    def _uses_risk_diagnosis_contract(self, response: Dict[str, Any]) -> bool:
        if self._follow_up_mode(response):
            return False
        if str(response.get("data_state") or "").strip().lower() == "sample_data":
            return False
        intent = response.get("intent") or {}
        intent_name = str((intent if isinstance(intent, dict) else {}).get("name") or "").strip()
        if intent_name == "risk_driver_analysis":
            return True
        if intent_name != "business_health_diagnosis":
            return False
        normalized = re.sub(
            r"\s+",
            " ",
            str(
                response.get("question")
                or ((response.get("meta") or {}) if isinstance(response.get("meta"), dict) else {}).get("question")
                or ""
            ).strip().lower(),
        )
        diagnosis_markers = (
            "what is hurting",
            "what's hurting",
            "hurting revenue resilience",
            "revenue resilience",
            "biggest risk",
            "main risk",
            "root cause",
            "why is",
            "why are",
            "what is driving",
            "what's driving",
            "which drivers",
            "which driver",
            "operational risk",
            "structural pressure",
            "constraining",
        )
        return any(marker in normalized for marker in diagnosis_markers)

    def _uses_forecast_contract(self, response: Dict[str, Any]) -> bool:
        if self._follow_up_mode(response):
            return False
        intent = response.get("intent") or {}
        return str((intent if isinstance(intent, dict) else {}).get("name") or "").strip() == "forecast_request"

    def _active_recommendation(self, response: Dict[str, Any]) -> str:
        assumptions = response.get("assumptions") or {}
        active = str(assumptions.get("active_recommendation") or "").strip()
        if active:
            return self._humanize_text(active)
        snapshot = self._active_result_snapshot(response)
        if snapshot:
            active = str(snapshot.get("recommended_decision") or "").strip()
            if active:
                return self._humanize_text(active)
        return self._top_strategy_name(response)

    @staticmethod
    def _active_result_snapshot(response: Dict[str, Any]) -> Dict[str, Any]:
        assumptions = response.get("assumptions") or {}
        snapshot = assumptions.get("active_result_snapshot")
        return dict(snapshot) if isinstance(snapshot, dict) else {}

    @staticmethod
    def _ranked_strategies(response: Dict[str, Any]) -> List[Dict[str, Any]]:
        ranked = (response.get("supporting_metrics") or {}).get("ranked_strategies") or []
        return [item for item in ranked if isinstance(item, dict)]

    def _strategy_candidates(self, response: Dict[str, Any]) -> List[str]:
        candidates: List[str] = []
        for option in self._ranked_strategies(response):
            name = str(option.get("strategy_name") or option.get("name") or "").strip()
            if name:
                candidates.append(name)
        active = self._active_recommendation(response)
        if active:
            candidates.append(active)
        recommended_decision = str(response.get("recommended_decision") or "").strip()
        if recommended_decision:
            candidates.append(recommended_decision)
        return candidates

    def _resolve_strategy_name(self, *, response: Dict[str, Any], strategy_name: str | None = None) -> str:
        candidate = str(strategy_name or self._requested_strategy_name(response) or self._active_recommendation(response) or "").strip()
        matched = StrategyPlaybookService.match_strategy_name(candidate, candidates=self._strategy_candidates(response))
        if matched:
            return self._humanize_text(matched)
        return self._humanize_text(candidate)

    def _strategy_option(self, *, response: Dict[str, Any], strategy_name: str | None = None) -> Dict[str, Any]:
        resolved = self._resolve_strategy_name(response=response, strategy_name=strategy_name)
        if not resolved:
            return {}
        ranked = self._ranked_strategies(response)
        matched = StrategyPlaybookService.match_strategy_name(
            resolved,
            candidates=[str(item.get("strategy_name") or item.get("name") or "").strip() for item in ranked],
        )
        for option in ranked:
            option_name = str(option.get("strategy_name") or option.get("name") or "").strip()
            if option_name and matched and StrategyPlaybookService.same_strategy(option_name, matched):
                return option
        return {}

    def _strategy_playbook(self, *, response: Dict[str, Any], strategy_name: str | None = None) -> Dict[str, Any]:
        resolved = self._resolve_strategy_name(response=response, strategy_name=strategy_name)
        option = self._strategy_option(response=response, strategy_name=resolved)
        existing = dict(option.get("playbook") or {}) if isinstance(option.get("playbook"), dict) else {}
        if existing:
            return existing
        return StrategyPlaybookService.annotate_option(strategy_name=resolved, option=option)

    def _apply_risk_diagnosis_contract(self, *, response: Dict[str, Any]) -> None:
        impact = response.get("impact") or {}
        supporting_metrics = response.get("supporting_metrics") or {}
        expected_outcome = dict(response.get("expected_outcome") or {}) if isinstance(response.get("expected_outcome"), dict) else {}
        dominant_driver_key = self._dominant_driver_key(response)
        dominant_driver = self._dominant_driver_label(response)
        top_sku_share = self._as_float(
            impact.get("top1_sku_share_percent"),
            supporting_metrics.get("top1_sku_share_percent"),
            self._driver_evidence_value(response=response, driver_keys=("sku_dependency_risk", "revenue_fragility_index"), evidence_keys=("top1_share",)),
        )
        top_three_share = self._as_float(
            impact.get("top3_sku_share_percent"),
            supporting_metrics.get("top3_sku_share_percent"),
            self._driver_evidence_value(response=response, driver_keys=("sku_dependency_risk", "revenue_fragility_index"), evidence_keys=("top3_share",)),
        )
        top_customer_share = self._as_float(impact.get("top_customer_share_percent"), supporting_metrics.get("top_customer_share_percent"))
        top_city_share = self._as_float(impact.get("top_city_share_percent"), supporting_metrics.get("top_city_share_percent"))
        operational_volatility = self._as_float(supporting_metrics.get("operational_volatility_score"))
        downside_reduction = self._as_float(expected_outcome.get("projected_downside_reduction_pct"))

        response["key_finding"] = self._risk_diagnosis_key_finding(
            dominant_driver_key=dominant_driver_key,
            dominant_driver=dominant_driver,
            top_sku_share=top_sku_share,
            top_customer_share=top_customer_share,
            top_city_share=top_city_share,
        )
        response["problem"] = response["key_finding"]
        response["cause"] = self._risk_diagnosis_why_it_matters(
            response=response,
            dominant_driver_key=dominant_driver_key,
            dominant_driver=dominant_driver,
            top_sku_share=top_sku_share,
            top_three_share=top_three_share,
            top_customer_share=top_customer_share,
            top_city_share=top_city_share,
            operational_volatility=operational_volatility,
        )
        response["potential_impact"] = self._risk_diagnosis_business_impact(
            dominant_driver_key=dominant_driver_key,
            dominant_driver=dominant_driver,
            top_sku_share=top_sku_share,
            top_customer_share=top_customer_share,
            top_city_share=top_city_share,
        )
        response["strategic_insight"] = (
            "Reduce the main structural concentration before leaning harder into growth, so the business becomes harder to destabilize."
            if dominant_driver_key in {"sku_dependency_risk", "revenue_fragility_index", "geographic_exposure_risk"}
            else "Remove the main structural instability first, then re-accelerate once the operating base is safer."
        )
        response["recommended_decision"] = self._risk_diagnosis_recommended_decision(
            dominant_driver_key=dominant_driver_key,
            existing=str(response.get("recommended_decision") or "").strip(),
            top_customer_share=top_customer_share,
            top_city_share=top_city_share,
        )

        actions = self._risk_diagnosis_actions(
            dominant_driver_key=dominant_driver_key,
            recommended_decision=str(response.get("recommended_decision") or "").strip(),
            top_customer_share=top_customer_share,
            top_city_share=top_city_share,
        )
        monitor_items = self._risk_diagnosis_monitor_items(
            dominant_driver_key=dominant_driver_key,
            top_sku_share=top_sku_share,
            top_three_share=top_three_share,
            top_customer_share=top_customer_share,
            top_city_share=top_city_share,
        )
        execution_target = self._risk_diagnosis_execution_target(
            dominant_driver_key=dominant_driver_key,
            top_sku_share=top_sku_share,
            top_customer_share=top_customer_share,
            top_city_share=top_city_share,
        )
        if execution_target and execution_target.lower() not in {item.lower() for item in actions}:
            actions.append(execution_target)

        response["expected_outcome"] = {
            **expected_outcome,
            "answer_contract": "risk_diagnosis",
            "primary_actions": actions[:4],
            "monitoring_metrics": monitor_items[:4],
            "execution_target": execution_target,
            "expected_outcome_summary": self._risk_diagnosis_expected_outcome(
                dominant_driver_key=dominant_driver_key,
                downside_reduction=downside_reduction,
            ),
        }
        response["recommended_next_step"] = {
            "label": "Validate mitigation path",
            "path": "/dashboard/decision-scenarios",
            "reason": "Pressure-test the mitigation path against the current structural risk, then execute the first owned actions instead of waiting for the risk to compound.",
        }
        response["follow_up_questions"] = [
            "Do you want a 30-60-90 day mitigation plan for this risk?",
            "Should we pressure-test this mitigation in a downside scenario?",
            "Do you want the safest alternative if this move is too disruptive?",
        ]
        response["navigation_actions"] = self._merge_navigation_actions(
            primary=response["recommended_next_step"],
            actions=list(response.get("navigation_actions") or []),
        )

    def _apply_forecast_contract(self, *, response: Dict[str, Any]) -> None:
        impact = response.get("impact") or {}
        supporting_metrics = response.get("supporting_metrics") or {}
        expected_revenue = self._as_float(
            impact.get("expected_total_revenue_3m"),
            supporting_metrics.get("expected_total_revenue_3m"),
            supporting_metrics.get("forecast_mean"),
        )
        confidence_interval = impact.get("confidence_interval_3m")
        headline_ready = supporting_metrics.get("headline_metrics_ready")
        calibration_warning = self._humanize_text(
            str(
                supporting_metrics.get("calibration_warning")
                or ((response.get("expected_outcome") or {}) if isinstance(response.get("expected_outcome"), dict) else {}).get("calibration_warning")
                or ""
            ).strip()
        )
        output_confidence = self._humanize_text(str(supporting_metrics.get("output_confidence_label") or "").strip())

        if expected_revenue is not None:
            outlook = f"The next 90-day revenue outlook is about {self._format_currency(expected_revenue)}."
            if isinstance(confidence_interval, list) and len(confidence_interval) >= 2:
                low, high = confidence_interval[0], confidence_interval[1]
                if isinstance(low, (int, float)) and isinstance(high, (int, float)):
                    outlook = (
                        f"The next 90-day revenue outlook is about {self._format_currency(expected_revenue)}, "
                        f"with an indicative range from {self._format_currency(float(low))} to {self._format_currency(float(high))}."
                    )
        else:
            outlook = "The next 90-day revenue outlook is available, but it should be treated as directional rather than exact."

        if headline_ready:
            confidence_text = "Confidence is decision-usable because the forecast passed its calibration gate and downside metrics are auditable."
            main_risk = "The main planning risk is execution drift against the forecast path, not forecast calibration."
            decision_implication = "Use the calibrated revenue range to size near-term execution plans and downside guardrails."
        else:
            confidence_text = (
                "Confidence is guarded because the calibration gate has not passed, so downside probabilities are intentionally withheld."
            )
            main_risk = calibration_warning or "The main risk is forecast calibration rather than a claimed downside event."
            decision_implication = (
                "Use this forecast directionally for planning, but do not treat it as a standalone commit signal until calibration improves."
            )

        response["key_finding"] = outlook
        response["problem"] = outlook
        response["cause"] = confidence_text
        response["potential_impact"] = main_risk
        response["strategic_insight"] = decision_implication
        response["expected_outcome"] = {
            **(dict(response.get("expected_outcome") or {}) if isinstance(response.get("expected_outcome"), dict) else {}),
            "answer_contract": "forecast_outlook",
            "outlook_summary": outlook,
            "confidence_summary": confidence_text,
            "decision_implication": decision_implication,
            "monitoring_metrics": self._forecast_monitor_items(
                expected_revenue=expected_revenue,
                headline_ready=bool(headline_ready),
                output_confidence=output_confidence or None,
            ),
        }
        response["recommended_next_step"] = {
            "label": "Pressure-test the plan",
            "path": "/dashboard/decision-scenarios",
            "reason": "Use Decision Scenarios to test whether the current operating plan still holds if revenue lands below the outlook range.",
        }
        response["follow_up_questions"] = [
            "Do you want to stress test this outlook with a downside scenario?",
            "Should we compare this forecast against the current structural risk drivers?",
            "Do you want the safest near-term mitigation if revenue undershoots the plan?",
        ]
        response["navigation_actions"] = self._merge_navigation_actions(
            primary=response["recommended_next_step"],
            actions=list(response.get("navigation_actions") or []),
        )

    def _apply_named_strategy_execution_contract(self, *, response: Dict[str, Any]) -> None:
        assumptions = response.setdefault("assumptions", {})
        if not isinstance(assumptions, dict):
            assumptions = {}
            response["assumptions"] = assumptions
        requested_strategy = self._requested_strategy_name(response)
        if requested_strategy:
            assumptions["requested_strategy"] = requested_strategy
            assumptions["active_recommendation"] = requested_strategy
        strategy_name = requested_strategy or self._resolve_strategy_name(response=response)
        option = self._strategy_option(response=response, strategy_name=strategy_name)
        playbook = self._strategy_playbook(response=response, strategy_name=strategy_name)
        impact = response.get("impact") or {}
        supporting_metrics = response.get("supporting_metrics") or {}
        top_sku_share = self._as_float(impact.get("top1_sku_share_percent"), supporting_metrics.get("top1_sku_share_percent"))
        top_three_share = self._as_float(impact.get("top3_sku_share_percent"), supporting_metrics.get("top3_sku_share_percent"))
        top_customer_share = self._as_float(impact.get("top_customer_share_percent"), supporting_metrics.get("top_customer_share_percent"))
        top_city_share = self._as_float(impact.get("top_city_share_percent"), supporting_metrics.get("top_city_share_percent"))
        revenue_impact = self._as_float(option.get("expected_revenue_impact_pct")) if option else None
        margin_impact = self._as_float(option.get("expected_margin_impact_pct")) if option else None
        risk_reduction = self._as_float(option.get("risk_reduction_score")) if option else None
        success_probability = self._as_float(option.get("probability_of_success")) if option else None
        rank = self._as_int(option.get("rank")) if option else None
        top_option = (self._ranked_strategies(response) or [{}])[0]
        top_name = self._humanize_text(str(top_option.get("strategy_name") or "").strip())
        is_top = bool(rank == 1) if rank is not None else bool(top_name and StrategyPlaybookService.same_strategy(strategy_name, top_name))
        normalized_strategy = str(strategy_name or "").lower()
        if any(token in normalized_strategy for token in ("concentration", "sku", "divers")):
            primary_actions = self._risk_diagnosis_actions(
                dominant_driver_key="sku_dependency_risk",
                recommended_decision=strategy_name,
                top_customer_share=top_customer_share,
                top_city_share=top_city_share,
            )
        else:
            primary_actions = [self._humanize_text(str(item).strip()) for item in list(playbook.get("primary_actions") or []) if str(item).strip()]
        monitor_items = self._strategy_monitor_items(
            strategy_name=strategy_name,
            top_sku_share=top_sku_share,
            top_three_share=top_three_share,
        )
        execution_target = self._strategy_execution_target(top_sku_share=top_sku_share)
        if execution_target and execution_target.lower() not in {item.lower() for item in primary_actions}:
            primary_actions.append(execution_target)

        if top_sku_share is not None:
            response["key_finding"] = (
                f"Concentration risk is too high because the top SKU still accounts for {self._format_percent(top_sku_share, 1)} "
                "of revenue, leaving too much of the business tied to a small SKU set."
            )
        else:
            response["key_finding"] = f"{strategy_name} should be executed as a deliberate resilience program, not just treated as a diagnosis."
        response["problem"] = response["key_finding"]
        response["cause"] = (
            "This program is the lead option because it lowers concentration without materially hurting revenue."
            if revenue_impact is not None or risk_reduction is not None
            else self._humanize_text(str(playbook.get("summary") or "").strip())
        )
        expected_parts: List[str] = ["Lower concentration risk"]
        expected_parts.append(
            f"{self._format_percent(revenue_impact, 1)} modeled revenue lift" if revenue_impact is not None else "modest revenue lift"
        )
        expected_parts.append(
            f"{self._format_percent(margin_impact, 1)} modeled margin improvement" if margin_impact is not None else "healthier margin quality"
        )
        expected_parts.append("stronger resilience")
        response["potential_impact"] = ", ".join(expected_parts[:-1]) + f", and {expected_parts[-1]}."
        response["strategic_insight"] = response["cause"]
        response["recommended_decision"] = strategy_name
        response["expected_outcome"] = {
            "answer_contract": "named_strategy_execution",
            "requested_strategy": strategy_name,
            "current_rank": rank,
            "is_current_top_strategy": is_top,
            "primary_actions": primary_actions[:4],
            "monitoring_metrics": monitor_items[:4],
            "execution_target": execution_target,
            "probability_of_success": success_probability,
            "risk_reduction_score": risk_reduction,
            "expected_outcome_summary": response["potential_impact"],
        }
        response["recommended_next_step"] = {
            "label": "Validate execution plan",
            "path": "/dashboard/decision-scenarios",
            "reason": f"Pressure-test {strategy_name} against current concentration and downside signals before rollout, then execute the first owned actions.",
        }
        response["follow_up_questions"] = [
            f"Do you want a 30-60-90 day execution plan for {strategy_name}?",
            "Should we pressure-test this strategy in a downside scenario before rollout?",
            "Do you want the KPI guardrails for this program next?",
        ]
        response["navigation_actions"] = self._merge_navigation_actions(
            primary=response["recommended_next_step"],
            actions=list(response.get("navigation_actions") or []),
        )

    def _apply_forecast_trust_contract(self, *, response: Dict[str, Any]) -> None:
        supporting_metrics = response.get("supporting_metrics") or {}
        expected_outcome = dict(response.get("expected_outcome") or {}) if isinstance(response.get("expected_outcome"), dict) else {}
        impact = response.get("impact") or {}
        expected_revenue = self._as_float(
            impact.get("expected_total_revenue_3m"),
            supporting_metrics.get("expected_total_revenue_3m"),
            supporting_metrics.get("forecast_mean"),
        )
        headline_ready = bool(supporting_metrics.get("headline_metrics_ready"))
        calibration_warning = self._humanize_text(
            str(
                supporting_metrics.get("calibration_warning")
                or expected_outcome.get("calibration_warning")
                or "The calibration gate has not passed, so downside metrics are not yet auditable."
            ).strip()
        )
        output_confidence = self._humanize_text(str(supporting_metrics.get("output_confidence_label") or "").strip()) or "provisional"

        if headline_ready:
            response["key_finding"] = "Yes, this forecast is reliable enough to inform near-term action."
            response["cause"] = (
                "Why: the forecast passed its calibration gate, so the revenue range and downside metrics are auditable enough to use in operating decisions."
            )
            response["potential_impact"] = (
                "Use it as a planning input with explicit guardrails, not as permission to ignore structural business risks."
            )
            response["strategic_insight"] = (
                "Act on the forecast by sizing the near-term plan around the calibrated range and tracking drift against it every week."
            )
            response["recommended_decision"] = (
                "Use the forecast as a decision input, then keep execution and scenario guardrails active while the quarter unfolds."
            )
            trust_verdict = "yes"
            next_upgrade = "Keep calibration coverage current so trust stays decision-usable as new data lands."
        else:
            response["key_finding"] = "No, not as a standalone commit signal."
            response["cause"] = f"Why: {calibration_warning}"
            response["potential_impact"] = (
                "Treat the forecast as directional only. It is useful for planning ranges, but not strong enough to justify a committed move by itself."
            )
            response["strategic_insight"] = (
                "Use the forecast to frame the plan, then validate the decision against structural risks and scenario downside before acting."
            )
            response["recommended_decision"] = (
                "Use the forecast directionally, but pair it with structural risk review or scenario pressure-testing before committing execution."
            )
            trust_verdict = "no"
            next_upgrade = "Trust rises once calibration coverage and downside metrics become auditable instead of provisional."

        response["expected_outcome"] = {
            **expected_outcome,
            "answer_contract": "forecast_trust",
            "trust_verdict": trust_verdict,
            "output_confidence_label": output_confidence,
            "forecast_mean": expected_revenue,
            "decision_implication": response["strategic_insight"],
            "next_reliability_step": next_upgrade,
        }
        response["recommended_next_step"] = {
            "label": "Validate forecast decision",
            "path": "/dashboard/decision-scenarios",
            "reason": "Validate the operating move against structural risks before treating the forecast as a committed action signal.",
        }
        response["follow_up_questions"] = [
            "Do you want the safest move if revenue lands below the current outlook?",
            "Should we compare the forecast against the current structural risk drivers?",
            "Do you want a scenario that pressure-tests the downside case?",
        ]
        response["navigation_actions"] = self._merge_navigation_actions(
            primary=response["recommended_next_step"],
            actions=list(response.get("navigation_actions") or []),
        )

    def _apply_single_decision_contract(self, *, response: Dict[str, Any]) -> None:
        normalized = self._normalized_question(response)
        supporting_metrics = response.get("supporting_metrics") or {}
        expected_outcome = dict(response.get("expected_outcome") or {}) if isinstance(response.get("expected_outcome"), dict) else {}
        impact = response.get("impact") or {}
        dominant_driver_key = self._dominant_driver_key(response)
        dominant_driver = self._dominant_driver_label(response)
        strategy_name = self._top_strategy_name(response) or self._humanize_text(str(response.get("recommended_decision") or "").strip())
        strategy_playbook = self._strategy_playbook(response=response, strategy_name=strategy_name) if strategy_name else {}
        strategy_summary = self._humanize_text(str(strategy_playbook.get("summary") or "").strip())
        first_action = self._humanize_text(
            str(((strategy_playbook.get("primary_actions") or [None])[0] or "")).strip()
        )
        revenue_impact = self._as_float(
            expected_outcome.get("expected_revenue_impact_pct"),
            expected_outcome.get("projected_revenue_recovery_pct"),
        )
        risk_reduction = self._as_float(expected_outcome.get("risk_reduction_score"), expected_outcome.get("projected_composite_score_delta"))
        top_sku_share = self._as_float(
            impact.get("top1_sku_share_percent"),
            supporting_metrics.get("top1_sku_share_percent"),
            self._driver_evidence_value(response=response, driver_keys=("sku_dependency_risk", "revenue_fragility_index"), evidence_keys=("top1_share",)),
        )
        top_three_share = self._as_float(
            impact.get("top3_sku_share_percent"),
            supporting_metrics.get("top3_sku_share_percent"),
            self._driver_evidence_value(response=response, driver_keys=("sku_dependency_risk", "revenue_fragility_index"), evidence_keys=("top3_share",)),
        )

        lead_in = (
            f"If you can do only one thing this quarter, pursue {strategy_name}."
            if "one thing this quarter" in normalized
            else f"The single most important decision is to pursue {strategy_name} now."
        )
        if not strategy_name:
            lead_in = (
                "If you can do only one thing this quarter, reduce the main structural concentration first."
                if "one thing this quarter" in normalized
                else "The single most important decision is to reduce the main structural concentration now."
            )
        response["key_finding"] = lead_in
        response["problem"] = lead_in
        if dominant_driver_key in {"sku_dependency_risk", "revenue_fragility_index"}:
            evidence_bits: List[str] = []
            if top_sku_share is not None:
                evidence_bits.append(f"the top SKU still carries {self._format_percent(top_sku_share, 1)} of revenue")
            if top_three_share is not None:
                evidence_bits.append(f"the top 3 SKUs carry {self._format_percent(top_three_share, 1)}")
            evidence_clause = " and ".join(evidence_bits) if evidence_bits else "the revenue base is still too concentrated"
            response["cause"] = (
                f"Why now: {evidence_clause}, so concentration still makes the business easier to destabilize than it should be."
            )
        elif dominant_driver:
            response["cause"] = (
                f"Why now: {dominant_driver} remains the main structural pressure, so this move addresses the clearest constraint first."
            )
        else:
            response["cause"] = "Why now: this move addresses the clearest structural constraint before the next quarter compounds it."
        response["potential_impact"] = (
            f"Current modeling suggests about {self._format_percent(revenue_impact, 1)} upside"
            + (f" with {round(risk_reduction, 2)} points of risk reduction." if risk_reduction is not None else ".")
            if revenue_impact is not None
            else (strategy_summary or "This is the strongest current balance between upside and resilience.")
        )
        response["strategic_insight"] = (
            strategy_summary
            or f"{strategy_name} is the clearest way to improve resilience without waiting for the structural issue to worsen."
        )
        response["recommended_decision"] = strategy_name or response.get("recommended_decision")
        response["expected_outcome"] = {
            **expected_outcome,
            "answer_contract": "single_decision",
            "why_now": response["cause"],
            "first_move": first_action or None,
            "expected_outcome_summary": self._humanize_text(str(response["potential_impact"]).strip()),
        }
        response["recommended_next_step"] = {
            "label": "Start first owned move",
            "path": "/dashboard/decision-scenarios",
            "reason": "Pressure-test the first owned move once, then begin execution instead of deferring the core decision again.",
        }
        response["follow_up_questions"] = [
            "Do you want the first 30-day execution plan for this decision?",
            "Should we pressure-test this move in a downside scenario before rollout?",
            "Do you want the safest alternative if this feels too disruptive?",
        ]
        response["navigation_actions"] = self._merge_navigation_actions(
            primary=response["recommended_next_step"],
            actions=list(response.get("navigation_actions") or []),
        )

    def _apply_next_quarter_revenue_risk_contract(self, *, response: Dict[str, Any]) -> None:
        supporting_metrics = response.get("supporting_metrics") or {}
        impact = response.get("impact") or {}
        expected_outcome = dict(response.get("expected_outcome") or {}) if isinstance(response.get("expected_outcome"), dict) else {}
        dominant_driver_key = self._dominant_driver_key(response)
        dominant_driver = self._dominant_driver_label(response)
        top_sku_share = self._as_float(
            impact.get("top1_sku_share_percent"),
            supporting_metrics.get("top1_sku_share_percent"),
            self._driver_evidence_value(response=response, driver_keys=("sku_dependency_risk", "revenue_fragility_index"), evidence_keys=("top1_share",)),
        )
        top_three_share = self._as_float(
            impact.get("top3_sku_share_percent"),
            supporting_metrics.get("top3_sku_share_percent"),
            self._driver_evidence_value(response=response, driver_keys=("sku_dependency_risk", "revenue_fragility_index"), evidence_keys=("top3_share",)),
        )
        top_customer_share = self._as_float(impact.get("top_customer_share_percent"), supporting_metrics.get("top_customer_share_percent"))

        if dominant_driver_key in {"sku_dependency_risk", "revenue_fragility_index"} and top_sku_share is not None:
            response["key_finding"] = (
                f"The biggest risk to next quarter revenue is SKU concentration. The top SKU still accounts for "
                f"{self._format_percent(top_sku_share, 1)} of revenue, so too much of the plan depends on one product line."
            )
            response["cause"] = (
                f"Why: the top 3 SKUs already make up {self._format_percent(top_three_share, 1)} of revenue, "
                "so a slowdown in the hero SKU would not be absorbed easily elsewhere in the portfolio."
                if top_three_share is not None
                else "Why: too much of the quarter still depends on a narrow product mix, so one demand wobble can ripple through the plan."
            )
            response["recommended_decision"] = "Reduce hero-SKU dependency via cross-sell bundles and portfolio mix expansion."
        elif "customer" in dominant_driver_key and top_customer_share is not None:
            response["key_finding"] = (
                f"The biggest risk to next quarter revenue is customer concentration. The top account still represents "
                f"{self._format_percent(top_customer_share, 1)} of revenue, so one renewal or spend change can move the quarter."
            )
            response["cause"] = (
                "Why: too much near-term revenue still depends on too few accounts, so downside will not stay isolated if one account weakens."
            )
            response["recommended_decision"] = "Reduce top-account dependency with retention guardrails and expansion into the next healthiest accounts."
        else:
            response["key_finding"] = (
                f"The biggest risk to next quarter revenue is {dominant_driver.lower()}."
                if dominant_driver
                else "The biggest risk to next quarter revenue is structural fragility in the current business mix."
            )
            response["cause"] = (
                f"Why: {dominant_driver} is the strongest current structural pressure, so it is the most likely amplifier of a weak quarter."
                if dominant_driver
                else "Why: the current mix is still too brittle to absorb a routine demand wobble cleanly."
            )
            response["recommended_decision"] = response.get("recommended_decision") or "Reduce the main structural concentration before leaning harder into growth."

        response["problem"] = response["key_finding"]
        response["potential_impact"] = (
            "If this driver is not reduced, next-quarter revenue remains more exposed than it should be to a single point of weakness."
        )
        response["strategic_insight"] = (
            "Address the dominant structural amplifier first, then treat the forecast as a planning range rather than a protection against downside."
        )
        response["expected_outcome"] = {
            **expected_outcome,
            "answer_contract": "forecast_risk_diagnosis",
            "risk_driver": dominant_driver or None,
            "expected_outcome_summary": self._humanize_text(str(response["potential_impact"]).strip()),
        }
        response["recommended_next_step"] = {
            "label": "Reduce the main risk first",
            "path": "/dashboard/decision-scenarios",
            "reason": "Pressure-test the mitigation path once, then start reducing the main next-quarter risk instead of waiting for the quarter to absorb it.",
        }
        response["follow_up_questions"] = [
            "Do you want the safest mitigation for this next-quarter risk?",
            "Should we compare the top strategies for reducing this risk?",
            "Do you want a 30-60-90 day plan to reduce this exposure?",
        ]
        response["navigation_actions"] = self._merge_navigation_actions(
            primary=response["recommended_next_step"],
            actions=list(response.get("navigation_actions") or []),
        )

    def _apply_weekly_monitoring_contract(self, *, response: Dict[str, Any]) -> None:
        strategy_name = self._resolve_strategy_name(response=response) or self._top_strategy_name(response)
        supporting_metrics = response.get("supporting_metrics") or {}
        impact = response.get("impact") or {}
        top_sku_share = self._as_float(
            impact.get("top1_sku_share_percent"),
            supporting_metrics.get("top1_sku_share_percent"),
            self._driver_evidence_value(response=response, driver_keys=("sku_dependency_risk", "revenue_fragility_index"), evidence_keys=("top1_share",)),
        )
        top_three_share = self._as_float(
            impact.get("top3_sku_share_percent"),
            supporting_metrics.get("top3_sku_share_percent"),
            self._driver_evidence_value(response=response, driver_keys=("sku_dependency_risk", "revenue_fragility_index"), evidence_keys=("top3_share",)),
        )
        monitor_items = self._strategy_monitor_items(
            strategy_name=strategy_name or "Lead strategy",
            top_sku_share=top_sku_share,
            top_three_share=top_three_share,
        )
        key_finding = (
            f"If we follow {strategy_name}, weekly monitoring should focus on whether concentration is actually falling without damaging margin."
            if strategy_name
            else "Weekly monitoring should focus on whether the lead strategy is reducing fragility without damaging margin."
        )
        response["key_finding"] = key_finding
        response["problem"] = key_finding
        response["cause"] = (
            f"{strategy_name} is only working if the revenue mix broadens, secondary products contribute more, and margin stays stable."
            if strategy_name
            else "The lead strategy is only working if the revenue mix becomes healthier while commercial quality stays stable."
        )
        response["potential_impact"] = (
            "If these weekly guardrails do not improve together, the strategy may be changing activity without actually reducing structural risk."
        )
        response["strategic_insight"] = (
            "Monitor the health of the mix, not just short-term revenue, so you can catch a false improvement early."
        )
        response["recommended_decision"] = strategy_name or response.get("recommended_decision")
        response["expected_outcome"] = {
            **(dict(response.get("expected_outcome") or {}) if isinstance(response.get("expected_outcome"), dict) else {}),
            "answer_contract": "weekly_monitoring",
            "monitoring_metrics": monitor_items[:4],
            "warning_sign": "If margin improves but concentration does not, the strategy is not reducing fragility fast enough.",
        }
        response["recommended_next_step"] = {
            "label": "Run weekly operating review",
            "path": "/dashboard/business-health",
            "reason": "Review the weekly operating guardrails and intervene early if concentration improvement stalls.",
        }
        response["follow_up_questions"] = [
            "Do you want a weekly scorecard template for these KPIs?",
            "Should I turn these into leading indicators for the next 30 days?",
            "Do you want the warning thresholds for each metric?",
        ]

    def _apply_async_scenario_contract(self, *, response: Dict[str, Any]) -> None:
        expected_outcome = dict(response.get("expected_outcome") or {}) if isinstance(response.get("expected_outcome"), dict) else {}
        recommended_decision = self._humanize_text(str(response.get("recommended_decision") or "").strip())
        impact = self._humanize_text(str(response.get("potential_impact") or "").strip())
        revenue_recovery = self._as_float(expected_outcome.get("expected_revenue_recovery_pct"))
        margin_recovery = self._humanize_text(str(expected_outcome.get("expected_margin_recovery_bps") or "").strip())

        response["expected_outcome"] = {
            **expected_outcome,
            "answer_contract": "async_scenario",
            "expected_revenue_recovery_pct": (
                self._format_percent(revenue_recovery, 2) if revenue_recovery is not None else expected_outcome.get("expected_revenue_recovery_pct")
            ),
            "expected_margin_recovery_bps": margin_recovery or expected_outcome.get("expected_margin_recovery_bps"),
            "expected_outcome_summary": impact,
        }
        if recommended_decision:
            response["recommended_decision"] = recommended_decision

    def _apply_executive_ceo_brief_contract(self, *, response: Dict[str, Any]) -> None:
        dominant_driver = self._dominant_driver_label(response)
        driver_label = self._humanize_text(dominant_driver or "")
        strategy_name = (
            self._resolve_strategy_name(response=response)
            or self._top_strategy_name(response)
            or self._humanize_text(str(response.get("recommended_decision") or "").strip())
        )
        strategy_phrase = strategy_name
        if strategy_phrase and self._looks_like_action_sentence(strategy_phrase):
            strategy_phrase = "to " + (strategy_phrase[:1].lower() + strategy_phrase[1:]).rstrip(".,;: ")
        supporting_metrics = response.get("supporting_metrics") or {}
        impact = response.get("impact") or {}
        expected_outcome = dict(response.get("expected_outcome") or {}) if isinstance(response.get("expected_outcome"), dict) else {}
        top_sku_share = self._as_float(
            impact.get("top1_sku_share_percent"),
            supporting_metrics.get("top1_sku_share_percent"),
            self._driver_evidence_value(response=response, driver_keys=("sku_dependency_risk", "revenue_fragility_index"), evidence_keys=("top1_share",)),
        )
        top_three_share = self._as_float(
            impact.get("top3_sku_share_percent"),
            supporting_metrics.get("top3_sku_share_percent"),
            self._driver_evidence_value(response=response, driver_keys=("sku_dependency_risk", "revenue_fragility_index"), evidence_keys=("top3_share",)),
        )
        revenue_impact = self._as_float(
            expected_outcome.get("expected_revenue_impact_pct"),
            expected_outcome.get("projected_revenue_recovery_pct"),
            expected_outcome.get("projected_revenue_delta_pct"),
        )
        risk_reduction = self._as_float(
            expected_outcome.get("risk_reduction_score"),
            expected_outcome.get("projected_downside_reduction_pct"),
        )

        response["key_finding"] = (
            f"The business is still too exposed to {driver_label if driver_label else 'structural concentration risk'}."
        )
        response["problem"] = response["key_finding"]
        response["cause"] = (
            f"The top SKU still accounts for {self._format_percent(top_sku_share, 1)} of revenue and the top 3 SKUs make up {self._format_percent(top_three_share, 1)}, so one product wobble can move the quarter."
            if top_sku_share is not None and top_three_share is not None
            else "Too much revenue still depends on a narrow base, so one weak point can move the quarter."
        )
        response["strategic_insight"] = (
            f"The best move now is {strategy_phrase}, because it reduces concentration without forcing a broad defensive retrenchment."
            if strategy_phrase
            else "The best move now is to reduce the main structural concentration before leaning harder into growth."
        )
        impact_summary = "better resilience and a healthier revenue mix"
        if revenue_impact is not None and risk_reduction is not None:
            impact_summary = f"about {self._format_percent(revenue_impact, 1)} modeled upside with {round(risk_reduction, 2)} points of risk reduction"
        elif revenue_impact is not None:
            impact_summary = f"about {self._format_percent(revenue_impact, 1)} modeled upside with better resilience"
        response["potential_impact"] = (
            f"If we act now, the business should get a broader, safer revenue base with {impact_summary}."
        )
        response["recommended_decision"] = strategy_name or response.get("recommended_decision")
        response["expected_outcome"] = {
            **expected_outcome,
            "answer_contract": "executive_ceo_brief",
            "paragraph_shape": "one_paragraph",
        }
        response["recommended_next_step"] = {
            "label": "Start CEO priority move",
            "path": "/dashboard/decision-scenarios",
            "reason": "Confirm the move once, then start execution instead of extending diagnosis.",
        }
        response["follow_up_questions"] = [
            "Do you want the CEO version rewritten for the board next?",
            "Should I turn this into a 30-60-90 day action plan?",
            "Do you want the biggest risk if we do nothing?",
        ]

    def _apply_executive_board_brief_contract(self, *, response: Dict[str, Any]) -> None:
        dominant_driver = self._dominant_driver_label(response)
        driver_label = self._humanize_text(dominant_driver or "")
        strategy_name = (
            self._resolve_strategy_name(response=response)
            or self._top_strategy_name(response)
            or self._humanize_text(str(response.get("recommended_decision") or "").strip())
        )
        supporting_metrics = response.get("supporting_metrics") or {}
        impact = response.get("impact") or {}
        expected_outcome = dict(response.get("expected_outcome") or {}) if isinstance(response.get("expected_outcome"), dict) else {}
        top_sku_share = self._as_float(
            impact.get("top1_sku_share_percent"),
            supporting_metrics.get("top1_sku_share_percent"),
            self._driver_evidence_value(response=response, driver_keys=("sku_dependency_risk", "revenue_fragility_index"), evidence_keys=("top1_share",)),
        )
        revenue_impact = self._as_float(
            expected_outcome.get("expected_revenue_impact_pct"),
            expected_outcome.get("projected_revenue_recovery_pct"),
            expected_outcome.get("projected_revenue_delta_pct"),
        )

        response["key_finding"] = (
            f"Board summary: the main issue is {driver_label if driver_label else 'structural concentration risk'}."
        )
        response["problem"] = response["key_finding"]
        response["cause"] = (
            f"The business remains exposed because the top SKU still carries {self._format_percent(top_sku_share, 1)} of revenue."
            if top_sku_share is not None
            else "The business remains exposed because too much revenue still depends on a narrow base."
        )
        response["strategic_insight"] = (
            f"Lead with {strategy_name} to reduce fragility before pushing for faster growth."
            if strategy_name
            else "Lead with concentration reduction before pushing for faster growth."
        )
        response["potential_impact"] = (
            f"Current modeling suggests about {self._format_percent(revenue_impact, 1)} upside if execution holds."
            if revenue_impact is not None
            else "Current modeling suggests a positive but measured upside if execution holds."
        )
        response["recommended_decision"] = strategy_name or response.get("recommended_decision")
        response["expected_outcome"] = {
            **expected_outcome,
            "answer_contract": "executive_board_brief",
            "line_count": 5,
        }
        response["recommended_next_step"] = {
            "label": "Confirm board move",
            "path": "/dashboard/decision-scenarios",
            "reason": "Validate the lead move once, then carry it into board-level execution planning.",
        }
        response["follow_up_questions"] = [
            "Do you want this rewritten as a CEO paragraph?",
            "Should I convert this into a board slide headline set?",
            "Do you want the top risks if execution slips?",
        ]

    def _apply_executive_plain_english_contract(self, *, response: Dict[str, Any]) -> None:
        dominant_driver = self._dominant_driver_label(response)
        driver_label = self._humanize_text(dominant_driver or "")
        strategy_name = (
            self._resolve_strategy_name(response=response)
            or self._top_strategy_name(response)
            or self._humanize_text(str(response.get("recommended_decision") or "").strip())
        )
        strategy_phrase = strategy_name
        if strategy_phrase and self._looks_like_action_sentence(strategy_phrase):
            lowered = (strategy_phrase[:1].lower() + strategy_phrase[1:]).rstrip(".,;: ")
            if lowered.startswith("reduce "):
                strategy_phrase = "by reducing " + lowered[len("reduce "):]
            else:
                strategy_phrase = "by " + lowered
        supporting_metrics = response.get("supporting_metrics") or {}
        impact = response.get("impact") or {}
        expected_outcome = dict(response.get("expected_outcome") or {}) if isinstance(response.get("expected_outcome"), dict) else {}
        top_sku_share = self._as_float(
            impact.get("top1_sku_share_percent"),
            supporting_metrics.get("top1_sku_share_percent"),
            self._driver_evidence_value(response=response, driver_keys=("sku_dependency_risk", "revenue_fragility_index"), evidence_keys=("top1_share",)),
        )
        top_three_share = self._as_float(
            impact.get("top3_sku_share_percent"),
            supporting_metrics.get("top3_sku_share_percent"),
            self._driver_evidence_value(response=response, driver_keys=("sku_dependency_risk", "revenue_fragility_index"), evidence_keys=("top3_share",)),
        )
        response["key_finding"] = (
            "The business is fragile because too much revenue still depends on too few products."
            if top_sku_share is not None
            else f"The business is fragile because {driver_label if driver_label else 'one structural weakness'} can still move too much of the result."
        )
        response["problem"] = response["key_finding"]
        response["cause"] = (
            f"The top SKU still carries {self._format_percent(top_sku_share, 1)} of revenue and the top 3 SKUs carry {self._format_percent(top_three_share, 1)}, so one weak product month is hard for the rest of the portfolio to absorb."
            if top_sku_share is not None and top_three_share is not None
            else "A narrow revenue base means routine weakness can spread through the business instead of staying isolated."
        )
        response["strategic_insight"] = (
            f"The practical move is to reduce that concentration {strategy_phrase} before leaning harder into growth."
            if strategy_phrase
            else "The practical move is to reduce the main concentration first, then build growth on a healthier base."
        )
        response["potential_impact"] = (
            "If we do not broaden the mix, the business stays easier to destabilize than it should be."
        )
        response["recommended_decision"] = strategy_name or response.get("recommended_decision")
        response["expected_outcome"] = {
            **expected_outcome,
            "answer_contract": "executive_plain_english",
        }

    @staticmethod
    def _dominant_driver_key(response: Dict[str, Any]) -> str:
        impact = response.get("impact") or {}
        expected_outcome = response.get("expected_outcome") or {}
        supporting_metrics = response.get("supporting_metrics") or {}
        return str(
            impact.get("dominant_risk_driver")
            or supporting_metrics.get("dominant_risk_driver")
            or expected_outcome.get("top_driver")
            or ""
        ).strip().lower().replace(" ", "_")

    def _driver_evidence_value(
        self,
        *,
        response: Dict[str, Any],
        driver_keys: tuple[str, ...],
        evidence_keys: tuple[str, ...],
    ) -> Any:
        contributions = (response.get("supporting_metrics") or {}).get("driver_contributions") or []
        normalized_driver_keys = {str(item or "").strip().lower() for item in driver_keys if str(item or "").strip()}
        for contribution in contributions:
            if not isinstance(contribution, dict):
                continue
            driver_key = str(contribution.get("driver_key") or "").strip().lower()
            driver_label = self._format_driver_label(str(contribution.get("driver_label") or "").strip()).lower().replace(" ", "_")
            if normalized_driver_keys and driver_key not in normalized_driver_keys and driver_label not in normalized_driver_keys:
                continue
            evidence = contribution.get("evidence") or {}
            if not isinstance(evidence, dict):
                continue
            for evidence_key in evidence_keys:
                if evidence.get(evidence_key) not in (None, "", [], {}):
                    return evidence.get(evidence_key)
        return None

    def _causal_edge(
        self,
        *,
        response: Dict[str, Any],
        source_driver: str,
        target_driver: str | None = None,
    ) -> Dict[str, Any]:
        edges = (response.get("supporting_metrics") or {}).get("causal_graph") or []
        source = str(source_driver or "").strip().lower()
        target = str(target_driver or "").strip().lower()
        for edge in edges:
            if not isinstance(edge, dict):
                continue
            edge_source = str(edge.get("source_driver") or "").strip().lower()
            edge_target = str(edge.get("target_driver") or "").strip().lower()
            if edge_source != source:
                continue
            if target and edge_target != target:
                continue
            return edge
        return {}

    def _apply_compare_strategies_contract(self, *, response: Dict[str, Any]) -> None:
        ranked = self._ranked_strategies(response)
        if len(ranked) < 2:
            return

        top_three = ranked[:3]
        balanced = top_three[0]
        safest = min(
            top_three,
            key=lambda item: (
                self._as_float(item.get("downside_probability")) if self._as_float(item.get("downside_probability")) is not None else 999.0,
                -(self._as_float(item.get("probability_of_success")) or 0.0),
                -(self._as_float(item.get("risk_reduction_score")) or 0.0),
            ),
        )
        highest_upside = max(
            top_three,
            key=lambda item: (
                self._as_float(item.get("expected_revenue_impact_pct")) or -999.0,
                self._as_float(item.get("strategy_score")) or -999.0,
            ),
        )
        balanced_name = self._humanize_text(str(balanced.get("strategy_name") or "").strip())
        safest_name = self._humanize_text(str(safest.get("strategy_name") or "").strip())
        highest_upside_name = self._humanize_text(str(highest_upside.get("strategy_name") or "").strip())
        dominant_driver = self._dominant_driver_label(response)
        top_sku_share = self._as_float((response.get("supporting_metrics") or {}).get("top1_sku_share_percent"))

        comparison_snippets = [self._strategy_tradeoff_summary(option) for option in top_three]
        comparison_snippets = [snippet for snippet in comparison_snippets if snippet]
        impact_text = " ".join(comparison_snippets[:3]).strip()

        response["key_finding"] = (
            f"{balanced_name} is the most balanced current strategy, while {highest_upside_name} offers the highest upside "
            f"and {safest_name} is the safest option."
            if balanced_name and highest_upside_name and safest_name
            else response.get("key_finding")
        )
        response["main_drivers"] = self._dedupe_driver_list(
            [
                dominant_driver,
                "High product concentration" if top_sku_share is not None and top_sku_share >= 20.0 else "",
                "Tradeoff between upside and downside resilience",
                "Execution feasibility differs across the top options",
            ]
        )
        response["problem"] = response["key_finding"]
        response["cause"] = (
            f"{dominant_driver} is still the main structural constraint, so the comparison favors the option that improves resilience without giving up too much upside."
            if dominant_driver
            else "The comparison favors the option with the strongest balance between upside, downside control, and confidence."
        )
        response["potential_impact"] = impact_text or response.get("potential_impact")
        response["strategic_insight"] = (
            f"{balanced_name} is the best balanced move, {highest_upside_name} is the highest upside option, and {safest_name} is the safest downside-control option."
            if balanced_name and highest_upside_name and safest_name
            else response.get("strategic_insight")
        )
        response["recommended_decision"] = balanced_name or response.get("recommended_decision")
        response["recommended_next_step"] = {
            "label": "Open Decision Scenarios",
            "path": "/dashboard/decision-scenarios",
            "reason": f"Open Decision Scenarios to compare {balanced_name} against {highest_upside_name} and {safest_name} before committing execution.",
        }
        response["expected_outcome"] = {
            "answer_contract": "strategy_comparison",
            "balanced_option": balanced_name,
            "highest_upside_option": highest_upside_name,
            "safest_option": safest_name,
            "ranked_options": [self._format_strategy_option(option) for option in top_three],
        }
        response["follow_up_questions"] = [
            "Do you want the safest option or the highest-upside option?",
            "Should we pressure-test the top strategy before acting?",
            "Do you want to compare execution difficulty next?",
        ]
        response["navigation_actions"] = self._merge_navigation_actions(
            primary=response["recommended_next_step"],
            actions=list(response.get("navigation_actions") or []),
        )

    def _apply_next_step_recommendation_contract(self, *, response: Dict[str, Any]) -> None:
        snapshot = self._active_result_snapshot(response)
        if not snapshot:
            return

        recommendation = self._humanize_text(str(snapshot.get("recommended_decision") or self._active_recommendation(response) or "").strip())
        cause = self._humanize_text(str(snapshot.get("cause") or response.get("cause") or "").strip())
        strategic_insight = self._humanize_text(
            str(snapshot.get("strategic_insight") or response.get("strategic_insight") or "").strip()
        )
        next_step = snapshot.get("recommended_next_step") if isinstance(snapshot.get("recommended_next_step"), dict) else response.get("recommended_next_step")
        expected_outcome = snapshot.get("expected_outcome") if isinstance(snapshot.get("expected_outcome"), dict) else response.get("expected_outcome")
        main_drivers = snapshot.get("main_drivers") if isinstance(snapshot.get("main_drivers"), list) else response.get("main_drivers")
        potential_impact = self._humanize_text(str(snapshot.get("potential_impact") or response.get("potential_impact") or "").strip())

        if recommendation:
            recommendation_text = recommendation.rstrip(".")
            if self._looks_like_action_sentence(recommendation_text):
                key_finding = f"Your next step is to {recommendation_text[:1].lower() + recommendation_text[1:]}."
            else:
                key_finding = f"Your next step is to move on {recommendation_text}."
        else:
            key_finding = "Your next step is to act on the current leading recommendation."
        response["key_finding"] = key_finding
        response["problem"] = response["key_finding"]
        response["cause"] = cause or response.get("cause")
        response["main_drivers"] = self._dedupe_driver_list(list(main_drivers or []))
        response["potential_impact"] = potential_impact
        response["strategic_insight"] = strategic_insight or response.get("strategic_insight")
        if isinstance(next_step, dict):
            response["recommended_next_step"] = next_step
        response["recommended_decision"] = recommendation or response.get("recommended_decision")
        if isinstance(expected_outcome, dict):
            response["expected_outcome"] = {
                key: self._normalize_expected_metric(key=key, value=value)
                for key, value in expected_outcome.items()
            }
        response["follow_up_questions"] = [
            "Would you like a manager-ready summary of this recommendation?",
            "Do you want to compare this recommendation against the next-best option?",
            "Should we test this recommendation in another scenario?",
        ]
        response["navigation_actions"] = self._merge_navigation_actions(
            primary=response["recommended_next_step"],
            actions=list(response.get("navigation_actions") or []),
        )

    def _apply_artifact_creation_contract(self, *, response: Dict[str, Any]) -> None:
        snapshot = self._active_result_snapshot(response)
        if not snapshot:
            snapshot = {}

        question = str(response.get("question") or ((response.get("meta") or {}) if isinstance(response.get("meta"), dict) else {}).get("question") or "").strip()
        artifact = self._artifact_request(question)

        if snapshot.get("key_finding"):
            response["key_finding"] = self._humanize_text(str(snapshot.get("key_finding") or "").strip())
            response["problem"] = response["key_finding"]
        if snapshot.get("cause"):
            response["cause"] = self._humanize_text(str(snapshot.get("cause") or "").strip())
        if snapshot.get("strategic_insight"):
            response["strategic_insight"] = self._humanize_text(str(snapshot.get("strategic_insight") or "").strip())
        if snapshot.get("potential_impact"):
            response["potential_impact"] = self._humanize_text(str(snapshot.get("potential_impact") or "").strip())
        if isinstance(snapshot.get("main_drivers"), list):
            response["main_drivers"] = self._dedupe_driver_list(list(snapshot.get("main_drivers") or []))
        if snapshot.get("recommended_decision"):
            response["recommended_decision"] = self._humanize_text(str(snapshot.get("recommended_decision") or "").strip())
        if isinstance(snapshot.get("recommended_next_step"), dict):
            response["recommended_next_step"] = snapshot.get("recommended_next_step")
        if isinstance(snapshot.get("expected_outcome"), dict):
            response["expected_outcome"] = {
                key: self._normalize_expected_metric(key=key, value=value)
                for key, value in dict(snapshot.get("expected_outcome") or {}).items()
            }
        if isinstance(snapshot.get("supporting_metrics"), dict):
            response["supporting_metrics"] = dict(snapshot.get("supporting_metrics") or {})
        if isinstance(snapshot.get("impact"), dict):
            response["impact"] = dict(snapshot.get("impact") or {})
        expected_outcome = dict(response.get("expected_outcome") or {}) if isinstance(response.get("expected_outcome"), dict) else {}
        if artifact["type"] == "report":
            expected_outcome["answer_contract"] = "artifact_report"
        elif artifact["type"] in {"graph", "table", "slide"}:
            expected_outcome["answer_contract"] = "artifact_chart"
        if expected_outcome:
            response["expected_outcome"] = expected_outcome

    def _refresh_active_result_snapshot(self, *, response: Dict[str, Any]) -> None:
        assumptions = response.setdefault("assumptions", {})
        if not isinstance(assumptions, dict):
            return
        assumptions["active_result_snapshot"] = self._current_decision_snapshot(response=response)
        if response.get("recommended_decision"):
            assumptions["active_recommendation"] = self._humanize_text(str(response.get("recommended_decision") or "").strip())
        main_drivers = response.get("main_drivers")
        if isinstance(main_drivers, list) and main_drivers:
            assumptions["active_driver"] = self._humanize_text(str(main_drivers[0] or "").strip())
        intent_name = str(((response.get("intent") or {}) if isinstance(response.get("intent"), dict) else {}).get("name") or "").strip()
        if intent_name:
            assumptions["active_intent"] = intent_name

    def _current_decision_snapshot(self, *, response: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "question": response.get("question"),
            "intent_name": str(((response.get("intent") or {}) if isinstance(response.get("intent"), dict) else {}).get("name") or "").strip() or None,
            "key_finding": response.get("key_finding"),
            "main_drivers": list(response.get("main_drivers") or []),
            "potential_impact": response.get("potential_impact"),
            "strategic_insight": response.get("strategic_insight"),
            "decision_priority": response.get("decision_priority"),
            "confidence_level": response.get("confidence_level"),
            "confidence_interpretation": response.get("confidence_interpretation"),
            "recommended_next_step": dict(response.get("recommended_next_step") or {}) if isinstance(response.get("recommended_next_step"), dict) else None,
            "cause": response.get("cause"),
            "recommended_decision": response.get("recommended_decision"),
            "expected_outcome": dict(response.get("expected_outcome") or {}) if isinstance(response.get("expected_outcome"), dict) else None,
            "supporting_metrics": dict(response.get("supporting_metrics") or {}) if isinstance(response.get("supporting_metrics"), dict) else None,
            "impact": dict(response.get("impact") or {}) if isinstance(response.get("impact"), dict) else None,
            "data_coverage": dict(response.get("data_coverage") or {}) if isinstance(response.get("data_coverage"), dict) else None,
        }

    @staticmethod
    def _sanitized_next_step_for_llm(value: Any) -> Dict[str, Any] | None:
        if not isinstance(value, dict):
            return None
        label = str(value.get("label") or "").strip()
        reason = str(value.get("reason") or "").strip()
        if not label and not reason:
            return None
        return {"label": label, "reason": reason}

    @staticmethod
    def _sanitized_navigation_actions_for_llm(value: Any) -> List[Dict[str, str]]:
        actions = value if isinstance(value, list) else []
        sanitized: List[Dict[str, str]] = []
        for item in actions:
            if not isinstance(item, dict):
                continue
            label = str(item.get("label") or "").strip()
            reason = str(item.get("reason") or "").strip()
            if not label and not reason:
                continue
            sanitized.append({"label": label, "reason": reason})
        return sanitized

    def _apply_prioritize_objective_contract(self, *, response: Dict[str, Any]) -> None:
        supporting_metrics = response.get("supporting_metrics") or {}
        impact = response.get("impact") or {}
        dominant_driver = self._dominant_driver_label(response)
        strategy_name = self._active_recommendation(response)
        downside = self._as_float(impact.get("downside_probability_3m"), supporting_metrics.get("downside_probability_3m"))
        top_sku_share = self._as_float(impact.get("top1_sku_share_percent"), supporting_metrics.get("top1_sku_share_percent"))
        top_customer_share = self._as_float(impact.get("top_customer_share_percent"), supporting_metrics.get("top_customer_share_percent"))
        revenue_impact = self._as_float(
            (response.get("expected_outcome") or {}).get("expected_revenue_impact_pct"),
            (response.get("expected_outcome") or {}).get("projected_revenue_recovery_pct"),
        )
        risk_reduction = self._as_float((response.get("expected_outcome") or {}).get("risk_reduction_score"))

        risk_first = False
        if downside is not None and downside > 0.12:
            risk_first = True
        if top_sku_share is not None and top_sku_share >= 25.0:
            risk_first = True
        if top_customer_share is not None and top_customer_share >= 35.0:
            risk_first = True
        if dominant_driver and any(token in dominant_driver.lower() for token in ("dependency", "concentration", "fragility", "volatility")):
            risk_first = True

        if risk_first:
            response["key_finding"] = "Risk reduction should come before aggressive growth."
            response["problem"] = response["key_finding"]
            response["cause"] = (
                f"{dominant_driver} remains the strongest structural constraint, so resilience should be improved before leaning harder into growth."
                if dominant_driver
                else "Current downside and concentration signals favor stabilizing the business before leaning harder into growth."
            )
            response["potential_impact"] = (
                f"Risk reduction should come first because concentration pressure is still elevated"
                f"{f' at {self._format_percent(top_sku_share, 2)}' if top_sku_share is not None else ''}. "
                f"{strategy_name} can still improve revenue by {self._format_percent(revenue_impact, 1)}"
                f"{f' while reducing risk by {round(risk_reduction, 2)} points.' if risk_reduction is not None else ', but it should be used as a safer-growth move rather than an aggressive expansion move.'}"
            )
            response["strategic_insight"] = (
                f"The business does not need a defensive retrenchment, but {dominant_driver or 'structural concentration risk'} should be reduced before pursuing faster growth."
            )
            response["recommended_decision"] = strategy_name or response.get("recommended_decision")
            response["recommended_next_step"] = {
                "label": "Open Decision Scenarios",
                "path": "/dashboard/decision-scenarios",
                "reason": f"Use Decision Scenarios to validate the first risk-reduction move, then sequence the next growth action around {strategy_name or 'the leading strategy'}.",
            }
            response["expected_outcome"] = {
                "priority_order": ["risk_reduction", "growth"],
                "first_move": strategy_name or None,
                "expected_revenue_impact_pct": self._format_percent(revenue_impact, 2) if revenue_impact is not None else None,
                "risk_reduction_score": f"{risk_reduction:.2f}" if risk_reduction is not None else None,
            }
            response["follow_up_questions"] = [
                "Do you want to see the best growth path after risk reduction?",
                "Should we test that priority in a scenario simulation?",
                "Do you want a staged execution plan?",
            ]
        else:
            response["key_finding"] = "Controlled growth can come before additional risk reduction."
            response["problem"] = response["key_finding"]
            response["cause"] = (
                "Near-term downside is low enough that the business can pursue controlled growth without taking on disproportionate resilience risk."
            )
            response["potential_impact"] = (
                f"Growth can come first because downside remains manageable"
                f"{f' at {self._format_percent(downside * 100.0, 1)}' if downside is not None else ''}. "
                f"{strategy_name or 'The lead strategy'} is projected to improve revenue by {self._format_percent(revenue_impact, 1) if revenue_impact is not None else 'a positive amount'}, "
                "so the next move can stay growth-led while monitoring concentration risk."
            )
            response["strategic_insight"] = (
                f"Growth can move first, but it should stay controlled because {dominant_driver or 'the main structural driver'} still needs monitoring."
            )
            response["recommended_decision"] = strategy_name or response.get("recommended_decision")
            response["recommended_next_step"] = {
                "label": "Open Decision Scenarios",
                "path": "/dashboard/decision-scenarios",
                "reason": f"Use Decision Scenarios to validate a controlled growth plan around {strategy_name or 'the leading strategy'} and keep risk thresholds in view.",
            }
            response["expected_outcome"] = {
                "priority_order": ["growth", "risk_reduction"],
                "first_move": strategy_name or None,
                "expected_revenue_impact_pct": self._format_percent(revenue_impact, 2) if revenue_impact is not None else None,
            }
            response["follow_up_questions"] = [
                "Do you want the safest version of the growth plan?",
                "Should we compare the top strategies before acting?",
                "Do you want to test this growth move in a downside scenario?",
            ]
        response["navigation_actions"] = self._merge_navigation_actions(
            primary=response["recommended_next_step"],
            actions=list(response.get("navigation_actions") or []),
        )

    def _apply_explain_recommendation_contract(self, *, response: Dict[str, Any]) -> None:
        strategy_name = self._resolve_strategy_name(response=response)
        dominant_driver = self._dominant_driver_label(response)
        focused = self._strategy_option(response=response, strategy_name=strategy_name)
        if not focused:
            focused = (self._ranked_strategies(response) or [{}])[0]
            strategy_name = self._humanize_text(str(focused.get("strategy_name") or strategy_name or "").strip())
        revenue_impact = self._as_float(focused.get("expected_revenue_impact_pct"))
        success_probability = self._as_float(focused.get("probability_of_success"))
        risk_reduction = self._as_float(focused.get("risk_reduction_score"))
        response["key_finding"] = f"{strategy_name} is recommended because it offers the strongest current balance of growth and resilience."
        response["problem"] = response["key_finding"]
        response["cause"] = (
            f"{dominant_driver} is still the main structural constraint, so the winning strategy is the one that reduces that weakness without sacrificing too much upside."
            if dominant_driver
            else "The winning strategy is the one that delivers the strongest deterministic mix of revenue upside, downside control, and execution confidence."
        )
        response["potential_impact"] = (
            f"{strategy_name} is projected to improve revenue by {self._format_percent(revenue_impact, 1) if revenue_impact is not None else 'a positive amount'}"
            f"{f' with about {self._format_percent((success_probability or 0.0) * 100.0 if success_probability is not None and success_probability <= 1.0 else (success_probability or 0.0), 1)} modeled success' if success_probability is not None else ''}"
            f"{f' and a risk-reduction score of {round(risk_reduction, 2)}.' if risk_reduction is not None else '.'}"
        )
        response["follow_up_questions"] = [
            "Would you like to compare the top strategies side by side?",
            "Do you want to test this recommendation in a scenario simulation?",
            "Should we prioritize growth or risk reduction first?",
        ]

    def _apply_explain_strategy_option_contract(self, *, response: Dict[str, Any]) -> None:
        strategy_name = self._resolve_strategy_name(response=response)
        if not strategy_name:
            self._apply_explain_recommendation_contract(response=response)
            return

        option = self._strategy_option(response=response, strategy_name=strategy_name)
        playbook = self._strategy_playbook(response=response, strategy_name=strategy_name)
        dominant_driver = self._dominant_driver_label(response)
        top_option = (self._ranked_strategies(response) or [{}])[0]
        top_name = self._humanize_text(str(top_option.get("strategy_name") or "").strip())
        rank = self._as_int(option.get("rank")) if option else None
        is_top = bool(rank == 1) if rank is not None else bool(top_name and StrategyPlaybookService.same_strategy(strategy_name, top_name))
        revenue_impact = self._as_float(option.get("expected_revenue_impact_pct")) if option else None
        margin_impact = self._as_float(option.get("expected_margin_impact_pct")) if option else None
        risk_reduction = self._as_float(option.get("risk_reduction_score")) if option else None
        success_probability = self._as_float(option.get("probability_of_success")) if option else None
        supporting_metrics = response.get("supporting_metrics") or {}
        impact = response.get("impact") or {}
        top_sku_share = self._as_float(impact.get("top1_sku_share_percent"), supporting_metrics.get("top1_sku_share_percent"))
        top_three_share = self._as_float(impact.get("top3_sku_share_percent"), supporting_metrics.get("top3_sku_share_percent"))
        summary = self._humanize_text(str(playbook.get("summary") or "").strip())
        when_to_use = self._humanize_text(str(playbook.get("when_to_use") or "").strip())
        watchouts = self._humanize_text(str(playbook.get("watchouts") or "").strip())
        primary_actions = [self._humanize_text(str(item).strip()) for item in list(playbook.get("primary_actions") or []) if str(item).strip()]
        success_metrics = [self._humanize_text(str(item).strip()) for item in list(playbook.get("success_metrics") or []) if str(item).strip()]
        rationale = self._humanize_text(
            str(
                ((option.get("playbook") or {}) if isinstance(option, dict) else {}).get("deterministic_rationale")
                or ((option.get("recommended_mitigation") or {}) if isinstance(option, dict) else {}).get("rationale")
                or ""
            ).strip()
        )

        if top_sku_share is not None:
            response["key_finding"] = (
                f"Concentration risk is too high because the top SKU still accounts for {self._format_percent(top_sku_share, 1)} "
                "of revenue, leaving too much of the business tied to a small SKU set."
            )
        elif is_top:
            response["key_finding"] = f"Concentration risk is too high because too much revenue still depends on a narrow SKU base."
        elif rank is not None and top_name:
            response["key_finding"] = f"{strategy_name} is a valid mitigation program for reducing structural concentration."
        else:
            response["key_finding"] = f"{strategy_name} is a valid way to reduce structural business fragility."
        response["problem"] = response["key_finding"]
        response["main_drivers"] = self._dedupe_driver_list(
            [
                dominant_driver,
                "High product concentration" if top_sku_share is not None and top_sku_share >= 20.0 else "",
                "SKU Dependency Risk" if top_sku_share is not None else "",
                "Concentration Risk Reduction Program execution",
            ]
        )
        response["cause"] = (
            "This program is the lead option because it lowers concentration without materially hurting revenue."
            if is_top
            else "This program directly addresses concentration pressure and can still be executed as a focused resilience move."
        )

        expected_parts: List[str] = ["Lower concentration risk"]
        if revenue_impact is not None:
            expected_parts.append(f"{self._format_percent(revenue_impact, 1)} modeled revenue lift")
        else:
            expected_parts.append("modest revenue lift")
        if margin_impact is not None:
            expected_parts.append(f"{self._format_percent(margin_impact, 1)} modeled margin improvement")
        else:
            expected_parts.append("healthier margin quality")
        expected_parts.append("stronger resilience")
        response["potential_impact"] = ", ".join(expected_parts[:-1]) + f", and {expected_parts[-1]}."

        response["strategic_insight"] = response["cause"]

        response["recommended_decision"] = strategy_name
        response["recommended_next_step"] = {
            "label": "Validate execution plan",
            "path": "/dashboard/decision-scenarios",
            "reason": (
                f"Pressure-test {strategy_name} against current concentration and downside signals before rollout, then execute the first two owned actions."
            ),
        }
        response["expected_outcome"] = {
            "answer_contract": "named_strategy_execution",
            "requested_strategy": strategy_name,
            "current_rank": rank,
            "is_current_top_strategy": is_top,
            "deterministic_rationale": rationale or None,
            "primary_actions": primary_actions[:3],
            "monitoring_metrics": self._strategy_monitor_items(
                strategy_name=strategy_name,
                top_sku_share=top_sku_share,
                top_three_share=top_three_share,
            ),
            "execution_target": self._strategy_execution_target(top_sku_share=top_sku_share),
            "success_metrics": success_metrics[:3],
            "watchouts": watchouts or None,
            "expected_outcome_summary": response["potential_impact"],
        }
        response["follow_up_questions"] = [
            f"Do you want a 30-60-90 day execution plan for {strategy_name}?",
            f"Should we pressure-test {strategy_name} in a downside scenario before rollout?",
            f"Do you want to pressure-test {strategy_name} in a scenario simulation?",
        ]
        response["navigation_actions"] = self._merge_navigation_actions(
            primary=response["recommended_next_step"],
            actions=list(response.get("navigation_actions") or []),
        )

    def _strategy_monitor_items(
        self,
        *,
        strategy_name: str,
        top_sku_share: float | None,
        top_three_share: float | None,
    ) -> List[str]:
        monitors: List[str] = []
        if top_sku_share is not None:
            monitors.append(f"Top-SKU share ({self._format_percent(top_sku_share, 1)} now)")
        else:
            monitors.append("Top-SKU share")
        if top_three_share is not None:
            monitors.append(f"Top-3 SKU share ({self._format_percent(top_three_share, 1)} now)")
        else:
            monitors.append("Top-3 SKU share")
        normalized = str(strategy_name or "").lower()
        if any(token in normalized for token in ("sku", "concentration", "portfolio", "divers")):
            monitors.append("Secondary-SKU revenue contribution")
        else:
            monitors.append("Revenue contribution from secondary growth pools")
        monitors.append("Margin stability")
        return monitors[:4]

    @staticmethod
    def _strategy_execution_target(*, top_sku_share: float | None) -> str | None:
        if top_sku_share is None:
            return "Set a top-SKU concentration threshold and review it weekly."
        if top_sku_share >= 35.0:
            target = max(25, round(top_sku_share - 7.0))
        elif top_sku_share >= 25.0:
            target = max(20, round(top_sku_share - 5.0))
        elif top_sku_share >= 15.0:
            target = max(12, round(top_sku_share - 3.0))
        else:
            return "Set a top-SKU concentration threshold and review it weekly."
        return f"Reduce top-SKU share below {target}% over the next two quarters."

    @staticmethod
    def _sku_concentration_severity(top_sku_share: float | None) -> str:
        if top_sku_share is None:
            return "elevated"
        if top_sku_share >= 50.0:
            return "extreme"
        if top_sku_share >= 35.0:
            return "high"
        if top_sku_share >= 20.0:
            return "elevated"
        return "meaningful"

    def _risk_diagnosis_key_finding(
        self,
        *,
        dominant_driver_key: str,
        dominant_driver: str,
        top_sku_share: float | None,
        top_customer_share: float | None,
        top_city_share: float | None,
    ) -> str:
        if dominant_driver_key in {"sku_dependency_risk", "revenue_fragility_index"}:
            if top_sku_share is not None:
                severity = self._sku_concentration_severity(top_sku_share)
                return (
                    f"Revenue resilience is being hurt most by {severity} SKU concentration. The top SKU accounts for "
                    f"{self._format_percent(top_sku_share, 1)} of revenue, so too much of the business depends on one product line."
                )
            return "Revenue resilience is being hurt most by SKU concentration. Too much of the business still depends on a narrow product mix."
        if dominant_driver_key == "geographic_exposure_risk":
            if top_city_share is not None:
                return (
                    f"Revenue resilience is being hurt most by geographic concentration. The top market still carries "
                    f"{self._format_percent(top_city_share, 1)} of revenue, so too much downside sits in one region."
                )
            return "Revenue resilience is being hurt most by geographic concentration in too few markets."
        if dominant_driver_key == "operational_volatility_score":
            return "Revenue resilience is being hurt most by operational volatility. Execution is unstable enough that performance is becoming harder to absorb and predict."
        if top_customer_share is not None:
            return (
                f"Revenue resilience is being hurt most by customer concentration. The top customer still represents "
                f"{self._format_percent(top_customer_share, 1)} of revenue, leaving the business exposed to a narrow account base."
            )
        if dominant_driver:
            return f"Revenue resilience is being hurt most by {dominant_driver.lower()}."
        return "Revenue resilience is being hurt most by a concentrated and structurally fragile revenue base."

    def _risk_diagnosis_why_it_matters(
        self,
        *,
        response: Dict[str, Any],
        dominant_driver_key: str,
        dominant_driver: str,
        top_sku_share: float | None,
        top_three_share: float | None,
        top_customer_share: float | None,
        top_city_share: float | None,
        operational_volatility: float | None,
    ) -> str:
        if dominant_driver_key in {"sku_dependency_risk", "revenue_fragility_index"}:
            parts: List[str] = []
            if top_three_share is not None:
                parts.append(
                    f"The top three SKUs already make up {self._format_percent(top_three_share, 1)} of revenue, so a slowdown in the hero SKU is not easily absorbed elsewhere in the portfolio."
                )
            elif top_sku_share is not None:
                parts.append(
                    "A demand shock in the hero SKU would hit a disproportionate share of total revenue instead of being absorbed by a broader mix."
                )
            edge = self._causal_edge(response=response, source_driver="sku_dependency_risk", target_driver="revenue_fragility_index")
            if edge:
                parts.append(
                    "That concentration flows directly into revenue fragility, which means one product miss can destabilize the wider business rather than staying isolated."
                )
            if operational_volatility is not None and operational_volatility >= 60.0:
                parts.append(
                    "Operational volatility is also elevated, so once demand shifts, the business has less room to absorb the disruption cleanly."
                )
            if parts:
                return " ".join(parts[:3]).strip()
            return "SKU dependency is still the clearest structural pressure, so one product miss can spread into broader revenue fragility instead of staying contained."
        if dominant_driver_key == "geographic_exposure_risk":
            lead = (
                f"The top market still carries {self._format_percent(top_city_share, 1)} of revenue, so regional weakness would hit too much of the business at once."
                if top_city_share is not None
                else "Revenue is too concentrated in a small set of markets, so regional weakness would hit too much of the business at once."
            )
            return f"{lead} That concentration limits the business's ability to absorb local demand shocks."
        if dominant_driver_key == "operational_volatility_score":
            return "Execution variance is high enough that weak weeks are not staying contained. That makes revenue quality more brittle and harder to defend when demand changes."
        if top_customer_share is not None:
            return (
                f"The top customer still represents {self._format_percent(top_customer_share, 1)} of revenue, so one renewal or demand change would have an outsized effect on the business."
            )
        if dominant_driver:
            return f"{dominant_driver} is still the clearest pressure point, and the business does not have enough diversification to absorb a miss there."
        return "The business remains too dependent on a narrow set of demand drivers, so a localized miss can still spread into broader fragility."

    def _risk_diagnosis_business_impact(
        self,
        *,
        dominant_driver_key: str,
        dominant_driver: str,
        top_sku_share: float | None,
        top_customer_share: float | None,
        top_city_share: float | None,
    ) -> str:
        if dominant_driver_key in {"sku_dependency_risk", "revenue_fragility_index"}:
            if top_sku_share is not None:
                return (
                    f"If the current mix stays this concentrated, a modest demand wobble in the hero SKU can still ripple through "
                    f"{self._format_percent(top_sku_share, 1)} of revenue and leave the business structurally fragile."
                )
            return "If the current mix stays this concentrated, a single product shock can still create outsized downside."
        if dominant_driver_key == "geographic_exposure_risk":
            if top_city_share is not None:
                return (
                    f"If the current regional mix does not broaden, a local slowdown in the top market can still pressure "
                    f"{self._format_percent(top_city_share, 1)} of revenue at once."
                )
            return "If the current regional mix does not broaden, local weakness can still pressure too much of total revenue at once."
        if dominant_driver_key == "operational_volatility_score":
            return "If operating variance stays this high, the business will keep translating small execution misses into unstable revenue quality."
        if top_customer_share is not None:
            return (
                f"If concentration is not reduced, a change in the top account can still pressure {self._format_percent(top_customer_share, 1)} of revenue."
            )
        if dominant_driver:
            return f"If {dominant_driver.lower()} is not reduced, the business will remain more brittle than it should be."
        return "If the current structure does not improve, the business will stay brittle under routine demand or execution shocks."

    def _risk_diagnosis_recommended_decision(
        self,
        *,
        dominant_driver_key: str,
        existing: str,
        top_customer_share: float | None,
        top_city_share: float | None,
    ) -> str:
        if dominant_driver_key in {"sku_dependency_risk", "revenue_fragility_index"}:
            return "Reduce hero-SKU dependency via cross-sell bundles and portfolio mix expansion."
        if dominant_driver_key == "geographic_exposure_risk":
            return "Broaden revenue into the next healthiest markets before the top market carries more of the plan."
        if "customer" in dominant_driver_key:
            return "Diversify top-account concentration with retention guardrails and healthier account mix expansion."
        if dominant_driver_key == "operational_volatility_score":
            return "Compress operating volatility before leaning harder into growth."
        cleaned = self._humanize_text(existing)
        if cleaned:
            return cleaned
        if top_customer_share is not None and top_customer_share >= 25.0:
            return "Diversify top-account concentration with retention guardrails and healthier account mix expansion."
        if top_city_share is not None and top_city_share >= 20.0:
            return "Broaden revenue into the next healthiest markets before the top market carries more of the plan."
        return "Reduce the main structural concentration before leaning harder into growth."

    def _risk_diagnosis_actions(
        self,
        *,
        dominant_driver_key: str,
        recommended_decision: str,
        top_customer_share: float | None,
        top_city_share: float | None,
    ) -> List[str]:
        if dominant_driver_key in {"sku_dependency_risk", "revenue_fragility_index"}:
            actions = [
                "Shift demand toward secondary SKUs through bundles, attach motions, and channel mix changes.",
                "Rebalance sales and marketing incentives away from the hero product toward the next three to five viable products.",
            ]
            if top_customer_share is not None and top_customer_share >= 25.0:
                actions.append("Set explicit concentration guardrails for the top SKU and top customer, then review them weekly.")
            elif top_city_share is not None and top_city_share >= 20.0:
                actions.append("Set explicit concentration guardrails for the top SKU and top market, then review them weekly.")
            else:
                actions.append("Set explicit concentration guardrails for the top SKU and top-3 SKU mix, then review them weekly.")
            return actions
        if dominant_driver_key == "operational_volatility_score":
            playbook = StrategyPlaybookService.playbook("Operational Volatility Compression")
            return [self._humanize_text(str(item).strip()) for item in list(playbook.get("primary_actions") or []) if str(item).strip()]
        if dominant_driver_key == "geographic_exposure_risk":
            return [
                "Expand demand into lower-correlation regions before the top market carries even more of the plan.",
                "Rebalance channel and commercial focus toward the next healthiest markets with credible repeat demand.",
                "Set explicit regional concentration guardrails and review them every week.",
            ]
        if "customer" in dominant_driver_key:
            return [
                "Reduce dependency on the top account by expanding the next healthiest customer cohorts.",
                "Pair retention actions with pricing discipline so concentration declines without margin leakage.",
                "Set account concentration guardrails and review them every week.",
            ]
        heuristic = StrategyPlaybookService.playbook(recommended_decision or "risk mitigation")
        return [self._humanize_text(str(item).strip()) for item in list(heuristic.get("primary_actions") or []) if str(item).strip()]

    def _risk_diagnosis_monitor_items(
        self,
        *,
        dominant_driver_key: str,
        top_sku_share: float | None,
        top_three_share: float | None,
        top_customer_share: float | None,
        top_city_share: float | None,
    ) -> List[str]:
        if dominant_driver_key in {"sku_dependency_risk", "revenue_fragility_index"}:
            return self._strategy_monitor_items(
                strategy_name="Concentration Risk Reduction Program",
                top_sku_share=top_sku_share,
                top_three_share=top_three_share,
            )
        if dominant_driver_key == "operational_volatility_score":
            return [
                "Operational volatility score",
                "Weekly service or fulfillment variance",
                "Revenue stability by week",
                "Margin stability",
            ]
        if dominant_driver_key == "geographic_exposure_risk":
            return [
                f"Top-market share ({self._format_percent(top_city_share, 1)} now)" if top_city_share is not None else "Top-market share",
                "Top-3 market share",
                "Revenue contribution from secondary regions",
                "Margin stability",
            ]
        if "customer" in dominant_driver_key:
            return [
                f"Top-customer share ({self._format_percent(top_customer_share, 1)} now)" if top_customer_share is not None else "Top-customer share",
                "Top-5 customer share",
                "Revenue contribution from secondary accounts",
                "Margin stability",
            ]
        return ["Primary structural risk score", "Revenue resilience trend", "Execution stability", "Margin stability"]

    def _risk_diagnosis_execution_target(
        self,
        *,
        dominant_driver_key: str,
        top_sku_share: float | None,
        top_customer_share: float | None,
        top_city_share: float | None,
    ) -> str | None:
        if dominant_driver_key in {"sku_dependency_risk", "revenue_fragility_index"}:
            if top_sku_share is not None and top_sku_share >= 60.0:
                return "Reduce top-SKU share below 65% over the next two quarters, then below 55% in the following two quarters."
            return self._strategy_execution_target(top_sku_share=top_sku_share)
        if "customer" in dominant_driver_key:
            if top_customer_share is None:
                return "Set a top-customer concentration threshold and review it weekly."
            target = max(20, round(top_customer_share - 5.0)) if top_customer_share >= 25.0 else max(12, round(top_customer_share - 3.0))
            return f"Reduce top-customer share below {target}% over the next two quarters."
        if dominant_driver_key == "geographic_exposure_risk":
            if top_city_share is None:
                return "Set a top-market concentration threshold and review it weekly."
            target = max(18, round(top_city_share - 5.0)) if top_city_share >= 25.0 else max(12, round(top_city_share - 3.0))
            return f"Reduce top-market share below {target}% over the next two quarters."
        if dominant_driver_key == "operational_volatility_score":
            return "Set a weekly volatility reduction target and hold owner-level variance reviews until the signal normalizes."
        return None

    def _risk_diagnosis_expected_outcome(self, *, dominant_driver_key: str, downside_reduction: float | None) -> str:
        if dominant_driver_key in {"sku_dependency_risk", "revenue_fragility_index"}:
            lead = "Lower concentration risk, stronger revenue resilience, and a healthier revenue mix."
        elif dominant_driver_key == "operational_volatility_score":
            lead = "Lower operating variance, steadier revenue quality, and safer execution."
        elif dominant_driver_key == "geographic_exposure_risk":
            lead = "Lower regional concentration risk and a more resilient demand base."
        elif "customer" in dominant_driver_key:
            lead = "Lower customer concentration risk and a more durable revenue base."
        else:
            lead = "Lower structural risk and a more resilient business."
        if downside_reduction is not None:
            return f"{lead} Current modeling suggests downside could improve by about {self._format_percent(downside_reduction, 1)} if execution holds."
        return lead

    def _forecast_monitor_items(
        self,
        *,
        expected_revenue: float | None,
        headline_ready: bool,
        output_confidence: str | None,
    ) -> List[str]:
        monitors: List[str] = []
        if expected_revenue is not None:
            monitors.append(f"Actual 90-day revenue vs {self._format_currency(expected_revenue)} outlook")
        else:
            monitors.append("Actual revenue versus the 90-day outlook")
        monitors.append("Weekly revenue pace against the forecast path")
        monitors.append(
            "Forecast calibration status"
            if headline_ready
            else "Forecast calibration status until downside metrics become auditable"
        )
        if output_confidence:
            monitors.append(f"Forecast confidence label ({output_confidence})")
        else:
            monitors.append("Scenario downside triggers")
        return monitors[:4]

    def _apply_alternative_strategy_contract(self, *, response: Dict[str, Any]) -> None:
        ranked = self._ranked_strategies(response)
        if len(ranked) < 2:
            return
        top = ranked[0]
        alternative = ranked[1]
        alternative_name = self._humanize_text(str(alternative.get("strategy_name") or "").strip())
        top_name = self._humanize_text(str(top.get("strategy_name") or "").strip())
        dominant_driver = self._dominant_driver_label(response)
        response["key_finding"] = f"The strongest alternative to {top_name} is {alternative_name}."
        response["problem"] = response["key_finding"]
        response["cause"] = (
            f"{alternative_name} is the next-best option once {dominant_driver or 'the main structural driver'} is weighed against upside and downside tradeoffs."
        )
        response["potential_impact"] = self._strategy_tradeoff_summary(alternative)
        response["strategic_insight"] = (
            f"{alternative_name} is the most credible backup plan if you decide not to lead with {top_name}."
        )
        response["recommended_decision"] = alternative_name
        response["expected_outcome"] = {
            "primary_option": top_name,
            "alternative_option": alternative_name,
            "alternative_tradeoff": self._format_strategy_option(alternative),
        }
        response["follow_up_questions"] = [
            "Would you like to compare the primary and alternative options side by side?",
            "Do you want to test the alternative in a scenario simulation?",
            "Should we compare execution difficulty next?",
        ]

    def _strategy_tradeoff_summary(self, option: Dict[str, Any]) -> str:
        name = self._humanize_text(str(option.get("strategy_name") or "").strip())
        if not name:
            return ""
        revenue = self._as_float(option.get("expected_revenue_impact_pct"))
        success = self._as_float(option.get("probability_of_success"))
        downside = self._as_float(option.get("downside_probability"))
        risk_reduction = self._as_float(option.get("risk_reduction_score"))
        parts = [name]
        if revenue is not None:
            parts.append(f"{self._format_percent(revenue, 1)} modeled revenue impact")
        if success is not None:
            success_pct = success * 100.0 if success <= 1.0 else success
            parts.append(f"{self._format_percent(success_pct, 1)} modeled success")
        if downside is not None:
            downside_pct = downside * 100.0 if downside <= 1.0 else downside
            parts.append(f"{self._format_percent(downside_pct, 1)} modeled downside")
        if risk_reduction is not None:
            parts.append(f"{round(risk_reduction, 2)} modeled risk-reduction score")
        return f"{parts[0]} offers {'; '.join(parts[1:])}.".replace(" offers .", ".")

    def _format_strategy_option(self, option: Dict[str, Any]) -> Dict[str, Any]:
        name = self._humanize_text(str(option.get("strategy_name") or "").strip())
        revenue = self._as_float(option.get("expected_revenue_impact_pct"))
        success = self._as_float(option.get("probability_of_success"))
        downside = self._as_float(option.get("downside_probability"))
        risk_reduction = self._as_float(option.get("risk_reduction_score"))
        confidence = self._as_float(option.get("confidence_score"))
        feasibility = self._as_float(option.get("operational_feasibility"))
        return {
            "strategy": name,
            "expected_revenue_impact_pct": self._format_percent(revenue, 2) if revenue is not None else None,
            "probability_of_success": self._format_percent((success * 100.0) if success is not None and success <= 1.0 else success, 1)
            if success is not None
            else None,
            "downside_probability": self._format_percent((downside * 100.0) if downside is not None and downside <= 1.0 else downside, 1)
            if downside is not None
            else None,
            "risk_reduction_score": f"{risk_reduction:.2f}" if risk_reduction is not None else None,
            "confidence_score": self._format_percent((confidence * 100.0) if confidence is not None and confidence <= 1.0 else confidence, 1)
            if confidence is not None
            else None,
            "operational_feasibility": self._format_percent((feasibility * 100.0) if feasibility is not None and feasibility <= 1.0 else feasibility, 1)
            if feasibility is not None
            else None,
        }

    def _derive_key_finding(self, response: Dict[str, Any]) -> str:
        strategy_name = self._top_strategy_name(response)
        dominant_driver = self._dominant_driver_label(response)
        supporting_metrics = response.get("supporting_metrics") or {}
        impact = response.get("impact") or {}
        question = str(response.get("question") or ((response.get("meta") or {}) if isinstance(response.get("meta"), dict) else {}).get("question") or "").strip().lower()
        top_sku_share = self._as_float(
            impact.get("top1_sku_share_percent"),
            supporting_metrics.get("top1_sku_share_percent"),
        )
        downside = self._as_float(
            impact.get("downside_probability_3m"),
            supporting_metrics.get("downside_probability_3m"),
        )
        composite_score = self._as_float(supporting_metrics.get("composite_intelligence_score"))

        if strategy_name:
            return f"The best current strategy is {strategy_name}."
        if dominant_driver and "revenue" in question and "risk" in question and any(
            token in question for token in ("next quarter", "next 90 days", "near term", "near-term")
        ):
            return f"The biggest risk to revenue next quarter is {dominant_driver}."
        if top_sku_share is not None and top_sku_share >= 25.0:
            return "Business performance is currently constrained by SKU concentration risk."
        if dominant_driver:
            return f"The biggest current business risk is {dominant_driver}."
        if downside is not None and downside >= 0.35:
            return f"Near-term downside exposure is elevated at {self._format_percent(downside * 100.0, 1)}."
        if composite_score is not None and composite_score < 70.0:
            return f"Composite intelligence score is below executive target at {round(composite_score, 2)}."

        problem = self._humanize_text(str(response.get("problem") or "").strip())
        if problem and not self._has_process_language(problem):
            return problem
        return "The current business picture requires action before the next major decision."

    def _derive_pending_key_finding(self, response: Dict[str, Any]) -> str:
        scenario = self._scenario_context(response)
        return scenario["queued_key_finding"]

    def _derive_business_cause(self, response: Dict[str, Any]) -> str:
        if self._is_pending_simulation(response):
            scenario = self._scenario_context(response)
            return scenario["queued_cause"]
        raw_cause = self._humanize_text(str(response.get("cause") or "").strip())
        if (
            raw_cause
            and "no single dominant" not in raw_cause.lower()
            and not self._has_process_language(raw_cause)
            and not self._cause_uses_metric_driver(raw_cause)
        ):
            return raw_cause

        dominant_driver = self._dominant_driver_label(response)
        if dominant_driver:
            return f"{dominant_driver} is the strongest structural pressure in the current business."

        strategy_name = self._top_strategy_name(response)
        if strategy_name:
            return f"{strategy_name} outranks the other current options after deterministic risk and revenue tradeoff scoring."

        raw_problem = self._humanize_text(str(response.get("problem") or "").strip())
        return raw_problem or "The current deterministic evidence points to a business issue that needs further review."

    def _derive_pending_strategic_insight(self, response: Dict[str, Any]) -> str:
        scenario = self._scenario_context(response)
        dominant_driver = self._dominant_driver_label(response)
        if scenario["trigger_label"] == "recovery plan":
            if dominant_driver:
                return (
                    "This queued run will compare recovery options against the current business structure and show "
                    f"whether {dominant_driver} is the main constraint on recovery."
                )
            return (
                "This queued run will compare recovery options against the current business structure before the final "
                "deterministic recommendation is issued."
            )
        if scenario["trigger_label"] == "strategy validation":
            if dominant_driver:
                return (
                    f"This queued run will show whether {scenario['trigger_subject']} still improves resilience if downside is amplified by {dominant_driver}."
                )
            return (
                f"This queued run will confirm whether {scenario['trigger_subject']} remains the strongest deterministic option under the requested business stress."
            )
        if dominant_driver:
            return (
                f"This queued run will show whether {scenario['trigger_subject']} stays a direct operating problem "
                f"or is amplified by {dominant_driver}."
            )
        return (
            f"This queued run will show how {scenario['trigger_subject']} propagates through the current business structure "
            "before the final deterministic recommendation is issued."
        )

    def _derive_strategic_insight(self, response: Dict[str, Any]) -> str:
        existing = self._humanize_text(str(response.get("strategic_insight") or "").strip())
        strategy_name = self._top_strategy_name(response)
        dominant_driver = self._dominant_driver_label(response)
        impact = response.get("impact") or {}
        supporting_metrics = response.get("supporting_metrics") or {}
        downside = self._as_float(
            impact.get("downside_probability_3m"),
            supporting_metrics.get("downside_probability_3m"),
        )

        if strategy_name and dominant_driver and downside is not None and downside <= 0.05:
            return (
                f"Even though near-term downside risk is low, {dominant_driver} remains a structural weakness, "
                f"so {strategy_name} is the strongest deterministic move for safer growth."
            )
        if strategy_name and dominant_driver:
            return f"{strategy_name} is the strongest deterministic move because current exposure is concentrated in {dominant_driver}."
        if dominant_driver:
            return f"{dominant_driver} is the clearest structural pressure in the business and should anchor the next executive decision."
        if existing:
            return existing
        return self._humanize_text(str(response.get("recommended_decision") or response.get("problem") or "").strip())

    @staticmethod
    def _extract_main_drivers(response: Dict[str, Any]) -> List[str]:
        drivers: List[str] = []
        impact = response.get("impact") or {}
        supporting_metrics = response.get("supporting_metrics") or {}

        dominant_driver = AskResilyticsService._dominant_driver_label(response)
        if dominant_driver:
            drivers.append(dominant_driver)

        top_sku_share = AskResilyticsService._as_float(
            impact.get("top1_sku_share_percent"),
            supporting_metrics.get("top1_sku_share_percent"),
        )
        if top_sku_share is not None and top_sku_share >= 20.0:
            drivers.append("High product concentration")

        top_customer_share = AskResilyticsService._as_float(
            impact.get("top_customer_share_percent"),
            supporting_metrics.get("top_customer_share_percent"),
        )
        if top_customer_share is not None and top_customer_share >= 25.0:
            drivers.append("Customer concentration remains elevated")

        top_city_share = AskResilyticsService._as_float(
            impact.get("top_city_share_percent"),
            supporting_metrics.get("top_city_share_percent"),
        )
        if top_city_share is not None and top_city_share >= 20.0:
            drivers.append("Revenue is concentrated in a small group of markets")

        driver_contributions = impact.get("driver_contributions") or supporting_metrics.get("driver_contributions")
        if isinstance(driver_contributions, list):
            for item in driver_contributions[:4]:
                if not isinstance(item, dict):
                    continue
                label = AskResilyticsService._format_driver_label(str(item.get("driver_label") or item.get("name") or "").strip())
                if not label or AskResilyticsService._driver_is_metric(label) or AskResilyticsService._has_process_language(label):
                    continue
                drivers.append(label)

        strategy_name = AskResilyticsService._top_strategy_name(response)
        if strategy_name:
            drivers.append(f"{strategy_name} offers the strongest deterministic improvement path")

        if not drivers:
            strategic_insight = AskResilyticsService._humanize_text(str(response.get("strategic_insight") or "").strip())
            if strategic_insight:
                drivers.append(strategic_insight)

        return AskResilyticsService._dedupe_driver_list(drivers)

    def _extract_pending_drivers(self, response: Dict[str, Any]) -> List[str]:
        """Build the queued main_drivers list.

        The first slot is anchored to the user's scenario trigger so a
        question like *"What happens if customer churn rises 10%?"* never
        leads with a baseline structural risk such as *"SKU Dependency Risk"*.
        Concentration drivers and the dominant deterministic driver are
        preserved as supporting context.
        """

        trigger = self._scenario_trigger(response)
        dominant_driver = self._dominant_driver_label(response)
        impact = response.get("impact") or {}
        supporting_metrics = response.get("supporting_metrics") or {}
        top_sku_share = self._as_float(
            impact.get("top1_sku_share_percent"),
            supporting_metrics.get("top1_sku_share_percent"),
        )
        top_city_share = self._as_float(
            impact.get("top_city_share_percent"),
            supporting_metrics.get("top_city_share_percent"),
        )
        concentration: List[str] = []
        if top_sku_share is not None and top_sku_share >= 20.0:
            concentration.append("High product concentration")
        if top_city_share is not None and top_city_share >= 20.0:
            concentration.append("Revenue is concentrated in a small group of markets")
        # Filter out placeholder dominant labels so we don't surface things
        # like "Recovery pathway under evaluation" twice.
        cleaned_dominant = (
            dominant_driver
            if dominant_driver and not self._is_placeholder_driver(dominant_driver)
            else None
        )
        drivers = queued_main_drivers(
            trigger,
            dominant_driver=cleaned_dominant,
            concentration_drivers=concentration,
        )
        return self._dedupe_driver_list(drivers)

    def _summarize_pending_impact(self, response: Dict[str, Any]) -> str:
        scenario = self._scenario_context(response)
        dominant_driver = self._dominant_driver_label(response)
        impact = response.get("impact") or {}
        supporting_metrics = response.get("supporting_metrics") or {}
        top_sku_share = self._as_float(
            impact.get("top1_sku_share_percent"),
            supporting_metrics.get("top1_sku_share_percent"),
        )
        top_city_share = self._as_float(
            impact.get("top_city_share_percent"),
            supporting_metrics.get("top_city_share_percent"),
        )

        if scenario["trigger_label"] == "recovery plan":
            if dominant_driver:
                return (
                    "The model is comparing recovery options against the current business structure. "
                    f"Baseline signals suggest recovery performance may still be constrained by {dominant_driver}, "
                    "but the completed deterministic run will confirm the strongest recovery path."
                )
            if top_sku_share is not None and top_sku_share >= 20.0:
                return (
                    "The model is comparing recovery options against the current business structure. "
                    f"Baseline product concentration is already elevated at {self._format_percent(top_sku_share, 2)}, "
                    "so the completed run will show which recovery path best reduces concentration-led downside."
                )
            return (
                "The model is comparing recovery options against the current business structure. "
                "The completed deterministic run will identify the strongest recovery path."
            )
        if scenario["trigger_label"] == "strategy validation":
            if dominant_driver:
                return (
                    f"The model is testing whether {scenario['trigger_subject']} still holds under the requested business stress. "
                    f"Baseline signals suggest downside may still be amplified by {dominant_driver}, so the completed run will confirm whether the recommendation still wins."
                )
            return (
                f"The model is testing whether {scenario['trigger_subject']} still holds under the requested business stress. "
                "The completed deterministic run will confirm whether the recommendation remains the best option."
            )

        if dominant_driver:
            return (
                f"The model is testing how {scenario['trigger_phrase']} propagates through the current business structure. "
                f"Baseline signals suggest the final downside may be amplified by {dominant_driver}, but the completed deterministic run will confirm that."
            )
        if top_sku_share is not None and top_sku_share >= 20.0:
            return (
                f"The model is testing how {scenario['trigger_phrase']} propagates through the current business structure. "
                f"Baseline concentration is already elevated at {self._format_percent(top_sku_share, 2)}, so the completed run will show whether that concentration amplifies downside."
            )
        if top_city_share is not None and top_city_share >= 20.0:
            return (
                f"The model is testing how {scenario['trigger_phrase']} propagates through the current business structure. "
                f"Revenue concentration in the top market is {self._format_percent(top_city_share, 2)}, so the completed run will show whether that concentration amplifies downside."
            )
        return (
            f"The model is testing how {scenario['trigger_phrase']} propagates through the current business structure. "
            "The completed deterministic run will confirm the final downside and the best mitigation path."
        )

    @staticmethod
    def _summarize_potential_impact(response: Dict[str, Any]) -> str:
        provenance = response.get("provenance") or {}

        summary = AskResilyticsService.format_impact_summary(response=response)
        if summary:
            return summary

        provenance_summary = str(provenance.get("provenance_summary") or "").strip()
        if provenance_summary:
            return AskResilyticsService._humanize_text(provenance_summary)
        return "Use the recommended next step to inspect the supporting module before acting on this decision."

    @staticmethod
    def format_metric_value(key: str, value: Any) -> str:
        normalized_key = str(key or "").strip().lower()
        if value in (None, "", [], {}):
            return ""
        if normalized_key == "downside_probability_3m" and isinstance(value, (int, float)):
            probability = float(value) * 100.0
            if probability <= 5.0:
                return f"Near-term downside risk remains low at {AskResilyticsService._format_percent(probability, 1)}."
            return f"Near-term downside probability is {AskResilyticsService._format_percent(probability, 1)}."
        if normalized_key in {"expected_total_revenue_3m", "forecast_mean"} and isinstance(value, (int, float)):
            return f"Expected 90-day revenue is {AskResilyticsService._format_currency(float(value))}."
        if normalized_key in {"projected_revenue_delta_pct", "expected_revenue_impact_pct", "projected_revenue_recovery_pct"} and isinstance(value, (int, float)):
            return f"The recommended move is projected to improve revenue by {AskResilyticsService._format_percent(float(value), 1)}."
        if normalized_key in {"top1_sku_share_percent", "hero_sku_share_percent"} and isinstance(value, (int, float)):
            return f"Top SKU concentration remains elevated at {AskResilyticsService._format_percent(float(value), 2)}."
        if normalized_key == "top_city_share_percent" and isinstance(value, (int, float)):
            return f"Revenue concentration across the top market is {AskResilyticsService._format_percent(float(value), 2)}."
        if normalized_key == "top_customer_share_percent" and isinstance(value, (int, float)):
            return f"Top-customer concentration is {AskResilyticsService._format_percent(float(value), 2)}."
        if normalized_key == "probability_of_success" and isinstance(value, (int, float)):
            probability = float(value) * 100.0 if float(value) <= 1.0 else float(value)
            return f"Modeled strategy success probability is {AskResilyticsService._format_percent(probability, 1)}."
        if normalized_key in {"confidence_interval_3m", "confidence_interval_95_pct"} and isinstance(value, list) and len(value) >= 2:
            low, high = value[0], value[1]
            if isinstance(low, (int, float)) and isinstance(high, (int, float)):
                return (
                    f"The expected outcome range spans from {AskResilyticsService._format_currency(float(low))} "
                    f"to {AskResilyticsService._format_currency(float(high))}."
                )
        if normalized_key == "job_status":
            return f"Simulation status is {value}."
        if normalized_key == "queue_name":
            return f"Execution is queued in {value}."
        if normalized_key == "dominant_risk_driver":
            return f"The main structural exposure remains {AskResilyticsService._format_driver_label(str(value))}."
        return ""

    @staticmethod
    def format_impact_summary(*, response: Dict[str, Any]) -> str:
        impact = response.get("impact") or {}
        expected_outcome = response.get("expected_outcome") or {}
        supporting_metrics = response.get("supporting_metrics") or {}
        headline_metrics_ready = supporting_metrics.get("headline_metrics_ready")
        calibration_warning = str(
            supporting_metrics.get("calibration_warning")
            or expected_outcome.get("calibration_warning")
            or ""
        ).strip()
        strategy_name = AskResilyticsService._top_strategy_name(response)
        dominant_driver = AskResilyticsService._dominant_driver_label(response)
        downside = AskResilyticsService._as_float(
            impact.get("downside_probability_3m"),
            expected_outcome.get("downside_probability_3m"),
            supporting_metrics.get("downside_probability_3m"),
        )
        revenue_delta = AskResilyticsService._as_float(
            impact.get("projected_revenue_delta_pct"),
            expected_outcome.get("expected_revenue_impact_pct"),
            expected_outcome.get("projected_revenue_recovery_pct"),
        )
        success_probability = AskResilyticsService._as_float(
            expected_outcome.get("probability_of_success"),
            supporting_metrics.get("probability_of_success"),
        )
        top_sku_share = AskResilyticsService._as_float(
            impact.get("top1_sku_share_percent"),
            supporting_metrics.get("top1_sku_share_percent"),
        )

        if headline_metrics_ready is False:
            return (
                "Forecast outputs are directional only right now. "
                f"{calibration_warning or 'Backtest coverage is insufficient for an auditable downside claim.'}"
            )

        if downside is not None and revenue_delta is not None and downside <= 0.05 and (dominant_driver or top_sku_share is not None):
            move = strategy_name or "the recommended move"
            lead = (
                f"Near-term downside risk remains low, while {move} is projected to improve revenue by "
                f"{AskResilyticsService._format_percent(revenue_delta, 1)}"
            )
            if success_probability is not None:
                probability_pct = success_probability * 100.0 if success_probability <= 1.0 else success_probability
                lead = f"{lead} with about {AskResilyticsService._format_percent(probability_pct, 1)} modeled success"
            lead = f"{lead}."
            if top_sku_share is not None and top_sku_share >= 20.0:
                return (
                    f"{lead} Even though immediate downside is contained, top SKU concentration remains elevated at "
                    f"{AskResilyticsService._format_percent(top_sku_share, 2)}, so this is a proactive resilience move."
                )
            if dominant_driver:
                return (
                    f"{lead} Even though immediate downside is contained, {dominant_driver} remains a structural weakness "
                    "that can limit resilient growth."
                )

        priorities = [
            (
                "downside_probability_3m",
                impact.get("downside_probability_3m"),
                expected_outcome.get("downside_probability_3m"),
                supporting_metrics.get("downside_probability_3m"),
            ),
            (
                "expected_total_revenue_3m",
                impact.get("expected_total_revenue_3m"),
                expected_outcome.get("expected_total_revenue_3m"),
                supporting_metrics.get("expected_total_revenue_3m"),
            ),
            (
                "projected_revenue_delta_pct",
                impact.get("projected_revenue_delta_pct"),
                expected_outcome.get("expected_revenue_impact_pct"),
                expected_outcome.get("projected_revenue_recovery_pct"),
            ),
            ("top1_sku_share_percent", impact.get("top1_sku_share_percent"), supporting_metrics.get("top1_sku_share_percent"), None),
            ("top_city_share_percent", impact.get("top_city_share_percent"), supporting_metrics.get("top_city_share_percent"), None),
            ("top_customer_share_percent", impact.get("top_customer_share_percent"), supporting_metrics.get("top_customer_share_percent"), None),
            ("probability_of_success", expected_outcome.get("probability_of_success"), supporting_metrics.get("probability_of_success"), None),
            ("dominant_risk_driver", impact.get("dominant_risk_driver"), supporting_metrics.get("dominant_risk_driver"), None),
            ("confidence_interval_3m", impact.get("confidence_interval_3m"), expected_outcome.get("confidence_interval_3m"), None),
            ("job_status", impact.get("job_status"), None, None),
            ("queue_name", impact.get("queue_name"), None, None),
        ]
        snippets: List[str] = []
        seen: set[str] = set()
        for key, first, second, third in priorities:
            value = next((item for item in (first, second, third) if item not in (None, "", [], {})), None)
            text = AskResilyticsService.format_metric_value(key, value)
            if not text:
                continue
            normalized = text.lower()
            if normalized in seen:
                continue
            seen.add(normalized)
            snippets.append(text)
            if len(snippets) >= 3:
                break
        if snippets:
            return " ".join(snippets)

        expected_summary = AskResilyticsService.format_expected_outcome(expected_outcome)
        if expected_summary:
            return expected_summary
        return ""

    @staticmethod
    def format_expected_outcome(expected_outcome: Dict[str, Any]) -> str:
        if not isinstance(expected_outcome, dict):
            return ""
        if expected_outcome.get("scenario_run_id") or expected_outcome.get("shock_run_id"):
            return "The requested simulation has been queued and will return a structured result once processing completes."
        top_driver = str(expected_outcome.get("top_driver") or "").strip()
        if top_driver:
            return f"The leading impact path is currently driven by {AskResilyticsService._format_driver_label(top_driver)}."
        distribution = str(expected_outcome.get("distribution_family") or "").strip()
        if distribution:
            return f"Forecast risk is currently modeled with a {distribution} distribution."
        return ""

    def _normalize_expected_outcome(self, response: Dict[str, Any]) -> Dict[str, Any]:
        expected_outcome = response.get("expected_outcome") or {}
        if not isinstance(expected_outcome, dict):
            return expected_outcome

        normalized_expected_outcome = dict(expected_outcome)
        top_driver = str(normalized_expected_outcome.get("top_driver") or "").strip()
        dominant_driver = self._dominant_driver_label(response)
        driver_contributions = (response.get("supporting_metrics") or {}).get("driver_contributions") or []
        top_contribution = driver_contributions[0] if isinstance(driver_contributions, list) and driver_contributions else {}
        if top_driver and self._driver_is_metric(self._format_driver_label(top_driver)) and dominant_driver:
            normalized_expected_outcome["top_driver"] = dominant_driver
            if isinstance(top_contribution, dict) and top_contribution.get("contribution_score") is not None:
                normalized_expected_outcome["top_driver_score"] = top_contribution.get("contribution_score")

        return {
            key: self._normalize_expected_metric(key=key, value=value)
            for key, value in normalized_expected_outcome.items()
        }

    def _normalize_expected_metric(self, *, key: str, value: Any) -> Any:
        normalized_key = str(key or "").strip().lower()
        if isinstance(value, str):
            if normalized_key == "top_driver":
                return self._format_driver_label(value)
            return self._humanize_text(value)
        if isinstance(value, list):
            return [self._normalize_expected_metric(key=key, value=item) for item in value]
        if normalized_key in {"probability_of_success", "downside_probability_3m"} and isinstance(value, (int, float)):
            probability = float(value) * 100.0 if float(value) <= 1.0 else float(value)
            return self._format_percent(probability, 1)
        if normalized_key in {"confidence", "confidence_score"} and isinstance(value, (int, float)):
            return self._executive_confidence_label(float(value))
        if normalized_key in {"expected_revenue_impact_pct", "projected_revenue_recovery_pct", "projected_downside_reduction_pct"} and isinstance(value, (int, float)):
            return self._format_percent(float(value), 2)
        if normalized_key in {"expected_total_revenue_3m", "forecast_mean"} and isinstance(value, (int, float)):
            return self._format_currency(float(value))
        if normalized_key in {"risk_reduction_score", "projected_composite_score_delta"} and isinstance(value, (int, float)):
            return f"{float(value):.2f}"
        if normalized_key == "top_driver" and isinstance(value, str):
            return self._format_driver_label(value)
        if isinstance(value, dict):
            return {
                nested_key: self._normalize_expected_metric(key=nested_key, value=nested_value)
                for nested_key, nested_value in value.items()
            }
        return value

    def _derive_decision_priority(self, response: Dict[str, Any]) -> str:
        if self._is_pending_simulation(response):
            scenario = self._scenario_context(response)
            return f"Medium - the {scenario['trigger_label']} simulation is running, so final action should wait for the completed deterministic result."
        impact = response.get("impact") or {}
        supporting_metrics = response.get("supporting_metrics") or {}
        downside = self._as_float(impact.get("downside_probability_3m"), supporting_metrics.get("downside_probability_3m"))
        top_sku_share = self._as_float(impact.get("top1_sku_share_percent"), supporting_metrics.get("top1_sku_share_percent"))
        top_customer_share = self._as_float(impact.get("top_customer_share_percent"), supporting_metrics.get("top_customer_share_percent"))
        business_health_score = self._as_float(supporting_metrics.get("business_health_score"))
        composite_score = self._as_float(supporting_metrics.get("composite_intelligence_score"))
        dominant_driver = self._dominant_driver_label(response)
        if downside is not None and downside >= 0.35:
            return f"High - downside probability is {self._format_percent(downside * 100.0, 1)}, so near-term exposure needs immediate attention."
        if top_sku_share is not None and top_sku_share >= 25.0:
            return f"High - SKU concentration is {self._format_percent(top_sku_share, 2)}, which raises short-term dependency risk."
        if top_customer_share is not None and top_customer_share >= 35.0:
            return f"High - customer concentration is {self._format_percent(top_customer_share, 2)}, creating immediate resilience risk."
        if business_health_score is not None and business_health_score < 60.0 and dominant_driver:
            return (
                f"High - {self._format_driver_label(dominant_driver)} is already constraining performance, "
                f"and the business health score is {round(business_health_score, 2)}."
            )
        if business_health_score is not None and business_health_score < 60.0:
            return f"High - business health score is {round(business_health_score, 2)}, below a comfortable executive threshold."
        if composite_score is not None and composite_score < 70.0:
            return f"Medium - composite intelligence score is {round(composite_score, 2)}, so action should be prioritized soon."
        if dominant_driver:
            return f"Medium - {self._format_driver_label(dominant_driver)} is the strongest deterministic risk signal and should be addressed next."
        return str(response.get("decision_priority") or "Low - no acute deterministic signal requires urgent intervention.").strip()

    def _confidence_interpretation(self, response: Dict[str, Any]) -> str:
        confidence = response.get("confidence") or {}
        provenance = response.get("provenance") or {}
        label = str(confidence.get("label") or response.get("confidence_level") or "guided").strip().lower()
        reliability = self._as_float(confidence.get("reliability_score"), provenance.get("reliability_score"))
        coverage_days = self._as_float((response.get("data_coverage") or {}).get("days"), provenance.get("data_coverage_days"))
        if label == "high":
            if coverage_days is not None:
                return f"High confidence due to {int(coverage_days)} days of live data coverage and consistent deterministic signals."
            if reliability is not None:
                return f"High confidence because deterministic evidence is stable with reliability {round(reliability, 2)}."
            return "High confidence because deterministic signals align across the available evidence."
        if label in {"medium", "guarded"}:
            if coverage_days is not None:
                return f"{label.capitalize()} confidence because the signal is useful, but it should still be pressure-tested against {int(coverage_days)} days of history."
            return f"{label.capitalize()} confidence because the current evidence is directionally useful but not strong enough for a higher-certainty move."
        if label == "queued":
            return "Confidence will be finalized after the deterministic async workflow completes."
        if label == "guided":
            return "Guided only because the system is prioritizing setup or workflow guidance over full company-specific intelligence."
        return str(response.get("confidence_interpretation") or "Confidence is limited because the current deterministic evidence is weak or incomplete.").strip()

    def _recommended_next_step(self, response: Dict[str, Any]) -> Dict[str, str]:
        state = str(response.get("data_state") or "").strip().lower()
        if state in {"no_data", "insufficient_data"}:
            return {
                "label": "Open onboarding",
                "path": "/dashboard/onboarding",
                "reason": str(response.get("recommended_decision") or "Complete data setup before requesting executive analysis.").strip(),
            }
        impact = response.get("impact") or {}
        supporting_metrics = response.get("supporting_metrics") or {}
        expected_outcome = response.get("expected_outcome") or {}
        strategy_name = self._top_strategy_name(response)
        dominant_driver = str(
            impact.get("dominant_risk_driver")
            or supporting_metrics.get("dominant_risk_driver")
            or expected_outcome.get("top_driver")
            or ""
        ).strip()
        if impact.get("job_status") or response.get("job_id"):
            scenario = self._scenario_context(response)
            if response.get("shock_run_id") or expected_outcome.get("shock_run_id"):
                return {
                    "label": "Open Shock Simulator",
                    "path": "/dashboard/shock-simulator",
                    "reason": f"Review the queued {scenario['trigger_label']} shock and wait for the deterministic result before committing to a mitigation move.",
                }
            if scenario["trigger_label"] == "recovery plan":
                return {
                    "label": "Open Decision Scenarios",
                    "path": "/dashboard/decision-scenarios",
                    "reason": "Review the queued recovery plan simulation and compare deterministic recovery options once the run completes.",
                }
            if scenario["trigger_label"] == "strategy validation":
                return {
                    "label": "Open Decision Scenarios",
                    "path": "/dashboard/decision-scenarios",
                    "reason": f"Review the queued strategy validation for {scenario['trigger_subject']} and compare deterministic outcomes once the run completes.",
                }
            if scenario["trigger_label"] == "downside scenario":
                return {
                    "label": "Open Decision Scenarios",
                    "path": "/dashboard/decision-scenarios",
                    "reason": "Review the queued scenario and compare deterministic outcomes once the run completes.",
                }
            return {
                "label": "Open Decision Scenarios",
                "path": "/dashboard/decision-scenarios",
                "reason": f"Review the queued {scenario['trigger_label']} scenario and compare deterministic outcomes once the run completes.",
            }
        if strategy_name:
            return {
                "label": "Open Decision Scenarios",
                "path": "/dashboard/decision-scenarios",
                "reason": f"Open Decision Scenarios to compare {strategy_name} against the next best deterministic options before committing execution.",
            }
        if dominant_driver:
            driver_label = self._format_driver_label(dominant_driver)
            return {
                "label": "Open Risk Drivers",
                "path": "/dashboard/risk-drivers",
                "reason": f"Analyze {driver_label} in Risk Drivers, then pressure-test the mitigation path before committing to execution.",
            }
        if impact.get("expected_total_revenue_3m") is not None or supporting_metrics.get("forecast_mean") is not None:
            return {
                "label": "Open Business Health",
                "path": "/dashboard/business-health",
                "reason": "Review the forecast context in Business Health, then stress test the plan in Decision Scenarios if needed.",
            }
        fallback = list(response.get("navigation_actions") or [])
        if fallback:
            primary = fallback[0]
            return {
                "label": str(primary.get("label") or "Open Business Health").strip(),
                "path": str(primary.get("path") or "/dashboard/business-health").strip(),
                "reason": str(primary.get("reason") or response.get("recommended_decision") or "Review the current executive summary.").strip(),
            }
        return {
            "label": "Open Business Health",
            "path": "/dashboard/business-health",
            "reason": "Review the current executive summary, confirm the dominant signal, and then move into the next recommended workflow.",
        }

    @staticmethod
    def _merge_navigation_actions(*, primary: Dict[str, str], actions: List[Dict[str, str]]) -> List[Dict[str, str]]:
        merged = [
            {
                "label": primary.get("label"),
                "path": primary.get("path"),
                "reason": primary.get("reason"),
            }
        ]
        seen = {str(primary.get("path") or "").strip().lower()}
        for action in actions:
            path = str(action.get("path") or "").strip().lower()
            if not path or path in seen:
                continue
            seen.add(path)
            merged.append(action)
        return merged

    def _build_executive_narrative(self, *, response: Dict[str, Any]) -> str:
        answer_contract = self._current_answer_contract(response)
        if answer_contract == "single_decision":
            return self._render_single_decision_brief(response=response)
        if answer_contract == "forecast_trust":
            return self._render_forecast_trust_brief(response=response)
        if answer_contract == "forecast_risk_diagnosis":
            return self._render_next_quarter_risk_brief(response=response)
        if answer_contract == "named_strategy_execution":
            return self._render_strategy_execution_brief(response=response)
        if answer_contract == "strategy_comparison":
            return self._render_strategy_comparison_brief(response=response)
        if answer_contract == "async_scenario":
            return self._render_async_scenario_brief(response=response)
        if answer_contract == "weekly_monitoring":
            return self._render_weekly_monitoring_brief(response=response)
        if answer_contract == "executive_ceo_brief":
            return self._render_ceo_paragraph(response=response)
        if answer_contract == "executive_board_brief":
            return self._render_board_summary(response=response)
        if answer_contract == "executive_plain_english":
            return self._render_plain_english_brief(response=response)
        if self._uses_risk_diagnosis_contract(response):
            return self._render_risk_diagnosis_brief(response=response)
        if self._uses_forecast_contract(response):
            return self._render_forecast_brief(response=response)

        if self._follow_up_mode(response) == "explain_strategy_option":
            return self._render_strategy_execution_brief(response=response)

        if self._follow_up_mode(response) == "next_step_recommendation":
            recommendation = self._humanize_text(str(response.get("recommended_decision") or "").strip())
            cause = self._humanize_text(str(response.get("cause") or "").strip())
            next_step_reason = self._humanize_text(
                str((response.get("recommended_next_step") or {}).get("reason") or "").strip()
            )
            supporting_metrics = response.get("supporting_metrics") or {}
            impact = response.get("impact") or {}
            top_sku_share = self._as_float(
                impact.get("top1_sku_share_percent"),
                supporting_metrics.get("top1_sku_share_percent"),
            )
            downside = self._as_float(
                impact.get("downside_probability_3m"),
                supporting_metrics.get("downside_probability_3m"),
            )
            lead_support = ""
            if top_sku_share is not None:
                lead_support = (
                    f"Revenue concentration is still high, with the top SKU at {self._format_percent(top_sku_share, 2)}."
                )
            elif downside is not None:
                lead_support = (
                    f"Near-term downside remains {self._format_percent((downside * 100.0) if downside <= 1.0 else downside, 1)}."
                )
            pieces = [
                lead_support or cause,
                next_step_reason,
            ]
            if recommendation and not self._looks_like_action_sentence(recommendation) and recommendation.lower() not in " ".join(pieces).lower():
                pieces.insert(1, f"The recommended move is {recommendation}.")
            return self._trim_words(" ".join(self._unique_narrative_pieces(pieces)), 70)

        pieces = [
            self._humanize_text(str(response.get("key_finding") or "").strip()),
            self._humanize_text(str(response.get("strategic_insight") or "").strip()),
            self._humanize_text(str(response.get("potential_impact") or "").strip()),
            self._humanize_text(
                str((response.get("recommended_next_step") or {}).get("reason") or response.get("recommended_decision") or "").strip()
            ),
            self._humanize_text(str(response.get("confidence_interpretation") or "").strip()),
        ]

        ordered = self._unique_narrative_pieces(pieces)

        text = " ".join(ordered)
        return self._trim_words(text, 120)

    def _render_risk_diagnosis_brief(self, *, response: Dict[str, Any]) -> str:
        key_finding = self._humanize_text(str(response.get("key_finding") or "").strip())
        why_it_matters = self._humanize_text(
            str(response.get("cause") or response.get("strategic_insight") or "").strip()
        )
        expected_outcome = dict(response.get("expected_outcome") or {}) if isinstance(response.get("expected_outcome"), dict) else {}
        actions = [self._humanize_text(str(item).strip()) for item in list(expected_outcome.get("primary_actions") or []) if str(item).strip()]
        execution_target = self._humanize_text(str(expected_outcome.get("execution_target") or "").strip())
        if execution_target and execution_target.lower() not in {item.lower() for item in actions}:
            actions.append(execution_target)
        monitor_items = [self._humanize_text(str(item).strip()) for item in list(expected_outcome.get("monitoring_metrics") or []) if str(item).strip()]
        expected_summary = self._humanize_text(
            str(expected_outcome.get("expected_outcome_summary") or response.get("potential_impact") or "").strip()
        )

        sections: List[str] = []
        if key_finding:
            sections.append(f"Key Finding: {key_finding}")
        if why_it_matters:
            sections.append(f"Why it matters: {why_it_matters}")
        if actions:
            sections.append("What to do now:\n" + "\n".join(f"- {item}" for item in actions[:4]))
        if monitor_items:
            sections.append("What to monitor:\n" + "\n".join(f"- {item}" for item in monitor_items[:4]))
        if expected_summary:
            sections.append(f"Expected outcome: {expected_summary}")
        return "\n".join(sections).strip()

    def _render_forecast_brief(self, *, response: Dict[str, Any]) -> str:
        outlook = self._humanize_text(str(response.get("key_finding") or "").strip())
        confidence = self._humanize_text(str(response.get("cause") or "").strip())
        main_risk = self._humanize_text(str(response.get("potential_impact") or "").strip())
        implication = self._humanize_text(
            str(
                ((response.get("expected_outcome") or {}) if isinstance(response.get("expected_outcome"), dict) else {}).get("decision_implication")
                or response.get("strategic_insight")
                or ""
            ).strip()
        )
        monitor_items = [
            self._humanize_text(str(item).strip())
            for item in list(
                ((response.get("expected_outcome") or {}) if isinstance(response.get("expected_outcome"), dict) else {}).get("monitoring_metrics")
                or []
            )
            if str(item).strip()
        ]

        sections: List[str] = []
        if outlook:
            sections.append(f"Outlook: {outlook}")
        if confidence:
            sections.append(f"Confidence: {confidence}")
        if main_risk:
            sections.append(f"Main risk: {main_risk}")
        if implication:
            sections.append(f"Decision implication: {implication}")
        if monitor_items:
            sections.append("What to watch:\n" + "\n".join(f"- {item}" for item in monitor_items[:4]))
        return "\n".join(sections).strip()

    def _render_strategy_execution_brief(self, *, response: Dict[str, Any]) -> str:
        key_finding = self._humanize_text(str(response.get("key_finding") or "").strip())
        why_strategy = self._humanize_text(
            str(response.get("cause") or response.get("strategic_insight") or "").strip()
        )
        expected_outcome = dict(response.get("expected_outcome") or {}) if isinstance(response.get("expected_outcome"), dict) else {}
        actions = [self._humanize_text(str(item).strip()) for item in list(expected_outcome.get("primary_actions") or []) if str(item).strip()]
        execution_target = self._humanize_text(str(expected_outcome.get("execution_target") or "").strip())
        if execution_target and execution_target.lower() not in {item.lower() for item in actions}:
            actions.append(execution_target)
        monitor_items = [self._humanize_text(str(item).strip()) for item in list(expected_outcome.get("monitoring_metrics") or []) if str(item).strip()]
        expected_summary = self._humanize_text(
            str(expected_outcome.get("expected_outcome_summary") or response.get("potential_impact") or "").strip()
        )

        sections: List[str] = []
        if key_finding:
            sections.append(f"Key Finding: {key_finding}")
        if why_strategy:
            sections.append(f"Why this strategy: {why_strategy}")
        if actions:
            action_block = "What to do now:\n" + "\n".join(f"- {item}" for item in actions[:4])
            sections.append(action_block)
        if monitor_items:
            monitor_block = "What to monitor:\n" + "\n".join(f"- {item}" for item in monitor_items[:4])
            sections.append(monitor_block)
        if expected_summary:
            sections.append(f"Expected outcome: {expected_summary}")
        return "\n".join(sections).strip()

    def _render_single_decision_brief(self, *, response: Dict[str, Any]) -> str:
        key_finding = self._humanize_text(str(response.get("key_finding") or "").strip())
        recommended_decision = self._humanize_text(str(response.get("recommended_decision") or "").strip())
        why_now = self._humanize_text(str(response.get("cause") or "").strip())
        expected_outcome = dict(response.get("expected_outcome") or {}) if isinstance(response.get("expected_outcome"), dict) else {}
        first_move = self._humanize_text(str(expected_outcome.get("first_move") or "").strip())
        outcome = self._humanize_text(
            str(expected_outcome.get("expected_outcome_summary") or response.get("potential_impact") or "").strip()
        )

        sections: List[str] = []
        if key_finding:
            sections.append(f"Key Finding: {key_finding}")
        if recommended_decision:
            sections.append(f"Recommended Decision: {recommended_decision}")
        if why_now:
            sections.append(f"Why now: {why_now.removeprefix('Why now: ').strip()}")
        if first_move:
            sections.append(f"First move: {first_move}")
        if outcome:
            sections.append(f"Expected outcome: {outcome}")
        return "\n".join(sections).strip()

    def _render_forecast_trust_brief(self, *, response: Dict[str, Any]) -> str:
        verdict = self._humanize_text(str(response.get("key_finding") or "").strip())
        why = self._humanize_text(str(response.get("cause") or "").strip())
        implication = self._humanize_text(str(response.get("strategic_insight") or "").strip())
        expected_outcome = dict(response.get("expected_outcome") or {}) if isinstance(response.get("expected_outcome"), dict) else {}
        next_step = self._humanize_text(str(expected_outcome.get("next_reliability_step") or "").strip())

        sections: List[str] = []
        if verdict:
            sections.append(f"Trust verdict: {verdict}")
        if why:
            sections.append(why if why.lower().startswith("why:") else f"Why: {why}")
        if implication:
            sections.append(f"How to use it: {implication}")
        if next_step:
            sections.append(
                f"{'What would make this yes' if verdict.lower().startswith('no') else 'What keeps this at yes'}: {next_step}"
            )
        return "\n".join(sections).strip()

    def _render_next_quarter_risk_brief(self, *, response: Dict[str, Any]) -> str:
        key_finding = self._humanize_text(str(response.get("key_finding") or "").strip())
        why = self._humanize_text(str(response.get("cause") or "").strip())
        recommended_decision = self._humanize_text(str(response.get("recommended_decision") or "").strip())
        impact = self._humanize_text(str(response.get("potential_impact") or "").strip())

        sections: List[str] = []
        if key_finding:
            sections.append(f"Key Finding: {key_finding}")
        if why:
            sections.append(why if why.lower().startswith("why:") else f"Why: {why}")
        if recommended_decision:
            sections.append(f"Recommended Decision: {recommended_decision}")
        if impact:
            sections.append(f"Expected outcome: {impact}")
        return "\n".join(sections).strip()

    def _render_weekly_monitoring_brief(self, *, response: Dict[str, Any]) -> str:
        key_finding = self._humanize_text(str(response.get("key_finding") or "").strip())
        cause = self._humanize_text(str(response.get("cause") or "").strip())
        expected_outcome = dict(response.get("expected_outcome") or {}) if isinstance(response.get("expected_outcome"), dict) else {}
        monitor_items = [self._humanize_text(str(item).strip()) for item in list(expected_outcome.get("monitoring_metrics") or []) if str(item).strip()]
        warning_sign = self._humanize_text(str(expected_outcome.get("warning_sign") or "").strip())

        sections: List[str] = []
        if key_finding:
            sections.append(f"Key Finding: {key_finding}")
        if cause:
            sections.append(f"Why these metrics: {cause}")
        if monitor_items:
            sections.append("What to monitor:\n" + "\n".join(f"- {item}" for item in monitor_items[:4]))
        if warning_sign:
            sections.append(f"Warning sign: {warning_sign}")
        return "\n".join(sections).strip()

    def _render_strategy_comparison_brief(self, *, response: Dict[str, Any]) -> str:
        expected_outcome = dict(response.get("expected_outcome") or {}) if isinstance(response.get("expected_outcome"), dict) else {}
        ranked_options = expected_outcome.get("ranked_options") if isinstance(expected_outcome.get("ranked_options"), list) else []
        balanced = self._humanize_text(str(expected_outcome.get("balanced_option") or "").strip())
        highest_upside = self._humanize_text(str(expected_outcome.get("highest_upside_option") or "").strip())
        safest = self._humanize_text(str(expected_outcome.get("safest_option") or "").strip())

        sections: List[str] = []
        key_finding = self._humanize_text(str(response.get("key_finding") or "").strip())
        if key_finding:
            sections.append(f"Key Finding: {key_finding}")
        if ranked_options:
            lines = [
                "| Strategy | Revenue Impact | Risk Reduction | Probability of Success |",
                "|---|---:|---:|---:|",
            ]
            for option in ranked_options[:3]:
                if not isinstance(option, dict):
                    continue
                lines.append(
                    f"| {self._humanize_text(str(option.get('strategy_name') or 'N/A').strip())} | "
                    f"{option.get('expected_revenue_impact_pct') or 'N/A'} | "
                    f"{option.get('risk_reduction_score') or 'N/A'} | "
                    f"{option.get('probability_of_success') or 'N/A'} |"
                )
            sections.append("\n".join(lines))
        summary_bits = []
        if balanced:
            summary_bits.append(f"{balanced} is the most balanced option.")
        if highest_upside:
            summary_bits.append(f"{highest_upside} has the highest modeled upside.")
        if safest:
            summary_bits.append(f"{safest} is the safest downside-control option.")
        if summary_bits:
            sections.append(" ".join(summary_bits))
        recommended_decision = self._humanize_text(str(response.get("recommended_decision") or "").strip())
        if recommended_decision:
            sections.append(f"Recommended Decision: {recommended_decision}")
        return "\n\n".join(section for section in sections if section).strip()

    def _render_async_scenario_brief(self, *, response: Dict[str, Any]) -> str:
        key_finding = self._humanize_text(str(response.get("key_finding") or "").strip())
        recommended_decision = self._humanize_text(str(response.get("recommended_decision") or "").strip())
        impact = self._humanize_text(str(response.get("potential_impact") or "").strip())
        expected_outcome = dict(response.get("expected_outcome") or {}) if isinstance(response.get("expected_outcome"), dict) else {}
        revenue_recovery = self._humanize_text(str(expected_outcome.get("expected_revenue_recovery_pct") or "").strip())
        margin_recovery = self._humanize_text(str(expected_outcome.get("expected_margin_recovery_bps") or "").strip())

        sections: List[str] = []
        if key_finding:
            sections.append(f"Key Finding: {key_finding}")
        if recommended_decision:
            sections.append(f"Recommended Decision: {recommended_decision}")
        if impact:
            sections.append(f"Why it matters: {impact}")
        recovery_parts = []
        if revenue_recovery:
            recovery_parts.append(f"{revenue_recovery} modeled revenue recovery")
        if margin_recovery:
            recovery_parts.append(f"{margin_recovery} modeled margin recovery")
        if recovery_parts:
            sections.append(f"Expected Revenue Recovery: {', '.join(recovery_parts)}")
        return "\n".join(sections).strip()

    def _render_ceo_paragraph(self, *, response: Dict[str, Any]) -> str:
        pieces = [
            self._humanize_text(str(response.get("key_finding") or "").strip()),
            self._humanize_text(str(response.get("cause") or "").strip()),
            self._humanize_text(str(response.get("strategic_insight") or "").strip()),
            self._humanize_text(str(response.get("potential_impact") or "").strip()),
        ]
        text = " ".join(self._unique_narrative_pieces([piece for piece in pieces if piece]))
        return self._trim_words(text, 95)

    def _render_board_summary(self, *, response: Dict[str, Any]) -> str:
        strategy = self._humanize_text(str(response.get("recommended_decision") or "").strip())
        lines = [
            "Board Summary",
            self._humanize_text(str(response.get("key_finding") or "").strip()),
            self._humanize_text(str(response.get("cause") or "").strip()),
            f"Recommended decision: {strategy}" if strategy else self._humanize_text(str(response.get("strategic_insight") or "").strip()),
            self._humanize_text(str(response.get("potential_impact") or "").strip()),
        ]
        return "\n".join(line for line in lines if line).strip()

    def _render_plain_english_brief(self, *, response: Dict[str, Any]) -> str:
        pieces = [
            self._humanize_text(str(response.get("key_finding") or "").strip()),
            self._humanize_text(str(response.get("cause") or "").strip()),
            self._humanize_text(str(response.get("strategic_insight") or "").strip()),
        ]
        text = " ".join(self._unique_narrative_pieces([piece for piece in pieces if piece]))
        return self._trim_words(text, 80)

    @staticmethod
    def _sanitize_final_narrative(text: str) -> str:
        sanitized = str(text or "").strip()
        if not sanitized:
            return sanitized

        replacements = (
            (r"\bAIBI\s+risk and portfolio modules\b", "the current risk review and planning workflow"),
            (r"\bAIBI\s+risk reduction module\b", "the current risk review workflow"),
            (r"\bAIBI\s+portfolio module\b", "the current planning workflow"),
            (r"\bAIBI\s+modules\b", "the current workflows"),
        )
        for pattern, replacement in replacements:
            sanitized = re.sub(pattern, replacement, sanitized, flags=re.IGNORECASE)

        sanitized = re.sub(r"/dashboard/[A-Za-z0-9/_-]+", "", sanitized)
        sanitized = re.sub(r"[ \t]{2,}", " ", sanitized)
        sanitized = re.sub(r"[ \t]+\n", "\n", sanitized)
        sanitized = re.sub(r"\n[ \t]+", "\n", sanitized)
        sanitized = re.sub(r"\n{3,}", "\n\n", sanitized).strip()
        return sanitized

    @staticmethod
    def _unique_narrative_pieces(pieces: List[str]) -> List[str]:
        ordered: List[str] = []
        seen: set[str] = set()
        for piece in pieces:
            normalized = re.sub(r"\s+", " ", str(piece or "")).strip()
            if not normalized:
                continue
            normalized = normalized[0].upper() + normalized[1:] if normalized else normalized
            key = normalized.lower()
            if key in seen:
                continue
            seen.add(key)
            ordered.append(normalized)
        return ordered

    @staticmethod
    def _is_pending_simulation(response: Dict[str, Any]) -> bool:
        status = str(response.get("job_status") or (response.get("impact") or {}).get("job_status") or "").strip().lower()
        return status in {"queued", "running"} or str(response.get("confidence_level") or "").strip().lower() == "queued"

    def _pending_follow_up_questions(self, response: Dict[str, Any]) -> List[str]:
        # Delegated to the shared contract module so queued / completed /
        # failed sets stay pairwise disjoint and identical between BE and FE.
        trigger = self._scenario_trigger(response)
        return state_follow_ups("queued", trigger)

    def _scenario_context(self, response: Dict[str, Any]) -> Dict[str, str]:
        question = str(response.get("question") or ((response.get("meta") or {}).get("question")) or "").strip().lower()
        assumptions = response.get("assumptions") or {}
        follow_up_mode = str(assumptions.get("follow_up_mode") or "").strip()
        active_recommendation = self._humanize_text(str(assumptions.get("active_recommendation") or "").strip())
        percentage_match = re.search(r"(\d+(?:\.\d+)?)\s*%", question)
        percentage_text = f"{percentage_match.group(1)}%" if percentage_match else ""

        trigger_label = "downside scenario"
        trigger_subject = "the requested downside scenario"
        module_phrase = "scenario"

        if follow_up_mode == "simulate_recommendation" and active_recommendation:
            trigger_label = "strategy validation"
            trigger_subject = active_recommendation
            module_phrase = "scenario"
        elif "recovery plan" in question or ("recovery" in question and any(token in question for token in ("simulation", "scenario", "plan"))):
            trigger_label = "recovery plan"
            trigger_subject = "the recommended recovery plan"
            module_phrase = "scenario"
        elif "customer churn" in question or re.search(r"\bchurn\b", question):
            trigger_label = "customer churn"
            trigger_subject = "customer churn"
            module_phrase = "shock"
        elif "revenue" in question and any(token in question for token in ("drop", "decline", "falls", "down")):
            trigger_label = "revenue decline"
            trigger_subject = "revenue decline"
            module_phrase = "shock"
        elif "cost" in question and any(token in question for token in ("increase", "rise", "up")):
            trigger_label = "cost increase"
            trigger_subject = "cost increase"
            module_phrase = "scenario"
        elif "major customer" in question or "lost customer" in question or "lose customer" in question:
            trigger_label = "major customer loss"
            trigger_subject = "major customer loss"
            module_phrase = "scenario"
        elif "price" in question:
            trigger_label = "price change"
            trigger_subject = "price change"
            module_phrase = "scenario"

        if trigger_label == "recovery plan":
            trigger_phrase = "the recommended recovery plan"
            queued_key_finding = "The recovery plan simulation is queued."
            queued_driver_label = "Recovery pathway under evaluation"
            queued_cause = "The model is comparing recovery options against the current business structure."
        elif trigger_label == "strategy validation":
            trigger_phrase = active_recommendation
            queued_key_finding = f"The scenario simulation for {active_recommendation} is queued."
            queued_driver_label = "Recommendation under validation"
            queued_cause = f"The model is testing whether {active_recommendation} still holds under the requested business stress."
        else:
            trigger_phrase = f"a {percentage_text} {trigger_label} shock".replace("a  ", "a ").strip() if percentage_text else f"the requested {trigger_label} shock"
            if percentage_text and trigger_label[0].lower() in {"a", "e", "i", "o", "u"}:
                trigger_phrase = f"an {percentage_text} {trigger_label} shock"

            queued_key_finding = (
                f"The {percentage_text} {trigger_label} simulation is queued.".replace("  ", " ").strip()
                if percentage_text
                else f"The {trigger_label} simulation is queued."
            )
            queued_driver_label = (
                f"{self._format_driver_label(trigger_label)} pressure under test"
                if trigger_label != "downside scenario"
                else "Scenario pressure under test"
            )
            queued_cause = f"The model is testing how {trigger_phrase} propagates through the current business structure."
        return {
            "trigger_label": trigger_label,
            "trigger_subject": trigger_subject,
            "trigger_phrase": trigger_phrase,
            "queued_key_finding": queued_key_finding,
            "queued_driver_label": queued_driver_label,
            "queued_cause": queued_cause,
            "module_phrase": module_phrase,
            "active_recommendation": active_recommendation,
        }

    def _provenance_summary_without_confidence(self, provenance: Dict[str, Any]) -> str | None:
        days = provenance.get("data_coverage_days")
        origin = provenance.get("data_origin") or provenance.get("data_state") or "available data"
        if str(origin).strip().lower() == "live":
            origin = "live data"
        last_calculated = provenance.get("last_calculated_at")
        parts: List[str] = []
        if days:
            parts.append(f"Based on {int(days)} days of data from {origin}")
        elif provenance.get("provenance_summary"):
            summary = re.sub(r",?\s*with\s+\w+\s+confidence\.?$", "", str(provenance.get("provenance_summary") or "").strip(), flags=re.IGNORECASE)
            return self._humanize_text(summary)
        if last_calculated:
            parts.append(f"last calculated {str(last_calculated)[:10]}")
        if not parts:
            return None
        return self._humanize_text(", ".join(parts) + ".")

    @staticmethod
    def _dedupe_driver_list(drivers: List[str]) -> List[str]:
        unique_drivers: List[str] = []
        seen: set[str] = set()
        for entry in drivers:
            normalized = AskResilyticsService._humanize_text(str(entry or "").strip())
            if not normalized or AskResilyticsService._has_process_language(normalized):
                continue
            key = re.sub(r"\s+", " ", normalized).strip().lower()
            if key in seen:
                continue
            seen.add(key)
            unique_drivers.append(normalized)
        return unique_drivers[:4]

    @staticmethod
    def _trim_words(text: str, limit: int) -> str:
        words = [word for word in str(text or "").split() if word]
        if len(words) <= limit:
            return " ".join(words)
        return " ".join(words[:limit]).rstrip(".,;:") + "..."

    @staticmethod
    def _looks_like_action_sentence(text: str) -> bool:
        normalized = str(text or "").strip().rstrip(".")
        if not normalized:
            return False
        if len(normalized.split()) > 8:
            return True
        action_prefixes = (
            "use ",
            "review ",
            "wait ",
            "analyze ",
            "pressure-test ",
            "pressure test ",
            "compare ",
            "open ",
            "run ",
            "stress test ",
            "stress-test ",
            "reduce ",
            "prioritize ",
        )
        return normalized.lower().startswith(action_prefixes)

    @staticmethod
    def _format_driver_label(value: str) -> str:
        raw = str(value or "").strip()
        if not raw:
            return ""
        if "_" not in raw and "-" not in raw and any(char.isupper() for char in raw):
            return raw
        normalized = raw.replace("-", "_").replace(" ", "_")
        tokens = [token for token in normalized.split("_") if token]
        special = {"sku": "SKU", "rdi": "RDI", "bps": "BPS"}
        if not tokens:
            return ""
        return " ".join(special.get(token.lower(), token.capitalize()) for token in tokens)

    @staticmethod
    def _format_percent(value: float, digits: int = 1) -> str:
        return f"{round(float(value), digits):.{digits}f}%"

    @staticmethod
    def _format_currency(value: float) -> str:
        amount = float(value)
        absolute_amount = abs(amount)
        if absolute_amount >= 1_000_000:
            return f"${amount / 1_000_000:.2f}M"
        if absolute_amount >= 1_000:
            return f"${amount:,.0f}"
        return f"${amount:,.2f}"

    @staticmethod
    def _humanize_text(text: str) -> str:
        def replace_token(match: re.Match[str]) -> str:
            token = match.group(0)
            if "_" in token:
                return AskResilyticsService._format_driver_label(token)
            if "-" in token:
                parts = [part for part in token.split("-") if part]
                special = {"sku", "rdi", "bps", "api", "llm", "kpi", "ci", "rrs"}
                if any(part.lower() in special for part in parts):
                    return AskResilyticsService._format_driver_label(token)
            return token

        return re.sub(r"\b[a-z0-9]+(?:[_-][a-z0-9]+)+\b", replace_token, str(text or "").strip())

    @staticmethod
    def _executive_confidence_label(value: float) -> str:
        normalized = float(value)
        score = normalized if normalized <= 1.0 else normalized / 100.0
        if score >= 0.8:
            return "High"
        if score >= 0.55:
            return "Medium"
        if score > 0:
            return "Guarded"
        return "Low"

    @staticmethod
    def _driver_is_metric(label: str) -> bool:
        normalized = str(label or "").strip().lower()
        return (
            normalized.endswith(" score")
            or normalized.endswith(" index")
            or normalized.endswith(" probability")
            or normalized.endswith(" signal")
        )

    @staticmethod
    def _is_placeholder_driver(label: str) -> bool:
        normalized = str(label or "").strip().lower()
        return any(fragment in normalized for fragment in ("under test", "under evaluation", "pressure under test"))

    @staticmethod
    def _cause_uses_metric_driver(text: str) -> bool:
        normalized = str(text or "").strip()
        if not normalized:
            return False
        prefixes = (
            "The strongest deterministic driver is ",
            "Dominant driver is ",
            "The leading structural pressure is ",
        )
        for prefix in prefixes:
            if normalized.lower().startswith(prefix.lower()):
                label = normalized[len(prefix):].strip(" .")
                return AskResilyticsService._driver_is_metric(
                    AskResilyticsService._format_driver_label(label)
                )
        return False

    @staticmethod
    def _has_process_language(text: str) -> bool:
        normalized = str(text or "").strip().lower()
        if not normalized:
            return False
        blocked_phrases = (
            "requested simulation",
            "requested strategic shock",
            "scenario perturbation",
            "deterministic routing",
            "background execution",
            "async worker",
            "workflow",
            "classified",
            "queued simulation",
        )
        return any(phrase in normalized for phrase in blocked_phrases)

    @staticmethod
    def _top_strategy_name(response: Dict[str, Any]) -> str:
        ranked = (response.get("supporting_metrics") or {}).get("ranked_strategies") or []
        if isinstance(ranked, list) and ranked:
            top_strategy = ranked[0] if isinstance(ranked[0], dict) else {}
            strategy_name = str(top_strategy.get("strategy_name") or top_strategy.get("name") or "").strip()
            if strategy_name:
                return AskResilyticsService._humanize_text(strategy_name)

        recommended_decision = response.get("recommended_decision")
        if isinstance(recommended_decision, str):
            candidate = recommended_decision.strip()
            if candidate and len(candidate.split()) <= 12 and "." not in candidate and not AskResilyticsService._has_process_language(candidate):
                return AskResilyticsService._humanize_text(candidate)
        return ""

    @staticmethod
    def _dominant_driver_label(response: Dict[str, Any]) -> str:
        impact = response.get("impact") or {}
        expected_outcome = response.get("expected_outcome") or {}
        supporting_metrics = response.get("supporting_metrics") or {}
        dominant_driver = (
            impact.get("dominant_risk_driver")
            or supporting_metrics.get("dominant_risk_driver")
            or expected_outcome.get("top_driver")
        )
        if isinstance(dominant_driver, str) and dominant_driver.strip():
            return AskResilyticsService._format_driver_label(dominant_driver.strip())
        return ""

    @staticmethod
    def _as_float(*values: Any) -> float | None:
        for value in values:
            try:
                if value is None or isinstance(value, bool):
                    continue
                if isinstance(value, str):
                    normalized = value.strip().replace(",", "").replace("$", "")
                    normalized = normalized.replace("%", "").replace("BPS", "").replace("bps", "").strip()
                    if not normalized:
                        continue
                    return float(normalized)
                return float(value)
            except (TypeError, ValueError):
                continue
        return None

    @staticmethod
    def _as_int(value: Any) -> int | None:
        try:
            if value is None or isinstance(value, bool):
                return None
            return int(value)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _as_percent_value(*values: Any) -> float | None:
        value = AskResilyticsService._as_float(*values)
        if value is None:
            return None
        if value <= 1.0:
            return value * 100.0
        return value

    @staticmethod
    def _cause_for_state(state: str) -> str:
        if state == "insufficient_data":
            return "A dataset exists, but there is not enough historical coverage yet to support trustworthy executive intelligence."
        return "No tenant dataset has been uploaded or connected yet, so Resilytics cannot generate real company analysis."

    def _mode_for_state(self, *, state: str, response: Dict[str, Any]) -> str:
        if state == "no_data":
            return "onboarding"
        if state in {"insufficient_data", "sample_data"}:
            return "exploration"
        if response.get("job_id") or response.get("shock_run_id") or response.get("scenario_run_id"):
            return "decision"
        return "analysis"

    @staticmethod
    def _starter_prompts_for_state(*, state: str) -> list[str]:
        if state == "no_data":
            return [
                "How do I upload a sales dataset?",
                "What does Resilytics analyze once data is connected?",
                "How can I explore a sample strategic workflow?",
            ]
        if state == "insufficient_data":
            return [
                "What data is still missing for full intelligence?",
                "How much history is needed for business health scoring?",
                "What can I explore while analysis is still limited?",
            ]
        if state == "sample_data":
            return [
                "Explain the sample business health output.",
                "What risks are increasing in the sample dataset?",
                "Simulate a revenue downturn in the sample business.",
            ]
        return [
            "Explain my current business health.",
            "What risks are increasing?",
            "Recommend the next strategic action.",
            "Simulate a revenue downturn.",
        ]

    @staticmethod
    def _navigation_actions_for_state(*, state: str, intent_name: str) -> list[Dict[str, str]]:
        if state == "no_data":
            return [
                {
                    "label": "Open onboarding",
                    "path": "/dashboard/onboarding",
                    "reason": "Upload or connect company data first.",
                }
            ]
        if state == "insufficient_data":
            return [
                {
                    "label": "Open onboarding",
                    "path": "/dashboard/onboarding",
                    "reason": "Complete the data setup and add more history.",
                },
                {
                    "label": "Review Business Health",
                    "path": "/dashboard/business-health",
                    "reason": "See which intelligence modules are still blocked.",
                },
            ]
        if state == "sample_data":
            return [
                {
                    "label": "Open Business Health",
                    "path": "/dashboard/business-health",
                    "reason": "Review the sample executive summary.",
                },
                {
                    "label": "Open Shock Simulator",
                    "path": "/dashboard/shock-simulator",
                    "reason": "Run a guided sample downside simulation.",
                },
            ]
        intent_to_actions: Dict[str, list[Dict[str, str]]] = {
            "risk_driver_analysis": [
                {"label": "Open Risk Drivers", "path": "/dashboard/risk-drivers", "reason": "Inspect the structural drivers."},
                {"label": "Open Shock Simulator", "path": "/dashboard/shock-simulator", "reason": "Test the downside impact."},
            ],
            "shock_simulation": [
                {"label": "Open Shock Simulator", "path": "/dashboard/shock-simulator", "reason": "Review the current shock setup."},
                {"label": "Open Decision Scenarios", "path": "/dashboard/decision-scenarios", "reason": "Compare mitigation strategies."},
            ],
            "scenario_simulation": [
                {"label": "Open Decision Scenarios", "path": "/dashboard/decision-scenarios", "reason": "Compare ranked scenario options."},
                {"label": "Open Risk Drivers", "path": "/dashboard/risk-drivers", "reason": "Trace the structural drivers first."},
            ],
            "strategy_recommendation": [
                {"label": "Open Decision Scenarios", "path": "/dashboard/decision-scenarios", "reason": "Review strategy tradeoffs."},
                {"label": "Open Reports", "path": "/dashboard/reports", "reason": "Turn the recommendation into an executive summary."},
            ],
            "business_health_diagnosis": [
                {"label": "Open Business Health", "path": "/dashboard/business-health", "reason": "Review the current executive summary."},
                {"label": "Open Risk Drivers", "path": "/dashboard/risk-drivers", "reason": "Trace the key drivers behind the score."},
            ],
            "forecast_request": [
                {"label": "Open Business Health", "path": "/dashboard/business-health", "reason": "Review the forecast context."},
                {"label": "Open Decision Scenarios", "path": "/dashboard/decision-scenarios", "reason": "Stress test the forecast with scenarios."},
            ],
        }
        return intent_to_actions.get(
            intent_name,
            [
                {"label": "Open Business Health", "path": "/dashboard/business-health", "reason": "Review the current executive summary."},
                {"label": "Open Ask Resilytics", "path": "/dashboard/ask-resilytics", "reason": "Continue the decision workflow."},
            ],
        )
