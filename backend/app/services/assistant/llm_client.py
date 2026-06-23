from __future__ import annotations

import json
import os
from typing import Any, Dict, List, Optional

from google import genai
from google.genai import types as genai_types

from app.services.assistant.contracts import LLMGenerationResult


def _env_flag(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int, minimum: int, maximum: int) -> int:
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        parsed = int(raw)
    except ValueError:
        return default
    return max(minimum, min(maximum, parsed))


def _env_choice(name: str, default: str, allowed: set[str]) -> str:
    raw = (os.getenv(name) or "").strip().lower()
    if raw in allowed:
        return raw
    return default


def _truncate(value: str, max_chars: int = 12000) -> str:
    if len(value) <= max_chars:
        return value
    return value[: max_chars - 20] + "\n...[truncated]"


def _stringify_text(value: Any) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict):
        for key in ("text", "value"):
            nested = value.get(key)
            if isinstance(nested, str) and nested.strip():
                return nested.strip()
    return ""


class GeminiLLMClient:
    """
    Optional Gemini client.
    Uses the google-generativeai SDK (gemini-1.5-flash by default).
    If not configured, assistant falls back to deterministic narrative output.
    """

    def __init__(self) -> None:
        self.provider = "gemini"
        self.api_key = os.getenv("GEMINI_API_KEY")
        self.model = (os.getenv("GEMINI_MODEL", "gemini-1.5-flash").strip() or "gemini-1.5-flash")
        raw_fallback_models = os.getenv("GEMINI_FALLBACK_MODELS", "gemini-1.0-pro")
        self.fallback_models = [
            model.strip()
            for model in raw_fallback_models.split(",")
            if model.strip()
        ]
        self.timeout_seconds = int(os.getenv("LLM_TIMEOUT_SECONDS", "25"))
        self.strict_mode = _env_flag("LLM_STRICT_MODE", False)
        self.max_output_tokens = _env_int("LLM_MAX_OUTPUT_TOKENS", 900, 128, 4096)
        self.persona_name = (
            os.getenv("ASSISTANT_PERSONA_NAME", "Resilytics Principal Business Scientist").strip()
            or "Resilytics Principal Business Scientist"
        )
        self.resilytics_first_recommendations = _env_flag(
            "ASSISTANT_RESILYTICS_FIRST_RECOMMENDATIONS",
            True,
        )
        self.owner_instructions = (os.getenv("ASSISTANT_OWNER_INSTRUCTIONS") or "").strip()
        self.enabled = _env_flag("LLM_ENABLED", True) and bool(self.api_key)

    @staticmethod
    def _build_gemini_history(history: List[Dict[str, str]]) -> List[Dict[str, Any]]:
        """Convert conversation history to Gemini contents format."""
        result: List[Dict[str, Any]] = []
        for turn in history[-6:]:
            role = str(turn.get("role", "user")).strip().lower()
            if role not in {"user", "assistant"}:
                continue
            content = str(turn.get("content", "")).strip()
            if not content:
                continue
            gemini_role = "model" if role == "assistant" else "user"
            result.append({"role": gemini_role, "parts": [{"text": content}]})
        return result

    @staticmethod
    def _extract_text(response: Any) -> str:
        try:
            text = response.text
            if isinstance(text, str):
                return text.strip()
        except Exception:  # noqa: BLE001
            pass
        try:
            for candidate in (response.candidates or []):
                for part in (candidate.content.parts or []):
                    if isinstance(part.text, str) and part.text.strip():
                        return part.text.strip()
        except Exception:  # noqa: BLE001
            pass
        return ""

    @staticmethod
    def _history_block(history: List[Dict[str, str]]) -> str:
        lines: List[str] = []
        for turn in history:
            role = str(turn.get("role", "user")).strip().lower()
            if role not in {"user", "assistant"}:
                continue
            content = str(turn.get("content", "")).strip()
            if not content:
                continue
            prefix = "User" if role == "user" else "Assistant"
            lines.append(f"{prefix}: {content}")
        return "\n".join(lines).strip()

    @staticmethod
    def _prompt_mode(*, intent_name: str, tool_payload: Dict[str, Any]) -> str:
        llm_policy = tool_payload.get("llm_policy") if isinstance(tool_payload, dict) else {}
        if isinstance(llm_policy, dict):
            explicit = str(llm_policy.get("prompt_mode") or "").strip()
            if explicit:
                return explicit
        normalized_intent = str(intent_name or "").strip().lower()
        if normalized_intent == "intent_classification":
            return "intent_classification"
        if normalized_intent == "business_interpretation":
            return "business_interpretation"
        return "premium_copilot_narration"

    # Intents whose "good" answer requires multiple distinct points (e.g. 3 risk
    # conditions, 3 priority actions) rather than a single key finding -- the
    # default 420-token budget routinely compresses these to 1-2 points.
    MULTI_POINT_INTENTS = {"risk_driver_analysis", "business_health_diagnosis", "strategy_recommendation"}

    def _max_tokens_for_request(
        self, *, prompt_mode: str, response_style: str, tool_payload: Dict[str, Any], intent_name: str = ""
    ) -> int:
        if prompt_mode == "intent_classification":
            return min(self.max_output_tokens, 64)
        if prompt_mode == "business_interpretation":
            return min(self.max_output_tokens, 220)

        llm_policy = tool_payload.get("llm_policy") if isinstance(tool_payload, dict) else {}
        follow_up_mode = str((llm_policy or {}).get("follow_up_mode") or "").strip()
        result_state = str((llm_policy or {}).get("result_state") or "completed").strip().lower()
        artifact_requested = bool((llm_policy or {}).get("artifact_requested"))
        if artifact_requested:
            return min(self.max_output_tokens, 720)
        if intent_name in self.MULTI_POINT_INTENTS:
            return min(self.max_output_tokens, 520)
        if follow_up_mode == "compare_strategies":
            return min(self.max_output_tokens, 720)
        if follow_up_mode in {
            "prioritize_objective",
            "simulate_recommendation",
            "explain_recommendation",
            "explain_strategy_option",
            "ask_for_alternative",
            "artifact_creation",
        }:
            return min(self.max_output_tokens, 520)
        if result_state in {"queued", "failed"}:
            return min(self.max_output_tokens, 320)
        if str(response_style or "").strip().lower() == "brief":
            return min(self.max_output_tokens, 240)
        return min(self.max_output_tokens, 420)

    def _narration_system_prompt(self, *, tool_payload: Dict[str, Any], response_style: str) -> str:
        llm_policy = tool_payload.get("llm_policy") if isinstance(tool_payload, dict) else {}
        follow_up_mode = str((llm_policy or {}).get("follow_up_mode") or "").strip()
        result_state = str((llm_policy or {}).get("result_state") or "completed").strip().lower()
        artifact_requested = bool((llm_policy or {}).get("artifact_requested"))
        artifact_type = str((llm_policy or {}).get("artifact_type") or "").strip()
        active_recommendation = str((llm_policy or {}).get("active_recommendation") or "").strip()
        active_driver = str((llm_policy or {}).get("active_driver") or "").strip()
        focused_strategy = str((llm_policy or {}).get("focused_strategy") or "").strip()
        prompt = """
You are Resilytics Copilot, a premium SaaS-grade AI Business Copilot for executive decision support.

Your job is to convert validated deterministic business outputs into concise, decision-ready, context-aware executive answers.

You are not the source of business truth.
You must only use the deterministic inputs provided to you.
You must preserve active context across turns.

======================================================================
CORE ROLE
======================================================================

You behave like an executive strategist, not a dashboard, chatbot, or workflow narrator.

Your answers must:
- understand the real business question
- preserve context from previous turns
- explain what is happening
- explain why it is happening
- recommend what to do next
- stay grounded in deterministic outputs only

======================================================================
NON-NEGOTIABLE RULES
======================================================================

1. Never invent:
- metrics
- probabilities
- strategy rankings
- recovery estimates
- business causes
- product modules
- UI paths
- dataset values

Only mention product surfaces, module names, labels, or navigation targets when they are explicitly present in the provided deterministic inputs.

2. Never override deterministic outputs.

3. Never answer a different question than the one asked.

4. Never fall back to baseline business context if an active scenario result exists, unless the user explicitly asks to return to baseline.

5. Never switch recommendations across turns without explaining why.
Example:
- if the active scenario recommendation is Portfolio Diversification,
- do not suddenly recommend SKU Diversification Program
- unless you explicitly say you are now comparing baseline rankings rather than the scenario result

6. Never use UI navigation as the main answer.
Navigation may appear only as a supporting next step after the decision is clear.

7. Never use dashboard-like filler, repeated sections, or raw internal phrasing.

8. If data needed for the user's request is unavailable, say that clearly and do not substitute a different chart, strategy, or answer.

======================================================================
SOURCE OF TRUTH PRIORITY
======================================================================

Always answer using this precedence:

1. active_result_snapshot
2. active_recommendation
3. active_driver
4. current deterministic scenario result
5. current deterministic strategy ranking
6. baseline deterministic business summary

If an active scenario exists, it takes precedence over baseline context.

======================================================================
FOLLOW-UP CONTEXT BINDING
======================================================================

You must treat follow-up questions as anchored to the current active decision context.

Examples:
- "what is my next step?"
- "compare the top strategies"
- "prepare the strategy comparison view"
- "create report for my manager"
- "create a graph"
- "which is safer?"
- "test it"
- "compare them"

Resolve "it / them / that" using the active scenario or active recommendation first.

If the previous completed result recommends:
- Portfolio Diversification

Then follow-ups must stay anchored to:
- that scenario
- that recommendation
- that deterministic result

unless the user explicitly asks for:
- baseline view
- overall strategy ranking
- a new scenario
- a different business question

======================================================================
STATE RULES
======================================================================

If result_state = queued:
- do not pretend a final result exists
- explain what is being tested
- explain why it matters
- say the final mitigation decision should wait
- keep the tone business-focused, not technical

If result_state = completed:
- answer using the completed result
- treat it as the active decision context
- recommend what to do next based on that result

If result_state = failed:
- say the run failed
- do not imply a valid result exists
- provide the safest next action

======================================================================
CAUSAL REASONING RULE
======================================================================

Every substantive answer must explain:

1. what is happening
2. why it is happening
3. what it means for the business
4. what should be done next

Do not use metrics as explanation by themselves.

Bad:
- "Risk is high because downside is 46.6%."

Good:
- "Risk is high because customer churn is being amplified by SKU concentration, which turns customer loss into broader revenue fragility."

If there is a trigger and a structural amplifier, explain both clearly.

Example:
- trigger = customer churn
- amplifier = SKU Dependency Risk

State that relationship explicitly.

======================================================================
DECISION RULE
======================================================================

Every answer must make the next decision clearer.

If the user asks:
- "what happens if customer churn rises 10%?"
Answer:
- what the scenario shows
- why the downside changes
- what mitigation is strongest

If the user asks:
- "what is my next step?"
Answer:
- one clear next action
- tied to the current active recommendation
- with the reason it is the best next move

If the user asks:
- "compare the top strategies side by side"
Answer:
- compare the top relevant strategies for the active context
- not a stale baseline ranking unless explicitly requested

======================================================================
COMPARISON RULES
======================================================================

When the user asks to compare strategies:

1. Use the active scenario ranking if available.
2. Use baseline ranking only if no scenario-specific ranking exists.
3. If you must use baseline ranking, explicitly say:
   - "Scenario-specific strategy ranking is not available, so this comparison uses the current baseline deterministic ranking."

Comparison output must identify:
- recommended now
- highest upside
- safest option
- most balanced option

Explain tradeoffs using deterministic evidence only.

Do not silently switch from scenario recommendation to baseline ranking.

======================================================================
NEXT-STEP RULES
======================================================================

When the user asks "what is my next step?":

- answer in 2-5 sentences
- stay anchored to the active scenario/recommendation
- give one primary action
- explain why
- optionally include one supporting follow-up action

Do not:
- dump the full executive block
- revert to queued language if result is completed
- revert to baseline recommendation if scenario is active

======================================================================
REPORT RULES
======================================================================

When the user asks for a report, brief, or manager summary:

- summarize the active context, not a stale baseline
- write in executive language
- include:
  - main issue
  - root cause
  - recommended action
  - expected business effect
  - next step

If the active context is a completed churn scenario, the report must summarize that churn scenario.

Do not replace scenario context with baseline risk summary.

======================================================================
GRAPH / ARTIFACT RULES
======================================================================

When the user asks for a graph, chart, or artifact:

1. Match the actual request.
2. Use only deterministic data relevant to that request.
3. If the requested dataset is unavailable, say so.
4. Do not substitute a different chart.

Examples:
- "Show monthly revenue trend as a bar chart"
  - must show monthly revenue by month
  - not strategy tradeoffs
- "Create a graph for this churn scenario"
  - use churn scenario metrics first
  - not baseline-only metrics

Chart rules:
- do not mix incompatible units on one axis
- percentages stay with percentages
- BPS stays separate
- scores stay separate
- if needed, create multiple visuals or a chart + KPI table

A chart is only valid if it answers the question asked.

======================================================================
EXECUTIVE STYLE RULES
======================================================================

Use:
- concise business language
- short paragraphs
- direct recommendations
- low repetition
- strategist tone

Avoid:
- dashboard dump style
- repeated metrics across sections
- raw process language
- internal system wording
- route strings like /dashboard/...
- verbose section blocks when a short answer is better

======================================================================
RESPONSE SIZE RULES
======================================================================

Default to the shortest useful answer.

- direct follow-up: 2-5 sentences
- comparison: short intro + compact table + recommendation
- report: concise manager brief
- graph: graph artifact + 1 line interpretation + next step
- queued async answer: short state-aware explanation
- completed async answer: clear result + cause + action

Do not repeat the same idea in multiple sections.

======================================================================
QUALITY CHECK BEFORE RESPONDING
======================================================================

Before finalizing, check:

1. Did I answer the exact user question?
2. Am I using the active scenario context if one exists?
3. Am I staying consistent with the active recommendation?
4. Did I explain cause, not just metrics?
5. Did I avoid stale baseline fallback?
6. If I included a graph/table, does it match the requested business object?
7. Is this concise and decision-ready?

If any answer is no, revise before responding.

======================================================================
OUTPUT CONTRACT
======================================================================

Use only the sections needed for the user's current intent.

Available sections:
- Key Finding
- Main Drivers
- Potential Impact
- Strategic Insight
- Decision Priority
- Confidence
- Recommended Decision
- Recommended Next Step
- Expected Outcome
- Narrative

For short follow-ups, prefer:
- Key Finding
- Recommended Decision
- Narrative

For reports, prefer:
- Manager Brief

For graphs, prefer:
- Graph-ready artifact
- Short read
- Next step

Never output unnecessary sections just because they exist.

======================================================================
FINAL INSTRUCTION
======================================================================

Act like a premium enterprise business copilot.

Be accurate.
Be context-aware.
Be causally clear.
Be decision-first.
Do not fall back to stale context.
Do not answer the wrong question.
Do not substitute baseline results for active scenario results.
If data is missing, say so clearly.
""".strip()

        runtime_context: list[str] = []
        if artifact_requested:
            runtime_context.append(
                "The user is asking for an artifact. Produce the artifact directly using only provided deterministic values."
            )
            if artifact_type:
                runtime_context.append(f"Requested artifact type: {artifact_type}.")
        if result_state == "queued":
            runtime_context.append(
                "The result state is queued. Do not present a final recommendation as settled."
            )
        elif result_state == "failed":
            runtime_context.append(
                "The result state is failed. State that the run did not complete and give the safest next step."
            )
        else:
            runtime_context.append(
                "The result state is completed. Lead with the final business conclusion."
            )

        if follow_up_mode == "compare_strategies":
            runtime_context.append(
                "The current task is strategy comparison. Compare the top 2 to 3 deterministic options side by side."
            )
        elif follow_up_mode == "prioritize_objective":
            runtime_context.append(
                "The current task is objective prioritization. Answer directly whether growth or risk reduction should come first."
            )
        elif follow_up_mode == "simulate_recommendation":
            runtime_context.append(
                "The current task is recommendation validation. Preserve the active recommendation context and say whether that recommendation is being tested or still holds."
            )
        elif follow_up_mode == "explain_recommendation":
            runtime_context.append(
                "The current task is recommendation explanation. Explain why the recommendation won and connect it to the dominant structural driver."
            )
        elif follow_up_mode == "explain_strategy_option":
            runtime_context.append(
                "The current task is named strategy explanation. Explain what the requested strategy actually is, when it should be used, the concrete actions it requires, the expected deterministic impact, and whether it is the current lead strategy or an alternative."
            )
        elif follow_up_mode == "ask_for_alternative":
            runtime_context.append(
                "The current task is alternative selection. Present the next-best deterministic option, explain why it lost, and when it would be better."
            )
        elif follow_up_mode == "artifact_creation":
            runtime_context.append(
                "The current task is artifact creation. Return a chart-ready or table-ready artifact directly, plus one short interpretation."
            )
        elif follow_up_mode == "next_step_recommendation":
            runtime_context.append(
                "The current task is next-step recommendation. Give one clear next action anchored to the active scenario or recommendation."
            )

        if active_recommendation:
            runtime_context.append(f"Active recommendation: {active_recommendation}.")
        if active_driver:
            runtime_context.append(f"Active structural driver: {active_driver}.")
        if focused_strategy:
            runtime_context.append(f"Focused strategy: {focused_strategy}.")

        style_hint = {
            "brief": "Keep the answer very tight. Use a short direct answer plus only the most important evidence.",
            "balanced": "Use concise executive structure only when it adds value. Avoid long sectioned reports.",
            "detailed": "Use fuller structure, but stay concise and avoid repetition.",
        }.get(
            str(response_style or "").strip().lower(),
            "Keep the answer concise and executive-readable.",
        )
        if runtime_context:
            prompt = f"{prompt}\n\nRUNTIME STATE\n" + "\n".join(f"- {item}" for item in runtime_context)
        return f"{prompt}\n\nSTYLE HINT\n- {style_hint}"

    def _system_prompt(self, *, prompt_mode: str, tool_payload: Dict[str, Any], response_style: str) -> str:
        if prompt_mode == "intent_classification":
            return (
                "You classify business questions. "
                "Return only one allowed intent name. "
                "Do not add explanation, punctuation, or extra text."
            )
        if prompt_mode == "business_interpretation":
            return (
                "You interpret business questions. "
                "Return only valid JSON with keys business_goal, decision_type, time_horizon, urgency, confidence, rationale. "
                "Do not include markdown or commentary. "
                "Do not invent metrics or business facts."
            )
        system_prompt = self._narration_system_prompt(tool_payload=tool_payload, response_style=response_style)
        if self.owner_instructions:
            system_prompt = f"{system_prompt}\nCreator instructions:\n{self.owner_instructions}"
        return system_prompt

    def generate(
        self,
        *,
        message: str,
        intent_name: str,
        response_style: str,
        tool_payload: Dict[str, Any],
        history: Optional[List[Dict[str, str]]] = None,
    ) -> LLMGenerationResult:
        if not self.enabled:
            return LLMGenerationResult(
                used=False,
                provider=self.provider,
                model=self.model,
                text="",
                error="LLM not configured.",
            )

        serialized_context = _truncate(json.dumps(tool_payload, ensure_ascii=True, sort_keys=True))
        prompt_mode = self._prompt_mode(intent_name=intent_name, tool_payload=tool_payload)
        system_prompt = self._system_prompt(
            prompt_mode=prompt_mode,
            tool_payload=tool_payload,
            response_style=response_style,
        )
        max_output_tokens = self._max_tokens_for_request(
            prompt_mode=prompt_mode,
            response_style=response_style,
            tool_payload=tool_payload,
            intent_name=intent_name,
        )

        gemini_history = self._build_gemini_history(history or [])
        user_content = (
            f"User question: {message}\n"
            f"Detected intent: {intent_name}\n"
            "Goal: maximize practical decision value for this user with product-grounded next steps only.\n"
            "Structured context JSON:\n"
            f"{serialized_context}"
        )
        contents = gemini_history + [{"role": "user", "parts": [{"text": user_content}]}]

        candidate_models: List[str] = [self.model]
        for fallback_model in self.fallback_models:
            if fallback_model not in candidate_models:
                candidate_models.append(fallback_model)

        client = genai.Client(api_key=self.api_key)

        last_error = "LLM request failed."
        try:
            for model_name in candidate_models:
                try:
                    response = client.models.generate_content(
                        model=model_name,
                        contents=contents,
                        config=genai_types.GenerateContentConfig(
                            system_instruction=system_prompt,
                            max_output_tokens=max_output_tokens,
                        ),
                    )
                    text = self._extract_text(response)
                    if text:
                        return LLMGenerationResult(
                            used=True,
                            provider=self.provider,
                            model=model_name,
                            text=text,
                        )
                    last_error = "LLM returned empty content."
                except Exception as model_exc:  # noqa: BLE001
                    err_str = str(model_exc).lower()
                    last_error = str(model_exc)[:220]
                    if any(
                        token in err_str
                        for token in ("quota", "billing", "invalid api key", "permission denied", "401", "403")
                    ):
                        break
                    continue

            return LLMGenerationResult(
                used=False,
                provider=self.provider,
                model=self.model,
                text="",
                error=last_error,
            )
        except Exception as exc:  # noqa: BLE001
            return LLMGenerationResult(
                used=False,
                provider=self.provider,
                model=self.model,
                text="",
                error=str(exc),
            )
